"""What a change touched: files, functions, names, who wrote those lines before, who calls them."""
from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

TEST_FILE = re.compile(r"(^|/)(tests?|testing|_tests?)/|(^|/)(test_[^/]*|[^/]*_tests?|tests?|conftest)\.py$")
TEST_FOLDER = re.compile(r"(^|/)(tests?|testing|_tests?)/")
NOT_SOURCE = re.compile(r"(^|/)(docs?|examples?|benchmarks?|bench|scripts|tools|noxfile\.py|setup\.py|tasks\.py|conf\.py)(/|$)")
FIX = re.compile(r"\b(fix(e[sd]|ing)?|bug(fix)?|hotfix|regress(ion|ed)|crash(es|ed)?|incorrect(ly)?|broken|resolve[sd]?|correct(s|ed|ly)?"
                 r"|wrong(ly)?|prevent(s|ed)?|repair(s|ed)?|handle missing)\b", re.I)
REFACTOR = re.compile(r"\b(refactor(ing|ed|s)?|clean ?up|simplif(y|ies|ied)|rename[sd]?|reformat|lint|typing|type hints?|docs?|typos?|black|move[sd]?|style)\b", re.I)


def git(repo: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", *args],
                          capture_output=True, text=True, errors="replace")
    if check and done.returncode:
        raise RuntimeError(f"git {' '.join(args[:3])}: {done.stderr.strip()[:400]}")
    return done.stdout


def is_test(path: str, source: str = "") -> bool:
    """A test by its place, or by its name when it also holds tests: src/app/test_runner.py may be ordinary code."""
    if TEST_FOLDER.search(path) or path.endswith("conftest.py"):
        return True
    return bool(TEST_FILE.search(path)) and (not source or bool(re.search(r"^\s*(async )?def test|^class \w*Test|^import pytest|^import unittest", source, re.M)))


@dataclass
class Function:
    file: str
    name: str                       # qualified: Class.method
    first: int
    last: int
    node: ast.AST = field(repr=False, default=None)

    @property
    def id(self) -> str:
        return f"{self.file}::{self.name}"

    @property
    def short(self) -> str:
        return self.name.split(".")[-1]


@dataclass
class Change:
    base: str
    head: str
    claim: str                      # commit message, or pull request title and text
    files: Dict[str, str] = field(default_factory=dict)            # path -> A/M/D
    source: List[str] = field(default_factory=list)                # changed .py files that are not tests
    tests: List[str] = field(default_factory=list)                 # changed test files (any type, under tests/)
    old_lines: Dict[str, Set[int]] = field(default_factory=dict)   # lines removed or rewritten, in the old file
    new_lines: Dict[str, Set[int]] = field(default_factory=dict)
    changed: List[str] = field(default_factory=list)               # function ids present before and after
    added: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    nearby: List[str] = field(default_factory=list)                # unchanged functions that use what changed
    new_names: Dict[str, List[str]] = field(default_factory=dict)  # file -> top-level names only the new code has
    new_words: Set[str] = field(default_factory=set)               # identifiers only the new code has
    strings: List[str] = field(default_factory=list)
    ints: List[int] = field(default_factory=list)
    old_functions: Dict[str, Function] = field(default_factory=dict)
    new_functions: Dict[str, Function] = field(default_factory=dict)
    earlier: List["Earlier"] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.claim.strip().splitlines()[0] if self.claim.strip() else ""

    @property
    def kind(self) -> str:
        return claim_kind(self.claim)


@dataclass
class Earlier:
    """An earlier change to the same function."""
    function: str
    commit: str
    title: str
    days: float
    rewrote: bool                   # this change replaces lines the earlier one wrote


def claim_kind(claim: str) -> str:
    title = claim.strip().splitlines()[0] if claim.strip() else ""
    typed = re.match(r"^\W*(?:\[[^\]]*\]\s*)?(?:ouroboros:\s*)?(fix(?:_bug|_test)?|bugfix|hotfix|feat(?:ure)?|add_feature|refactor|chore|docs?|test|add_test|perf|style|build|ci)\b(\([^)]*\))?!?\s*[:\-]", title, re.I)
    if typed:
        word = typed.group(1).lower()
        if word.startswith(("fix", "bug", "hot")) and word != "fix_test":
            return "fix"
        if word.startswith(("feat", "add_f", "perf")):
            return "feature"
        return "tidy"
    if FIX.search(title):
        return "fix"
    if REFACTOR.search(title):
        return "tidy"
    body = claim[:1500]
    if re.search(r"\b(fix(e[sd])?|close[sd]?|resolve[sd]?)\s+(#\d+|https?://\S+/issues/\d+)", body, re.I) and not re.search(
            r"\b(add|support|implement|allow|introduce|new)\b", title, re.I):
        return "fix"
    return "feature"


# -------------------------------------------------------------------- reading code

def functions_in(source: str, file: str) -> Dict[str, Function]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return {}
    out: Dict[str, Function] = {}

    def walk(node, stack):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([child.lineno] + [d.lineno for d in child.decorator_list])
                name = ".".join(stack + [child.name])
                out[f"{file}::{name}"] = Function(file, name, first, child.end_lineno or child.lineno, child)
                walk(child, stack + [child.name, "<locals>"])
            elif isinstance(child, ast.ClassDef):
                walk(child, stack + [child.name])
            elif not isinstance(child, ast.expr):
                walk(child, stack)

    walk(tree, [])
    return out


def _shape(node: ast.AST) -> str:
    """A function without its docstring and annotations: what it does, not how it is described."""
    node = ast.parse(ast.unparse(node)).body[0]
    for inner in ast.walk(node):
        if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = inner.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                inner.body = body[1:] or [ast.Pass()]
        if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner.returns = None
            for arg in inner.args.args + inner.args.kwonlyargs + inner.args.posonlyargs + [inner.args.vararg, inner.args.kwarg]:
                if arg is not None:
                    arg.annotation = None
        if isinstance(inner, ast.AnnAssign) and inner.value is not None:
            inner.annotation = ast.Constant(value=None)
    return ast.dump(node)


def _module_statements(source: str) -> Dict[str, str]:
    """Top-level (and class-level) names -> what they are set to, functions excluded."""
    out: Dict[str, str] = {}
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return out

    def names(target):
        if isinstance(target, ast.Name):
            yield target.id
        elif isinstance(target, (ast.Tuple, ast.List)):
            for t in target.elts:
                yield from names(t)

    def walk(body, prefix):
        for node in body:
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    for n in names(t):
                        out[prefix + n] = out.get(prefix + n, "") + ast.dump(node.value) if node.value else ""
            elif isinstance(node, ast.ClassDef):
                out[prefix + node.name] = "class " + ast.dump(ast.Tuple(elts=node.bases + node.decorator_list, ctx=ast.Load()))
                walk(node.body, prefix + node.name + ".")
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                for part in ("body", "orelse", "finalbody"):
                    walk(getattr(node, part, []) or [], prefix)
                for h in getattr(node, "handlers", []):
                    walk(h.body, prefix)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    out[prefix + (alias.asname or alias.name.split(".")[0])] = "import"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[prefix + node.name] = "def"

    walk(tree.body, "")
    return out


def _words(source: str) -> Set[str]:
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", source))


def _constants(source_lines: List[str], lines: Iterable[int]) -> Tuple[List[str], List[int]]:
    strings, ints = [], []
    for n in sorted(lines):
        if 0 < n <= len(source_lines):
            text = source_lines[n - 1].strip()
            for m in re.finditer(r"""(['"])((?:\\.|(?!\1).){1,24})\1""", text):
                try:
                    strings.append(ast.literal_eval(m.group(0)))
                except (SyntaxError, ValueError):
                    pass
            ints += [int(m) for m in re.findall(r"(?<![\w.])(\d{1,6})(?![\w.])", text)]
    keep = [s for s in dict.fromkeys(strings) if isinstance(s, str) and not re.fullmatch(r"[A-Za-z_]{8,}", s)]
    return keep, list(dict.fromkeys(ints))


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def read_change(repo: Path, base: str, head: str, claim: Optional[str] = None, history_days: float = 7) -> Change:
    base = git(repo, "rev-parse", "--verify", base + "^{commit}").strip()
    head = git(repo, "rev-parse", "--verify", head + "^{commit}").strip()
    if claim is None:
        claim = git(repo, "log", "--reverse", "--format=%B", f"{base}..{head}") or git(repo, "log", "-1", "--format=%B", head)
    change = Change(base, head, claim)
    for row in git(repo, "diff", "--no-renames", "--name-status", base, head).splitlines():
        status, path = row.split("\t", 1)
        change.files[path] = status[0]
        named = TEST_FILE.search(path) and not TEST_FOLDER.search(path)
        if is_test(path, git(repo, "show", f"{base if status[0] == 'D' else head}:{path}", check=False) if named else ""):
            change.tests.append(path)
        elif path.endswith((".py", ".pyi")) and not NOT_SOURCE.search(path):
            change.source.append(path)

    all_old, all_new = set(), set()
    wanted_names: Dict[str, Set[str]] = {}
    for path in change.source:
        old = git(repo, "show", f"{base}:{path}", check=False) if change.files[path] != "A" else ""
        new = git(repo, "show", f"{head}:{path}", check=False) if change.files[path] != "D" else ""
        removed, added = set(), set()
        for line in git(repo, "diff", "--no-renames", "-U0", base, head, "--", path).splitlines():
            m = HUNK.match(line)
            if m:
                a, an, b, bn = int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1)
                removed |= set(range(a, a + an))
                added |= set(range(b, b + bn))
        change.old_lines[path], change.new_lines[path] = removed, added
        before, after = functions_in(old, path), functions_in(new, path)
        change.old_functions.update(before)
        change.new_functions.update(after)
        touched = []
        for fid in after:
            if fid not in before:
                change.added.append(fid)
            elif _shape(before[fid].node) != _shape(after[fid].node):
                touched.append(fid)
        # A changed nested function also changes the one around it.
        change.changed += touched
        change.removed += [fid for fid in before if fid not in after]
        s_old, s_new = _module_statements(old), _module_statements(new)
        if change.files[path] == "M":
            change.new_names[path] = [n for n in s_new if n not in s_old and "." not in n]
        moved = {n.split(".")[-1] for n in set(s_old) | set(s_new)
                 if s_old.get(n) != s_new.get(n) and s_new.get(n) not in ("import", "def") and s_old.get(n) not in ("import", "def")}
        wanted_names[path] = moved
        all_old |= _words(old)
        all_new |= _words(new)
        strings, ints = _constants(new.splitlines(), added)
        strings2, ints2 = _constants(old.splitlines(), removed)
        change.strings += strings + strings2
        change.ints += ints + ints2
        for fid, fn in after.items():
            if fid in before and fid not in touched and moved:
                used = {n.id for n in ast.walk(fn.node) if isinstance(n, ast.Name)} | {
                    n.attr for n in ast.walk(fn.node) if isinstance(n, ast.Attribute)}
                if used & moved:
                    change.nearby.append(fid)
    change.new_words = all_new - all_old
    change.strings = list(dict.fromkeys(change.strings))[:12]
    change.ints = list(dict.fromkeys(change.ints))[:8]
    change.earlier = _earlier_changes(repo, change, history_days)
    return change


# -------------------------------------------------------------------- who wrote these lines before

def _earlier_changes(repo: Path, change: Change, days: float) -> List[Earlier]:
    """Changes to the same functions in the days before this one."""
    when = int(git(repo, "log", "-1", "--format=%ct", change.head).strip() or 0)
    out: Dict[Tuple[str, str], Earlier] = {}
    for path in change.source:
        fids = [f for f in change.changed if f.startswith(path + "::")]
        if not fids or change.files[path] != "M":
            continue
        recent = git(repo, "log", "--format=%H %ct %s", f"--since={when - int(days * 86400)}", change.base, "--", path, check=False)
        commits = {}
        for row in recent.splitlines()[:30]:
            sha, stamp, title = row.split(" ", 2)
            commits[sha] = (int(stamp), title)
        if not commits:
            continue
        wrote: Dict[int, str] = {}
        for row in git(repo, "blame", "--line-porcelain", change.base, "--", path, check=False).splitlines():
            m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", row)
            if m:
                wrote[int(m[2])] = m[1]
        for fid in fids:
            old = change.old_functions[fid]
            replaced = {wrote.get(n) for n in change.old_lines[path] if old.first <= n <= old.last}
            inside = {wrote.get(n) for n in range(old.first, old.last + 1)}
            for sha in inside & set(commits):
                stamp, title = commits[sha]
                out[(fid, sha)] = Earlier(fid, sha, title, round((when - stamp) / 86400, 2), sha in replaced)
    return list(out.values())


# -------------------------------------------------------------------- who calls it

LOGGY = re.compile(r"(^|\.)(log|logger|logging|_log|_logger|LOG|LOGGER)(\.|$)|(^|\.)(print|echo|secho|warn|_?notify\w*|notification)$")


@dataclass
class Callers:
    count: int = 0
    where: List[str] = field(default_factory=list)
    constants: Dict[str, Set[str]] = field(default_factory=dict)    # parameter -> literal values passed
    open_params: Set[str] = field(default_factory=set)              # parameters given something not a literal
    only_logged: bool = False


def callers_of(tree_root: Path, fn: Function, files: Iterable[Path]) -> Callers:
    """Every call in the project (tests left out) to a function of this name."""
    out = Callers()
    logged = 0
    args = fn.node.args
    names = [a.arg for a in args.posonlyargs + args.args]
    if "." in fn.name and names and names[0] in ("self", "cls"):
        names = names[1:]
    defaults = dict(zip(reversed([a.arg for a in args.posonlyargs + args.args]), reversed(args.defaults)))
    defaults.update({a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None})
    names_all = names + [a.arg for a in args.kwonlyargs]
    for path in files:
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            if fn.short not in source:
                continue
            tree = ast.parse(source)
        except (SyntaxError, ValueError, OSError):
            continue

        def visit(node, sink):
            nonlocal logged
            if isinstance(node, ast.Call):
                called = ast.unparse(node.func) if isinstance(node.func, (ast.Name, ast.Attribute)) else ""
                if called.split(".")[-1] == fn.short and called:
                    out.count += 1
                    out.where.append(f"{path.relative_to(tree_root)}:{node.lineno}")
                    logged += sink
                    given = dict(zip(names, node.args))
                    given.update({k.arg: k.value for k in node.keywords if k.arg})
                    spread = any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords)
                    for name in names_all:
                        value = given.get(name, defaults.get(name))
                        if spread or value is None or not isinstance(value, ast.Constant):
                            out.open_params.add(name)
                        else:
                            out.constants.setdefault(name, set()).add(repr(value.value))
                inner = sink or bool(LOGGY.search(called))
                for child in ast.iter_child_nodes(node):
                    visit(child, inner)
                return
            if isinstance(node, (ast.Name, ast.Attribute)):
                # Handed around as a value: anything could call it.
                pass
            for child in ast.iter_child_nodes(node):
                visit(child, sink if isinstance(node, ast.expr) else False)

        visit(tree, False)
        passed = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == fn.short and isinstance(n.ctx, ast.Load))
        direct = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fn.short)
        if passed > direct:
            out.open_params.update(names_all)
            out.count += passed - direct
    out.only_logged = out.count > 0 and logged == out.count
    return out
