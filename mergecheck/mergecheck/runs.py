"""Build the four mixes of old/new code and old/new tests, run them, read back what was seen."""
from __future__ import annotations

import ast
import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from . import sandbox
from .change import NOT_SOURCE, TEST_FILE, Change, is_test

try:
    import tomllib
except ImportError:  # Python 3.10 and older
    tomllib = None


@dataclass
class Seen:
    """What one run of the tests showed."""
    outcome: Dict[str, str] = field(default_factory=dict)      # test -> passed / failed / skipped ...
    message: Dict[str, str] = field(default_factory=dict)
    where: Dict[str, str] = field(default_factory=dict)
    broken_files: Dict[str, str] = field(default_factory=dict)  # test file that could not be loaded -> why
    calls: List[dict] = field(default_factory=list)
    touched: Dict[str, dict] = field(default_factory=dict)
    finished: bool = False
    log: str = ""
    seconds: float = 0.0

    def passed(self) -> Set[str]:
        return {t for t, o in self.outcome.items() if o == "passed"}


def checkout(repo: Path, rev: str, into: Path, paths: Optional[List[str]] = None) -> None:
    into.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "GIT_INDEX_FILE": str(into) + ".index"}
    for i in range(0, len(paths) if paths is not None else 1, 200):
        what = paths[i:i + 200] if paths is not None else ["."]
        done = subprocess.run(["git", "-C", str(repo), f"--work-tree={into}", "checkout", "-f", "-q", rev, "--", *what],
                              capture_output=True, text=True, env=env, cwd=repo)
        if done.returncode:
            raise RuntimeError("cannot check out %s: %s" % (rev[:10], done.stderr.strip()[:300]))
    Path(str(into) + ".index").unlink(missing_ok=True)


def import_roots(tree: Path) -> List[str]:
    roots = [d for d in ("src", "lib", "python") if (tree / d).is_dir() and any(
        (p / "__init__.py").exists() or p.suffix == ".py" or (p.is_dir() and any(p.glob("*.py"))) for p in (tree / d).iterdir())]
    if (tree / "src").is_dir() and "src" not in roots:
        roots.append("src")
    return roots + ["."]


def fill_generated(tree: Path, roots: List[str], site: List[str], old: Optional[Path] = None) -> List[str]:
    """Copy files a build step writes (such as _version.py) from the installed copy of the project."""
    done = []
    for root in roots:
        for package in sorted((tree / root).iterdir()):
            if not (package / "__init__.py").is_file() or TEST_FILE.search(package.name + "/"):
                continue
            for where in site:
                installed = Path(where) / package.name
                if not installed.is_dir():
                    continue
                for path in installed.rglob("*version*.py"):
                    target = package / path.relative_to(installed)
                    if not target.exists() and target.parent.is_dir():
                        shutil.copyfile(path, target)
                        done.append(str(target.relative_to(tree)))
                for path in installed.rglob("*.so"):
                    target = package / path.relative_to(installed)
                    if not target.exists() and target.parent.is_dir():
                        shutil.copyfile(path, target)
    return done


DROP_WITH_VALUE = {"-n", "--numprocesses", "--dist", "--maxprocesses", "-m", "-k", "--junitxml", "--junit-xml", "--html",
                   "--rootdir", "--basetemp", "--timeout", "--durations"}
KEEP_WITH_VALUE = {"-p", "-W", "-c", "-o", "--import-mode", "--ignore", "--deselect", "--override-ini"}
DROP = re.compile(r"^(--(no-)?cov|--numprocesses=|-n\w*\d|-nauto|-nlogical|--dist|--maxfail|--durations|-x$|--exitfirst|--junit|--html|--timeout|"
                  r"--benchmark|--reruns|--randomly|--random|--codspeed|--ruff|--mypy|--flake8|--black|--isort|--pylint|--ff|--lf|"
                  r"--failed-first|--last-failed|--nf|--sw|--stepwise|-[qv]+$|--tb|-r\w*$|--color|--pdb|-l$|--showlocals|--memray|--snapshot|--pastebin|"
                  r"--test-group|--splits|--group|--doctest-modules|--doctest-glob)")


def project_addopts(tree: Path) -> List[str]:
    """The project's own pytest options, without the ones that only fit its own CI."""
    raw: object = ""
    for name in ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"):
        path = tree / name
        if not path.is_file():
            continue
        try:
            if name.endswith(".toml"):
                if tomllib is None:
                    continue
                tool = tomllib.loads(path.read_text(encoding="utf-8")).get("tool", {}).get("pytest", {})
                conf = tool.get("ini_options", tool)
                if not conf:
                    continue
                raw = conf.get("addopts", "")
            else:
                ini = configparser.RawConfigParser(strict=False)
                ini.read_string(path.read_text(encoding="utf-8"))
                section = "tool:pytest" if name == "setup.cfg" else "pytest"
                if not ini.has_section(section):
                    continue
                raw = ini.get(section, "addopts", fallback="")
        except Exception:
            continue
        break
    try:
        words = list(raw) if isinstance(raw, list) else shlex.split(str(raw), comments=True)
    except ValueError:
        return []
    out, i = [], 0
    while i < len(words):
        word = words[i]
        i += 1
        if word in DROP_WITH_VALUE:
            i += 1
        elif word in KEEP_WITH_VALUE and i < len(words):
            value = words[i]
            i += 1
            if word != "-p" or not value.startswith(("no:", "xdist", "pytest_cov")):
                out += [word, value]
        elif word.startswith("-") and not DROP.match(word):
            out.append(word)
        # Anything else is a path: it would widen the run again.
    return out


def test_files(tree: Path, ordinary: Iterable[str] = ()) -> List[str]:
    out = []
    for folder, dirs, names in os.walk(tree):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "build", "dist", "venv")]
        for name in names:
            if re.match(r"^(test_.*|.*_tests?|tests?)\.py$", name):
                rel = os.path.relpath(os.path.join(folder, name), tree)
                if not re.match(r"^(docs?|examples?|benchmarks?)/", rel) and rel not in ordinary:
                    out.append(rel)
    return sorted(out)


def related_tests(change: Change, tree: Path, limit: int = 30) -> List[str]:
    """Test files that name a changed module or function, best match first."""
    modules, names = set(), set()
    for path in change.source:
        parts = Path(path).with_suffix("").parts
        modules.add(parts[-1] if parts[-1] != "__init__" else parts[-2] if len(parts) > 1 else parts[-1])
    for fid in change.changed + change.added + change.removed + change.nearby:
        for part in fid.split("::")[1].split("."):
            if not part.startswith("__") and part != "<locals>" and len(part) > 3:
                names.add(part)
    scored = []
    for rel in test_files(tree, change.source):
        if rel in change.tests:
            continue
        try:
            words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", (tree / rel).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        bag = set(words)
        stem = re.sub(r"^test_|_test$", "", Path(rel).stem)
        score = 40 * bool({stem, stem.strip("_")} & {m.strip("_") for m in modules}) + 8 * len(names & bag) + 3 * len(modules & bag)
        if score:
            scored.append((-score, len(words), rel))
    return [rel for _, _, rel in sorted(scored)[:limit]]


class Bench:
    """One change, four trees, and a way to run tests in each."""

    def __init__(self, repo: Path, change: Change, python: str, work: Path, *, seconds: int = 300, isolated: Optional[bool] = None,
                 settings: Optional[dict] = None, pythonpath: Optional[List[str]] = None, extra_args: Optional[List[str]] = None,
                 jobs: int = 2):
        self.repo, self.change, self.work, self.seconds = repo, change, work, seconds
        self.python = sandbox.Python.look(python)
        self.isolated = sandbox.works() if isolated is None else isolated
        self.settings = settings or {}
        self.pythonpath = pythonpath
        self.extra_args = extra_args or []
        self.jobs = jobs if self.isolated else 1
        self.trees: Dict[str, Path] = {}
        self.runs = 0

    def build(self) -> None:
        c = self.change
        old, new = self.work / "old-old", self.work / "new-new"
        checkout(self.repo, c.base, old)
        checkout(self.repo, c.head, new)
        mixed_new, mixed_old = self.work / "new-old", self.work / "old-new"     # code - tests
        shutil.copytree(new, mixed_new, symlinks=True)
        shutil.copytree(old, mixed_old, symlinks=True)
        for path in c.tests:
            for tree, rev, gone in ((mixed_new, c.base, "A"), (mixed_old, c.head, "D")):
                (tree / path).unlink(missing_ok=True)
                if c.files[path] != gone:
                    checkout(self.repo, rev, tree, [path])
        self.trees = {"old-old": old, "new-old": mixed_new, "new-new": new, "old-new": mixed_old}
        for tree in self.trees.values():
            fill_generated(tree, import_roots(tree), self.python.site)

    def _targets(self, new_code: bool, missing: bool) -> dict:
        c = self.change
        functions = c.new_functions if new_code else c.old_functions
        lines = c.new_lines if new_code else c.old_lines
        wanted = list(c.changed) + self.callers() + c.nearby[:10] + (c.added if new_code else c.removed)[:20]
        out: Dict[str, dict] = {}
        for path in c.source:
            if c.files[path] == ("D" if new_code else "A"):
                continue
            out[path] = {"functions": [f.split("::")[1] for f in dict.fromkeys(wanted) if f.startswith(path + "::") and f in functions],
                         "lines": sorted(lines.get(path, ()))[:3000]}
            if missing and c.new_names.get(path):
                out[path]["missing"] = [n for n in c.new_names[path] if n.isidentifier() and not n.startswith("__")]
        for path in out if new_code else ():
            out[path].pop("missing", None)
        return out

    def callers(self) -> List[str]:
        """Unchanged functions in the same file that call a changed one: harm often shows one level up."""
        c, out = self.change, []
        short = {f.split("::")[1].split(".")[-1] for f in c.changed}
        short = {s for s in short if not s.startswith("__")}
        for fid, fn in c.new_functions.items():
            if fid in c.changed or fid in c.added or fid not in c.old_functions:
                continue
            for node in ast.walk(fn.node):
                if isinstance(node, ast.Call):
                    f = node.func
                    name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
                    if name in short:
                        out.append(fid)
                        break
        return out[:12]

    def run(self, mix: str, tests: List[str], *, light: bool = False, replays: bool = True, seconds: Optional[int] = None) -> Seen:
        tree = self.trees[mix]
        self.runs += 1
        out = self.work / f"out-{self.runs}-{mix}"
        out.mkdir()
        root = "/work/repo" if self.isolated else str(self.work / "repo")
        out_seen = "/work/out" if self.isolated else str(out)
        inside = "/work/inside" if self.isolated else str(sandbox.INSIDE)
        new_code = mix.startswith("new")
        config = {"root": root, "out": out_seen + "/seen.jsonl", "light": light,
                  "targets": {} if light else self._targets(new_code, missing=mix == "old-new"),
                  "changed": self.change.changed, "strings": self.change.strings, "ints": self.change.ints, **self.settings}
        if light and mix == "old-new":
            config["targets"] = {}
        if not replays:
            config["inputs_per_function"] = 0
        (out / "config.json").write_text(json.dumps(config))
        roots = self.pythonpath or import_roots(tree)
        env = {"PATH": f"{Path(self.python.exe).parent}:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
               "LC_ALL": "C.UTF-8", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "TZ": "UTC", "CI": "1",
               "PYTHONPATH": ":".join([inside] + [os.path.normpath(os.path.join(root, r)) for r in roots]),
               "MERGECHECK_CONFIG": out_seen + "/config.json", "NO_COLOR": "1", "COLUMNS": "200",
               "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
        args = ["-m", "pytest", "-p", "mergecheck_probe", "-p", "no:cacheprovider", "-p", "no:randomly", "-o",
                "addopts=" + shlex.join(project_addopts(tree)), "--tb=short", "-q", "--continue-on-collection-errors", *self.extra_args, *tests]
        tree_now = tree
        if not self.isolated:
            tree_now = self.work / "repo"
            tree.rename(tree_now)
        try:
            log = out / "log.txt"
            code = sandbox.run(self.python, tree_now, out, args, env, seconds or self.seconds, self.isolated, log)
        finally:
            if not self.isolated:
                tree_now.rename(tree)
        seen = read_seen(out / "seen.jsonl")
        seen.log = log.read_text(errors="replace")[-6000:]
        seen.finished = seen.finished and code is not None
        return seen

    def together(self, jobs: List[tuple]) -> List[Seen]:
        with ThreadPoolExecutor(self.jobs) as pool:
            return [f.result() for f in [pool.submit(self.run, *a, **k) for a, k in jobs]]


def read_seen(path: Path) -> Seen:
    seen = Seen()
    if not path.exists():
        return seen
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        kind = row.get("kind")
        if kind == "test":
            tid = clean_id(row["id"])
            # A test that passes and then fails while cleaning up has failed.
            if seen.outcome.get(tid) != "failed":
                seen.outcome[tid] = row["outcome"]
            if row["outcome"] == "failed":
                seen.message[tid], seen.where[tid] = row["message"], row["path"]
            seen.seconds += row.get("seconds", 0)
        elif kind == "collect":
            seen.broken_files[row["id"]] = row["text"]
        elif kind == "call":
            row["test"] = clean_id(row["test"])
            seen.calls.append(row)
        elif kind == "touched":
            seen.touched[clean_id(row["id"])] = row
        elif kind == "end":
            seen.finished = True
    return seen


def clean_id(test: str) -> str:
    return re.sub(r"0x[0-9a-fA-F]{6,}", "0x..", test)


def test_functions(source: str) -> Dict[str, str]:
    """Qualified test name -> its code, formatting left out."""
    out: Dict[str, str] = {}
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return out

    def walk(body: Iterable[ast.AST], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[prefix + node.name] = ast.dump(node)
            elif isinstance(node, ast.ClassDef):
                walk(node.body, prefix + node.name + "::")
            elif isinstance(node, (ast.If, ast.Try)):
                walk(node.body, prefix)

    walk(tree.body, "")
    return out


def source_files(tree: Path) -> List[Path]:
    out = []
    for folder, dirs, names in os.walk(tree):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for name in names:
            path = Path(folder, name)
            rel = str(path.relative_to(tree))
            if name.endswith(".py") and not NOT_SOURCE.search(rel) and not (
                    TEST_FILE.search(rel) and is_test(rel, path.read_text(encoding="utf-8", errors="replace"))):
                out.append(path)
    return out
