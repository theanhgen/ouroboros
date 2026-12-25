"""What the solver loop can do: read, search, edit and run tests on a copy.

The copy lives in memory. A read or a search never touches a path the model
named, so there is nothing to escape from; every test run gets a fresh
directory written out from memory and thrown away after, so nothing a
model-written test leaves behind reaches the next run, the caller's checkout,
or a program running outside the jail.
"""

import ast
import difflib
import fnmatch
import logging
import os
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import jail, lessons, llm
from .test_runner import FailureDetail, RunnerOutcome, _test_workers

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 1_000_000  # journal.txt is 3 MB and nothing reads it
WHOLE_FILE_LINES = 300
MAX_READ_LINES = 400
MAX_RESULT_CHARS = 14_000
MAX_FAILURE_CHARS = 3_000
MAX_FAILURES_SHOWN = 5
MAX_MATCHES = 60
TEST_TIMEOUT = 150
SUITE_TIMEOUT = 600
PYTHON_TIMEOUT = 30
MAX_CHILD_FILE = 64 * 1024 * 1024
MAX_CHILD_MEMORY = 6 * 1024 ** 3


class NoJail(RuntimeError):
    """Model-written code would have to run uncontained."""


@dataclass
class FileEdit:
    """One changed file, with the field names improvement.CodeChange uses."""

    file_path: str
    original_content: str
    new_content: str
    existed_before: bool
    description: str = ""


@dataclass
class TestRun:
    outcome: RunnerOutcome
    passed_ids: frozenset
    failed_ids: frozenset
    error_ids: frozenset
    note: str = ""

    __test__ = False  # not a test class, whatever pytest thinks of the name


def clip(text: str, limit: int, label: str = "output") -> str:
    """Head and tail of an over-long text; a traceback's point is at its end."""
    if len(text) <= limit:
        return text
    head = limit // 3
    return f"{text[:head]}\n... [{label}: {len(text) - limit} characters left out] ...\n{text[head - limit:]}"


def is_test_path(path: str) -> bool:
    return path.startswith("tests/")


def rewritten_tests(old: str, new: str) -> bool:
    """Whether an edit to a test file changes or drops anything it already had."""
    try:
        return bool(lessons._statements(old) - lessons._statements(new))
    except SyntaxError:
        return True


class Workspace:
    """A repository copy with the agent's edits on top.

    can_write(path) and check(path, content) return why not, or None. Both come
    from the cycle, so the loop refuses early exactly what the cycle's own
    gates would refuse at the end.
    """

    def __init__(self, repo_root: Path, can_write: Callable[[str], Optional[str]],
                 check: Callable[[str, str], Optional[str]]):
        # On macOS no second jail can be built inside the bench's; it will do.
        self.jailed = jail.available()
        if not self.jailed and not jail.inside():
            raise NoJail("bubblewrap is missing or cannot make a jail here")
        self.can_write, self.check = can_write, check
        self._base: Dict[str, bytes] = self._load(repo_root)
        self._edits: Dict[str, str] = {}
        self.version = 0  # counts edits, so a result can say which code it was for
        self._runs = 0
        self._tmp = Path(tempfile.mkdtemp(prefix="ouroboros-solve-"))
        self._git: Optional[Path] = None

    def close(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    @staticmethod
    def _load(root: Path) -> Dict[str, bytes]:
        proc = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True)
        if proc.returncode == 0 and proc.stdout:
            names = proc.stdout.decode("utf-8", "surrogateescape").split("\0")
        else:
            names = [p.relative_to(root).as_posix() for p in root.rglob("*") if ".git" not in p.parts]
        files = {}
        for name in filter(None, names):
            path = root / name
            # bench/ holds the answers to the bugs the bench seeds.
            if name.startswith("bench/") or path.is_symlink() or not path.is_file():
                continue
            if path.stat().st_size <= MAX_FILE_BYTES:
                files[name] = path.read_bytes()
        return files

    # -- contents ----------------------------------------------------------

    def original(self, path: str) -> Optional[str]:
        data = self._base.get(path)
        return None if data is None else data.decode("utf-8", "replace")

    def text(self, path: str) -> Optional[str]:
        return self._edits[path] if path in self._edits else self.original(path)

    def paths(self) -> List[str]:
        return sorted(set(self._base) | set(self._edits))

    def changes(self) -> List[FileEdit]:
        return [FileEdit(p, self.original(p) or "", new, p in self._base, f"edit {p}")
                for p, new in sorted(self._edits.items()) if new != self.original(p)]

    def changed(self, tests: bool) -> List[str]:
        return [c.file_path for c in self.changes() if is_test_path(c.file_path) == tests]

    def diff(self, limit: int = 8_000) -> str:
        out = []
        for c in self.changes():
            out.extend(difflib.unified_diff(
                c.original_content.splitlines(), c.new_content.splitlines(),
                f"a/{c.file_path}", f"b/{c.file_path}", lineterm="", n=2))
        return clip("\n".join(out), limit, "diff")

    def clean_path(self, raw: str) -> str:
        path = str(raw or "").strip().strip("`'\"").replace("\\", "/")
        path = os.path.normpath(path) if path else ""
        path = path.lstrip("/")
        if path and self.text(path) is None:
            # "/work/repo/src/ouroboros/x.py", or "ouroboros/x.py" for short.
            hits = [p for p in self.paths() if p.endswith("/" + path) or path.endswith("/" + p)]
            if len(hits) == 1:
                return hits[0]
        return path

    def _missing(self, path: str) -> str:
        name = path.rsplit("/", 1)[-1]
        names = {p.rsplit("/", 1)[-1]: p for p in self.paths()}
        near = [names[n] for n in difflib.get_close_matches(name, list(names), n=3, cutoff=0.6)]
        return f"no such file: {path}" + (f" (did you mean {', '.join(near)}?)" if near else "")

    # -- reading -----------------------------------------------------------

    def read(self, path: str, start: Optional[int] = None, end: Optional[int] = None) -> str:
        path = self.clean_path(path)
        text = self.text(path)
        if text is None:
            under = [p for p in self.paths() if p.startswith(path.rstrip("/") + "/")]
            if under:
                return f"{path}/ is a directory:\n" + "\n".join(under[:200])
            return "error: " + self._missing(path)
        lines = text.splitlines()
        if start is None and len(lines) > WHOLE_FILE_LINES:
            return (f"{path} has {len(lines)} lines. Its outline; read the line range you need:\n"
                    + self.outline(path))
        first = max(1, start or 1)
        last = min(len(lines), end or (first + MAX_READ_LINES - 1), first + MAX_READ_LINES - 1)
        if first > len(lines):
            return f"error: {path} has only {len(lines)} lines"
        body = "\n".join(f"{n}| {lines[n - 1]}" for n in range(first, last + 1))
        more = f"\n... {len(lines) - last} more lines" if last < len(lines) else ""
        return clip(f"{path} lines {first}-{last} of {len(lines)}:\n{body}{more}", MAX_RESULT_CHARS, path)

    def outline(self, path: str, limit: int = 160) -> str:
        """Every class and function with its line range."""
        try:
            tree = ast.parse(self.text(path) or "")
        except SyntaxError as exc:
            return f"(does not parse: {exc})"
        rows: List[str] = []

        def walk(body, indent):
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    kind = "class" if isinstance(node, ast.ClassDef) else "def"
                    args = "" if kind == "class" else f"({ast.unparse(node.args)})"
                    rows.append(f"{node.lineno}-{node.end_lineno}| {indent}{kind} {node.name}{args[:120]}")
                    if kind == "class":
                        walk(node.body, indent + "  ")

        walk(tree.body, "")
        extra = [f"... and {len(rows) - limit} more"] if len(rows) > limit else []
        return "\n".join(rows[:limit] + extra) or "(no functions or classes)"

    def grep(self, pattern: str, where: str = "") -> str:
        if not pattern:
            return "error: grep needs a pattern"
        try:
            rx = re.compile(pattern)
        except re.error:
            rx = re.compile(re.escape(pattern))
        where = where.strip().strip("`'\"").removeprefix("./").rstrip("/")

        def wanted(p: str) -> bool:
            if not where or where == ".":
                return p.startswith(("src/", "tests/")) or p.endswith((".md", ".toml"))
            return p == where or p.startswith(where + "/") or fnmatch.fnmatch(p, where) or p.endswith("/" + where)

        hits, total = [], 0
        for path in sorted(filter(wanted, self.paths()), key=lambda p: (is_test_path(p), p)):
            for n, line in enumerate((self.text(path) or "").splitlines(), 1):
                if rx.search(line):
                    total += 1
                    if len(hits) < MAX_MATCHES:
                        hits.append(f"{path}:{n}: {line.strip()[:200]}")
        if not hits:
            return f"no match for {pattern!r}" + (f" in {where}" if where else "")
        more = f"\n... {total - len(hits)} more matches; narrow the pattern or the path" if total > len(hits) else ""
        return clip("\n".join(hits) + more, MAX_RESULT_CHARS, "matches")

    # -- writing -----------------------------------------------------------

    def _refusal(self, path: str) -> Optional[str]:
        if not path or path.startswith(".."):
            return "that path is outside the repository"
        return self.can_write(path)

    def edit(self, path: str, search: str, replace: str) -> str:
        path = self.clean_path(path)
        current = self.text(path)
        if current is None:
            if search.strip():
                return "error: " + self._missing(path)
            return self.create(path, replace)
        why = self._refusal(path)
        if why:
            return f"error: {why}"
        if not search.strip():
            return f"error: {path} exists; give the exact lines to replace"
        search, replace = _without_line_numbers(search, replace)
        search, replace = _same_line_ends(current, search, replace)
        new, errors = llm.apply_edit_blocks({path: current}, [(path, search, replace)])
        if errors:
            return "error: " + "; ".join(errors)
        return self._write(path, new[path])

    def create(self, path: str, content: str) -> str:
        path = self.clean_path(path)
        why = self._refusal(path)
        if why:
            return f"error: {why}"
        if (self.text(path) or "").strip():
            return f"error: {path} already exists; change it with edit"
        return self._write(path, content if content.endswith("\n") else content + "\n")

    def undo(self, path: str = "") -> str:
        path = self.clean_path(path)
        gone = [p for p in self._edits if path in ("", "all", ".") or p == path]
        if not gone:
            return f"error: nothing to undo{f' in {path}' if path else ''}"
        for p in gone:
            del self._edits[p]
        self.version += 1
        return f"back to the original: {', '.join(gone)}"

    def _write(self, path: str, content: str) -> str:
        before = self.text(path) or ""
        if content == before:
            return "error: that edit changes nothing"
        why = self.check(path, content)
        if why:
            # Refused rather than applied and reported: a weak model builds on a
            # broken file for five replies before it looks back.
            return f"error: not applied, the result would be invalid: {why}"
        self._edits[path] = content
        self.version += 1
        old, new = before.splitlines(), content.splitlines()
        first = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
        tail = next((i for i, (a, b) in enumerate(zip(reversed(old), reversed(new))) if a != b),
                    min(len(old), len(new)))
        last = max(first + 1, len(new) - tail)
        lo, hi = max(0, first - 2), min(len(new), last + 2)
        shown = "\n".join(f"{n + 1}| {new[n]}" for n in range(lo, min(hi, lo + 40)))
        return f"edited {path}; it now reads:\n{shown}"

    # -- running -----------------------------------------------------------

    def _tree(self, overrides: Dict[str, Optional[str]]) -> Path:
        """A fresh directory holding the current files; None removes one."""
        self._runs += 1
        run = self._tmp / f"run-{self._runs}"
        tree = run / "repo"
        for extra in ("home", "tmp", "out"):
            (run / extra).mkdir(parents=True)
        contents: Dict[str, bytes] = dict(self._base)
        contents.update({p: t.encode("utf-8", "replace") for p, t in self._edits.items()})
        for p, t in overrides.items():
            contents.pop(p, None)
            if t is not None:
                contents[p] = t.encode("utf-8", "replace")
        self._write_files(tree, contents)
        if self._git is None:
            self._git = self._make_git()
        shutil.copytree(self._git, tree / ".git")
        return run

    @staticmethod
    def _write_files(tree: Path, contents: Dict[str, bytes]) -> None:
        for name, data in contents.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def _make_git(self) -> Path:
        """A one-commit history: some tests behave differently outside a repository."""
        seed = self._tmp / "seed"
        self._write_files(seed, self._base)
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self._tmp)}
        for args in (["init", "-q", "-b", "main"], ["add", "-A", "-f"],
                     ["-c", "user.name=solver", "-c", "user.email=solver@localhost",
                      "commit", "-q", "--no-verify", "-m", "snapshot"],
                     ["repack", "-a", "-d", "-q"]):
            subprocess.run(["git", *args], cwd=seed, check=True, capture_output=True, env=env)
        git = self._tmp / "git"
        shutil.move(str(seed / ".git"), git)
        shutil.rmtree(seed)
        return git

    def _spawn(self, run: Path, cmd: List[str], timeout: int, stdin: str = "") -> Tuple[int, str]:
        """Run `cmd` in the jail, in run/repo. No inherited environment: no keys."""
        tree = run / "repo"
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(run / "home"),
            "TMPDIR": str(run / "tmp"), "LANG": os.environ.get("LANG", "C.UTF-8"),
            "PYTHONPATH": str(tree / "src"), "PYTHONDONTWRITEBYTECODE": "1", "COLUMNS": "200",
        }
        env[jail.IN_JAIL_ENV] = "1"
        if self.jailed:
            cmd = jail.command(cmd, cwd=tree, writable=[run])

        def limits():
            resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_CHILD_FILE, MAX_CHILD_FILE))
            try:
                resource.setrlimit(resource.RLIMIT_AS, (MAX_CHILD_MEMORY, MAX_CHILD_MEMORY))
            except (ValueError, OSError):  # macOS refuses this one
                pass

        with tempfile.TemporaryFile("w+", errors="replace") as out:
            proc = subprocess.Popen(cmd, cwd=tree, env=env, stdout=out, stderr=subprocess.STDOUT,
                                    stdin=subprocess.PIPE, text=True, preexec_fn=limits,
                                    start_new_session=True)
            try:
                proc.communicate(stdin, timeout=timeout)
                code = proc.returncode
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, 9)
                except OSError:
                    proc.kill()
                proc.wait()
                code = -1
            except BrokenPipeError:
                code = proc.wait()
            size = out.seek(0, os.SEEK_END)
            out.seek(max(0, size - 400_000))
            text = out.read()
        return code, text + (f"\n(killed after {timeout}s)" if code == -1 else "")

    def python(self, code: str) -> str:
        if not code.strip():
            return "error: python needs code"
        run = self._tree({})
        try:
            status, out = self._spawn(run, [sys.executable, "-"], PYTHON_TIMEOUT, code)
        finally:
            shutil.rmtree(run, ignore_errors=True)
        return f"exit code {status}\n" + clip(out.strip() or "(printed nothing)", 6_000)

    def targets(self, raw: str) -> Tuple[List[str], Optional[str]]:
        """pytest arguments for what the model asked to run, or why not."""
        wanted = [t.strip("`'\",") for t in re.split(r"\s+", str(raw or "").strip()) if t.strip("`'\",")]
        if not wanted or wanted in (["all"], ["ALL"], ["tests"], ["tests/"], ["."]):
            return [], None
        out = []
        for item in wanted:
            path, sep, node = item.partition("::")
            if path.startswith("-") or path in ("pytest", "python"):
                continue
            clean = self.clean_path(path)
            if self.text(clean) is None:
                files = [p for p in self.paths() if is_test_path(p)
                         and re.search(rf"^\s*(?:async\s+)?def {re.escape(path)}\b", self.text(p) or "", re.M)]
                if sep or not files:
                    return [], self._missing(clean)
                out += [f"{p}::{path}" if _top_level(self.text(p) or "", path) else p for p in files]
            else:
                out.append(clean + sep + node)
        return list(dict.fromkeys(out)), None

    def test(self, targets: Sequence[str] = (), overrides: Optional[Dict[str, Optional[str]]] = None) -> TestRun:
        """Run pytest on `targets` (none: the whole suite) over the current files."""
        run = self._tree(overrides or {})
        report = run / "out" / "report.xml"
        cmd = [sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider",
               "-o", "addopts=", "-o", "junit_family=xunit1", f"--junitxml={report}"]
        workers = 0 if targets else _test_workers()
        if workers:
            cmd += ["-n", str(workers)]
        try:
            code, out = self._spawn(run, [*cmd, *targets], TEST_TIMEOUT if targets else SUITE_TIMEOUT)
            return _parse_report(report, code, out)
        finally:
            shutil.rmtree(run, ignore_errors=True)


_NUMBERED = re.compile(r"^\s*\d+\| ?")


def _without_line_numbers(search: str, replace: str) -> Tuple[str, str]:
    """Undo the "12| " prefixes of `read`, which models copy into their edits."""
    lines = [l for l in search.splitlines() if l.strip()]
    if not lines or not all(_NUMBERED.match(l) for l in lines):
        return search, replace

    def strip(text: str) -> str:
        return "".join(_NUMBERED.sub("", l, count=1) for l in text.splitlines(keepends=True))

    return strip(search), strip(replace)


def _same_line_ends(current: str, search: str, replace: str) -> Tuple[str, str]:
    """End both sides of an edit alike, or the last line runs into the next one."""
    if search not in current:  # matched by whole lines, so it must be whole lines
        return search.rstrip("\n") + "\n", replace.rstrip("\n") + "\n" if replace.strip() else ""
    if replace and search.endswith("\n") and not replace.endswith("\n"):
        return search, replace + "\n"
    if replace.endswith("\n") and not search.endswith("\n"):
        return search, replace[:-1]
    return search, replace


def _top_level(source: str, name: str) -> bool:
    return re.search(rf"^(?:async\s+)?def {re.escape(name)}\b", source, re.M) is not None


def _read_plain_file(path: Path, limit: int = 40_000_000) -> bytes:
    """The file's bytes, if the jailed run left a file there and not a link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return b""
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        return f.read() if stat.S_ISREG(info.st_mode) and info.st_size <= limit else b""


def _parse_report(report: Path, code: int, out: str) -> TestRun:
    outcome = RunnerOutcome(returncode=code, stdout=out[-20_000:])
    ids: Dict[str, set] = {"passed": set(), "failed": set(), "error": set()}
    data = _read_plain_file(report)
    try:
        cases = ET.fromstring(data).iter("testcase") if data else []
    except ET.ParseError:
        cases = []
    for case in cases:
        name, dotted = case.get("name") or "", case.get("classname") or ""
        path = case.get("file") or ""
        if not dotted:  # a file that could not be collected
            path, test_name = path or name.replace(".", "/") + ".py", ""
        else:
            module = (path or "").removesuffix(".py").replace("/", ".")
            cls = dotted[len(module) + 1:] if module and dotted.startswith(module + ".") else ""
            test_name = "::".join([*filter(None, cls.split(".")), name])
        test_id = f"{path}::{test_name}" if test_name else path
        bad = next((c for c in case if c.tag in ("failure", "error")), None)
        if bad is not None:
            kind = "failed" if bad.tag == "failure" else "error"
            if kind == "failed":
                outcome.failed += 1
            else:
                outcome.errors += 1
            ids[kind].add(test_id)
            outcome.failure_details.append(FailureDetail(
                test_name=test_name, file=path, line=None,
                message=(bad.get("message") or "")[:2_000], traceback=(bad.text or "").strip()))
        elif any(c.tag == "skipped" for c in case):
            outcome.skipped += 1
        else:
            outcome.passed += 1
            ids["passed"].add(test_id)
    bad_ids = ids["failed"] | ids["error"]
    return TestRun(outcome, frozenset(ids["passed"] - bad_ids), frozenset(ids["failed"]),
                   frozenset(ids["error"]))


def describe(run: TestRun, only: Optional[frozenset] = None) -> str:
    """A run's result for the model: every failure in full, or as much as fits.

    `only` keeps the failures it names and counts the rest.
    """
    o = run.outcome
    lines = [f"{o.passed} passed, {o.failed} failed, {o.errors} errors, {o.skipped} skipped"]
    if not o.total:
        lines.append(clip(o.stdout.strip() or f"pytest exited {o.returncode} and said nothing", 4_000))
    details = [d for d in o.failure_details
               if only is None or (f"{d.file}::{d.test_name}" if d.test_name else d.file) in only]
    hidden = len(o.failure_details) - len(details)
    seen: Dict[str, str] = {}
    shown = 0
    for d in details:
        name = f"{d.file}::{d.test_name}" if d.test_name else d.file
        cause = d.traceback.splitlines()[-1] if d.traceback else d.message
        if cause in seen or shown >= MAX_FAILURES_SHOWN:
            same = f": same error as {seen[cause]}" if cause in seen else f": {d.message.splitlines()[0][:200] if d.message else ''}"
            lines.append(f"FAILED {name}{same}")
            continue
        seen[cause] = name
        shown += 1
        lines.append(f"FAILED {name}\n{clip(d.traceback or d.message, MAX_FAILURE_CHARS, 'traceback')}")
    if hidden:
        lines.append(f"({hidden} other failures, already there before your change)")
    if run.note:
        lines.append(run.note)
    return clip("\n".join(lines), MAX_RESULT_CHARS, "failures")

