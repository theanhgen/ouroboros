"""Codebase self-reader -- lets the agent inspect its own source code."""

import ast
import logging
import re
import subprocess
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .nightcrew import target as crew

log = logging.getLogger(__name__)


@dataclass
class FunctionMetadata:
    name: str
    args: List[str]
    docstring: Optional[str] = None
    line_start: int = 0
    line_end: int = 0


@dataclass
class ClassMetadata:
    name: str
    docstring: Optional[str] = None
    methods: List[FunctionMetadata] = field(default_factory=list)
    line_start: int = 0
    line_end: int = 0


@dataclass
class FileMetadata:
    path: str
    classes: List[ClassMetadata] = field(default_factory=list)
    functions: List[FunctionMetadata] = field(default_factory=list)
    imports: List[str] = field(default_factory=list)


def _extract_args(args_node: ast.arguments) -> List[str]:
    """Extract parameter names from an AST arguments node in Python order."""
    params: List[str] = []
    params.extend(arg.arg for arg in getattr(args_node, "posonlyargs", []))
    params.extend(arg.arg for arg in args_node.args)
    if args_node.vararg is not None:
        params.append(f"*{args_node.vararg.arg}")
    params.extend(arg.arg for arg in args_node.kwonlyargs)
    if args_node.kwarg is not None:
        params.append(f"**{args_node.kwarg.arg}")
    return params


def extract_code_metadata(content: str, path: str = "") -> FileMetadata:
    """Extract structural metadata from Python code using AST."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return FileMetadata(path=path)

    metadata = FileMetadata(path=path)

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                for n in node.names:
                    metadata.imports.append(n.name)
            else:
                metadata.imports.append(node.module or "")

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            metadata.functions.append(FunctionMetadata(
                name=node.name,
                args=_extract_args(node.args),
                docstring=ast.get_docstring(node),
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno)
            ))
        elif isinstance(node, ast.ClassDef):
            cls = ClassMetadata(
                name=node.name,
                docstring=ast.get_docstring(node),
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno)
            )
            for subnode in node.body:
                if isinstance(subnode, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    cls.methods.append(FunctionMetadata(
                        name=subnode.name,
                        args=_extract_args(subnode.args),
                        docstring=ast.get_docstring(subnode),
                        line_start=subnode.lineno,
                        line_end=getattr(subnode, "end_lineno", subnode.lineno)
                    ))
            metadata.classes.append(cls)

    return metadata


def get_repo_root() -> Path:
    """Return the root of the repository to work on.

    Ouroboros's own checkout, unless OUROBOROS_TARGET names another.
    """
    target = crew.current()
    if target is not None:
        return target.root_path
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if out:
            return Path(out)
    except Exception:
        pass

    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            return parent
    return here.parents[2]


def _target_files(root: Path, roots: Any, tests: bool) -> List[Path]:
    """Code files under a target's paths, tests or everything but."""
    from .nightcrew.detect import LANGUAGE, is_test_path

    files = set()
    for rel in roots:
        path = root / rel
        inside = path.rglob("*") if path.is_dir() else [path]
        files.update(f for f in inside if f.suffix in LANGUAGE and f.is_file() and "node_modules" not in f.parts)
    return sorted(f for f in files if is_test_path(f.relative_to(root).as_posix()) == tests)


def list_source_files(repo_root: Path | None = None) -> List[Path]:
    """Return all .py files under src/ouroboros/ (or the target's source)."""
    root = repo_root or get_repo_root()
    target = crew.for_repo(root)
    if target is not None:
        return _target_files(root, target.source_paths, tests=False)
    src_dir = root / "src" / "ouroboros"
    if not src_dir.exists():
        return []
    return sorted(src_dir.rglob("*.py"))


def get_test_files(repo_root: Path | None = None) -> List[Path]:
    """Return all test .py files under tests/ (or the target's tests)."""
    root = repo_root or get_repo_root()
    target = crew.for_repo(root)
    if target is not None:
        return _target_files(root, target.test_paths, tests=True)
    test_dir = root / "tests"
    if not test_dir.exists():
        return []
    return sorted(test_dir.rglob("*.py"))


def read_file(path: Path) -> str:
    """Read file contents with line numbers prepended."""
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    numbered = [f"{i + 1:4d} | {line}" for i, line in enumerate(lines)]
    return "\n".join(numbered)


def read_file_raw(path: Path) -> str:
    """Read file contents without line numbers."""
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return path.read_text(encoding="utf-8")


def get_function_signatures(path: Path) -> List[Dict[str, Any]]:
    """Extract function/method signatures using AST parsing.

    Returns list of dicts with keys: name, args, line, type ('function' or 'method'),
    and optionally 'class' for methods. Only Python is read.
    """
    if path.suffix != ".py":
        return []
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        log.warning("Failed to parse %s", path)
        return []

    signatures = []

    # Breadth-first, carrying the enclosing class down to each child. This
    # mirrors ast.walk's traversal order while tracking the parent, so a
    # function's owning class is known when it is reached instead of being
    # rediscovered by re-walking the whole tree per function.
    queue = deque([(tree, None)])
    while queue:
        node, owner = queue.popleft()

        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            sig: Dict[str, Any] = {
                "name": node.name,
                "args": _extract_args(node.args),
                "line": node.lineno,
                "type": "function",
            }
            # Only a direct child of a ClassDef body is a method: a function
            # nested inside another function, or under an `if` in a class
            # body, stays a plain function.
            if owner is not None:
                sig["type"] = "method"
                sig["class"] = owner
            signatures.append(sig)

        child_owner = node.name if isinstance(node, ast.ClassDef) else None
        queue.extend((child, child_owner) for child in ast.iter_child_nodes(node))

    return signatures


def get_codebase_summary(repo_root: Path | None = None) -> str:
    """Build an LLM-consumable summary of all source modules.

    Includes module names, classes, functions with signatures, and line counts.
    """
    root = repo_root or get_repo_root()
    src_files = list_source_files(root)
    test_files = get_test_files(root)

    parts = ["# Codebase Summary\n"]
    target = crew.for_repo(root)
    parts.append(f"## Source Files ({', '.join(target.source_paths) if target else 'src/ouroboros/'})\n")

    for f in src_files:
        rel = f.relative_to(root)
        content = f.read_text(encoding="utf-8")
        line_count = len(content.splitlines())
        parts.append(f"### {rel} ({line_count} lines)")

        meta = extract_code_metadata(content, str(rel))
        
        if meta.classes:
            for cls in meta.classes:
                parts.append(f"  class {cls.name}")
                if cls.docstring:
                    parts.append(f"    \"\"\"{cls.docstring[:100]}...\"\"\"")
                for method in cls.methods:
                    args_str = ", ".join(method.args)
                    parts.append(f"    def {method.name}({args_str})")

        if meta.functions:
            for func in meta.functions:
                args_str = ", ".join(func.args)
                parts.append(f"  def {func.name}({args_str})")
        parts.append("")

    parts.append(f"## Test Files ({', '.join(target.test_paths) if target else 'tests/'})\n")
    for f in test_files:
        rel = f.relative_to(root)
        line_count = len(f.read_text(encoding="utf-8").splitlines())
        parts.append(f"### {rel} ({line_count} lines)")

        sigs = get_function_signatures(f)
        if sigs:
            for sig in sigs:
                args_str = ", ".join(sig["args"])
                parts.append(f"  {sig['name']}({args_str}) [line {sig['line']}]")
        parts.append("")

    return "\n".join(parts)


_TEST_PATH_RE = re.compile(r"\btests/[\w./-]*?\w+\.py\b")
_DEF_RE = re.compile(r"^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+(\w+)", re.MULTILINE)


def _imported_modules(test_file: Path) -> List[str]:
    """Names of the ouroboros modules a test file imports, in order."""
    try:
        tree = ast.parse(test_file.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return []
    dotted: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            dotted += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            dotted.append(node.module)
            dotted += [f"{node.module}.{alias.name}" for alias in node.names]
    found = [re.fullmatch(r"(?:src\.)?ouroboros\.(\w+)(?:\.\w+)?", name) for name in dotted]
    return [m.group(1) for m in found if m]


def modules_under_test(text: str, target_files: Iterable[str], repo_root: Path) -> List[str]:
    """The source files a task is about, surest evidence first.

    A module named in the text settles it. Failing that, what the task's test
    files are called, then what they import, then a function named in the text
    that only one module defines.
    """
    sources = {p.stem: p for p in list_source_files(repo_root)}

    def paths(stems: Iterable[str]) -> List[str]:
        return [sources[s].relative_to(repo_root).as_posix() for s in dict.fromkeys(stems) if s in sources]

    named = paths(a or b for a, b in re.findall(r"(?<!\w)([a-z_]\w*)\.py\b|\bouroboros\.(\w+)", text))
    if named:
        return named

    tests = [f for f in dict.fromkeys([*target_files, *_TEST_PATH_RE.findall(text)])
             if Path(f).name.startswith("test_") and f.endswith(".py")]
    by_name = []
    for f in tests:
        stem = Path(f).stem[len("test_"):] + "_"
        fits = [s for s in sources if stem.startswith(s + "_")]
        by_name += [max(fits, key=len)] if fits else []
    if by_name:
        return paths(by_name)
    imported = paths(m for f in tests for m in _imported_modules(repo_root / f))
    if imported or not tests:
        return imported

    words = {w for w in re.findall(r"\w+", text) if "_" in w.strip("_") or w.startswith("_")}
    owners: Dict[str, List[str]] = {}
    for stem, path in sources.items():
        for name in words & set(_DEF_RE.findall(path.read_text(encoding="utf-8"))):
            owners.setdefault(name, []).append(stem)
    return paths(found[0] for _, found in sorted(owners.items()) if len(found) == 1)


def excerpt_module(source: str, text: str, limit: int) -> str:
    """A module in at most `limit` characters: whole if it fits, otherwise the
    functions and classes `text` names, the constants they use, and the
    signature of everything else."""
    if len(source) <= limit:
        return source
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source[:limit]
    lines = source.splitlines()
    words = set(re.findall(r"\w+", text))
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def code(first: ast.AST, last_line: int) -> str:
        start = min([first.lineno, *(d.lineno for d in getattr(first, "decorator_list", []))])
        return "\n".join(lines[start - 1:last_line])

    named: List[str] = []
    outline: List[str] = []
    room = limit

    def visit(body: List[ast.stmt]) -> None:
        nonlocal room
        for node in body:
            if not isinstance(node, kinds):
                continue
            whole = code(node, node.end_lineno)
            # At most two thirds for named code, so the outline still fits.
            if node.name in words and len(whole) <= room - limit // 3:
                named.append(whole)
                room -= len(whole) + 2
                continue
            outline.append(code(node, max(node.lineno, node.body[0].lineno - 1)))
            if isinstance(node, ast.ClassDef):
                visit(node.body)

    visit(tree.body)
    if not named:
        # Nothing named fits: the start of the file says more than names alone.
        for node in tree.body:
            whole = code(node, node.end_lineno)
            if len(whole) > room - limit // 3:
                break
            named.append(whole)
            room -= len(whole) + 2
    used = set(re.findall(r"\w+", "\n".join(named)))
    constants = [code(n, n.end_lineno) for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                 and n.end_lineno - n.lineno < 5
                 and any(isinstance(t, ast.Name) and t.id in used
                         for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
    constants = [c for c in constants if c not in named]
    parts = ["\n".join(constants), "\n\n".join(named), "# ... signatures of the rest:\n" + "\n".join(outline)]
    return "\n\n".join(p for p in parts if p)[:limit]
