"""Which source files an agent is told about: those its task's tests import.

Ouroboros puts a summary of the whole codebase in its first prompt. That works
for its own 36 files and not for sympy's 1,500. The rule here uses only what the
agent may see (the tests, and the code before the fix), never the fix: follow
imports breadth-first from the failing test files, and stop at the size of
Ouroboros itself. The agent can still read and grep everything.
"""

from __future__ import annotations

import ast
from pathlib import Path

MAX_FILES = 36
MAX_LINES = 20_000


def _index(snap: Path, roots: list[str]) -> dict[str, Path]:
    """module name -> file, for the project's own source."""
    out = {}
    for root in roots:
        top = snap / root
        # src/ holds packages; any other root is a package directory itself.
        base = top if root == "src/" else top.parent
        if root.startswith("src/"):
            base = snap / "src"
        for path in sorted(top.rglob("*.py")):
            parts = path.relative_to(base).with_suffix("").parts
            out[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return out


def _imports(path: Path, module: str) -> list[str]:
    """Dotted names path imports, most specific first, in source order."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError):
        return []
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = package.split(".")[: len(package.split(".")) - node.level + 1] if package else []
                base = ".".join([*up, base] if base else up)
            out += [f"{base}.{a.name}" for a in node.names] + [base]
    return out


def focus(snap: Path, roots: list[str], test_files: list[str]) -> list[str]:
    index = _index(snap, roots)

    def resolve(name: str) -> str | None:
        while name:
            if name in index:
                return name
            name = name.rpartition(".")[0]
        return None

    queue, seen, picked, lines = [], set(), [], 0
    for rel in test_files:
        queue += _imports(snap / rel, "")
    while queue and len(picked) < MAX_FILES:
        name = resolve(queue.pop(0))
        if name is None or name in seen:
            continue
        seen.add(name)
        size = len(index[name].read_bytes().splitlines())
        if lines + size <= MAX_LINES:
            lines += size
            picked.append(str(index[name].relative_to(snap)))
        queue += _imports(index[name], name)
    return sorted(picked)
