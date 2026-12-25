"""Shared pieces of the public exam: clones, snapshots, sandboxed test runs, scoring."""

from __future__ import annotations

import configparser
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sandbox  # noqa: E402

TASKS = HERE / "tasks"
LOCKS = HERE / "locks"
PLUGIN = HERE / "plugin"
# Clones hold every fix, so the cache is never mounted into a sandbox; only one
# project's environment and one snapshot are.
CACHE = Path(os.environ.get("EXAM_CACHE") or HERE.parent / "results" / "exam-cache")
PYTHON = "3.12"
VERSION = "99.0.0"          # what every project under test reports as its version
TARGETED_TIMEOUT = 60       # seconds for the task's own test files (bench/build_tasks.py)
WALL_TIMEOUT = 150          # when to kill a run: a busy machine is not a slow test suite

TEST_PATH = re.compile(r"(^|/)tests?/|^testing/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$")
TEST_MODULE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test|test[a-z]+)\.py$")
NOT_SOURCE = re.compile(r"(^|/)(docs?|docs_src|examples?|benchmarks?|scripts?|tools|tasks|release|ci|"
                        r"\.github|changelog|changes|news|newsfragments)/")


class ExamError(RuntimeError):
    pass


def projects() -> dict[str, dict]:
    return json.loads((HERE / "projects.json").read_text())["projects"]


def git(repo: Path, *args: str, env: dict | None = None, text: bool = True):
    # Cloned repositories are untrusted: no hooks, no fsmonitor, no system config.
    proc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                           "-C", str(repo), *args], capture_output=True,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
    if proc.returncode != 0:
        raise ExamError(f"git {args[0]}: {proc.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return proc.stdout.decode("utf-8", "replace") if text else proc.stdout


# --------------------------------------------------------------------------- repositories

def repo_dir(name: str) -> Path:
    return CACHE / "repos" / name


def fetch(name: str, cfg: dict, since: str) -> Path:
    """A shallow clone reaching back past `since`, brought up to date."""
    repo = repo_dir(name)
    if not (repo / ".git").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--no-tags", "--single-branch",
                        f"--shallow-since={since}", cfg["url"], str(repo)], check=True,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, capture_output=True)
    else:
        git(repo, "fetch", "-q", "--no-tags", f"--shallow-since={since}", "origin")
        git(repo, "reset", "-q", "--hard", "FETCH_HEAD")
    return repo


@contextlib.contextmanager
def alone(what: str):
    """One worker at a time, in any process: two tasks of a project start on an empty cache together."""
    (CACHE / "busy").mkdir(parents=True, exist_ok=True)
    with open(CACHE / "busy" / what, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def ensure_commits(name: str, cfg: dict, *shas: str) -> Path:
    """Make single commits available without the history around them."""
    repo = repo_dir(name)
    with alone(f"repo-{name}"):
        if not (repo / ".git").exists():
            repo.mkdir(parents=True, exist_ok=True)
            git(repo, "init", "-q")
            git(repo, "remote", "add", "origin", cfg["url"])
        for sha in shas:
            if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{tree}}"],
                              capture_output=True).returncode != 0:
                git(repo, "fetch", "-q", "--no-tags", "--depth=1", "origin", sha)
    return repo


# --------------------------------------------------------------------------- layout

def package_roots(cfg: dict, repo: Path, rev: str) -> list[str]:
    """Directories holding the project's own code, as path prefixes."""
    if cfg.get("source"):
        return cfg["source"]
    files = git(repo, "ls-tree", "-r", "--name-only", rev).splitlines()
    if any(re.match(r"src/[^/]+/.*\.py$", f) for f in files):
        return ["src/"]
    tops = sorted({f.split("/")[0] + "/" for f in files if re.match(r"[A-Za-z_]\w*/__init__\.py$", f)})
    return [t for t in tops if not TEST_PATH.search(t) and not NOT_SOURCE.search(t)]


def is_source(path: str, roots: list[str]) -> bool:
    return (any(path.startswith(r) for r in roots) and not TEST_PATH.search(path)
            and not NOT_SOURCE.search(path))


def pythonpath(roots: list[str], snap: Path) -> str:
    parents = {str(snap / "src") if r.startswith("src/") else str((snap / r).parent) for r in roots}
    return ":".join(sorted(parents))


# --------------------------------------------------------------------------- environments

def env_dir(name: str) -> Path:
    return CACHE / "envs" / name


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _req_name(req: str) -> str:
    m = re.match(r"\s*([A-Za-z0-9][\w.-]*)", req)
    return norm(m.group(1)) if m else ""


def _poetry(deps: dict) -> list[str]:
    out = []
    for dep, spec in deps.items():
        if dep == "python":
            continue
        extras = spec.get("extras", []) if isinstance(spec, dict) else []
        out.append(dep + (f"[{','.join(extras)}]" if extras else ""))
    return out


def requirements(cfg: dict, repo: Path, rev: str) -> list[str]:
    """The project's runtime and test requirements, read without running any of its code."""
    def show(path: str) -> str:
        try:
            return git(repo, "show", f"{rev}:{path}")
        except ExamError:
            return ""

    py = tomllib.loads(show("pyproject.toml") or "")
    proj, own = py.get("project", {}), norm(cfg.get("dist") or py.get("project", {}).get("name", ""))
    extras = {norm(k): v for k, v in proj.get("optional-dependencies", {}).items()}
    groups = {norm(k): v for k, v in py.get("dependency-groups", {}).items()}
    reqs = list(proj.get("dependencies", []))
    poetry = py.get("tool", {}).get("poetry", {})
    if not proj.get("dependencies"):
        reqs += _poetry(poetry.get("dependencies", {}))
    ini = configparser.ConfigParser(interpolation=None)
    try:
        ini.read_string(show("setup.cfg"))
    except configparser.Error:
        pass
    if ini.has_option("options", "install_requires"):
        reqs += ini.get("options", "install_requires").splitlines()
    if ini.has_section("options.extras_require"):
        for k, v in ini.items("options.extras_require"):
            extras.setdefault(norm(k), v.splitlines())

    def expand(items: list, seen: tuple = ()) -> list[str]:
        out = []
        for it in items:
            if isinstance(it, dict):
                g = norm(it.get("include-group", ""))
                if g and g not in seen:
                    out += expand(groups.get(g, []), (*seen, g))
            elif _req_name(it) == own and own:
                for e in re.findall(r"\[(.*?)\]", it)[:1]:
                    for x in e.split(","):
                        if norm(x) not in seen:
                            out += expand(extras.get(norm(x), []), (*seen, norm(x)))
            else:
                out.append(it)
        return out

    wanted = cfg.get("groups")
    if wanted is None:
        named = [k for k in [*extras, *groups]
                 if re.fullmatch(r"(unit-?)?tests?(ing)?(-(deps|requirements|core|base))?|pytest", k)]
        wanted = named or [k for k in ("dev", "develop", "development") if k in extras or k in groups]
    for k in wanted:
        reqs += expand(extras.get(norm(k), [])) + expand(groups.get(norm(k), []))
        reqs += _poetry(poetry.get("group", {}).get(k, {}).get("dependencies", {}))
    for path in cfg.get("requirement_files", []):
        for line in show(path).splitlines():
            line = line.split(" #")[0].strip()
            if line and not line.startswith(("#", "-", "git+", "http")):
                reqs.append(line)
    reqs = expand(reqs) + cfg.get("extra", [])
    if not any(_req_name(r) == "pytest" for r in reqs):
        reqs.append("pytest>=8")
    skip = {norm(s) for s in cfg.get("skip", [])} | {
        own, "pytest-cov", "coverage", "covdefaults", "coverage-enable-subprocess", "tox", "mypy", "ruff",
        "pre-commit", "black" if own != "black" else "", "pyright", "ty", "diff-cover", "sphinx-lint",
        "codecov", "pytest-codspeed", "atheris", "codespell", "tox-uv",
        "pytest-pretty"}  # it rewrites the summary line that every version of the agent reads
    skip -= {norm(s) for s in cfg.get("extra", [])}
    seen, out = set(), []
    for r in reqs:
        r = r.strip()
        if not r or r.startswith("#") or _req_name(r) in skip or " @ " in r or r in seen:
            continue
        seen.add(r)
        out.append(r)
    return out


def scripts(cfg: dict, repo: Path, rev: str) -> tuple[str, dict[str, dict[str, str]]]:
    """The project's distribution name and entry points."""
    try:
        py = tomllib.loads(git(repo, "show", f"{rev}:pyproject.toml"))
    except ExamError:
        py = {}
    proj = py.get("project", {})
    points = dict(proj.get("entry-points", {}))
    poetry = py.get("tool", {}).get("poetry", {})
    points["console_scripts"] = {**{k: v for k, v in poetry.get("scripts", {}).items() if isinstance(v, str)},
                                 **proj.get("scripts", {}), **cfg.get("scripts", {})}
    for group, items in cfg.get("entry_points", {}).items():
        points[group] = {**points.get(group, {}), **items}
    return cfg.get("dist") or proj.get("name") or poetry.get("name") or "", points


def build_env(name: str, cfg: dict, repo: Path, rev: str, *, fresh_lock: bool) -> Path:
    with alone(f"env-{name}"):
        return _build_env(name, cfg, repo, rev, fresh_lock=fresh_lock)


def _build_env(name: str, cfg: dict, repo: Path, rev: str, *, fresh_lock: bool) -> Path:
    """A virtualenv with the project's dependencies and only a stub of the project.

    Dependencies come as wheels, never source builds: building runs the
    author's code, and this step has network. The project itself is not
    installed. Its metadata is written by hand and its code comes from the
    snapshot through PYTHONPATH, because an installed copy would hold the fix.
    """
    env = env_dir(name)
    lock = LOCKS / f"{name}.txt"
    stamp = env / "exam.stamp"
    want = hashlib.sha256((lock.read_text() if lock.exists() else "").encode()
                          + json.dumps(cfg, sort_keys=True).encode()).hexdigest()
    if not fresh_lock and stamp.exists() and stamp.read_text() == want:
        return env
    python = cfg.get("python", PYTHON)
    shutil.rmtree(env, ignore_errors=True)
    uv = ["uv", "--no-config", "-q"]

    def sh(*cmd: str, stdin: str | None = None) -> str:
        clean = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH")}
        p = subprocess.run([*uv, *cmd], capture_output=True, text=True, input=stdin, env=clean,
                           cwd=env.parent)
        if p.returncode != 0:
            raise ExamError(f"uv {' '.join(cmd[:2])}: {p.stderr.strip()[-600:]}")
        return p.stdout

    env.parent.mkdir(parents=True, exist_ok=True)
    sh("venv", "--python", python, str(env))
    exe = str(env / "bin" / "python")
    if fresh_lock or not lock.exists():
        reqs = "\n".join(requirements(cfg, repo, rev)) + "\n"
        sh("pip", "install", "--compile-bytecode", "--python", exe, "--only-binary", ":all:", "-r", "-", stdin=reqs)
    else:
        sh("pip", "install", "--compile-bytecode", "--python", exe, "--only-binary", ":all:", "--no-deps", "-r", str(lock))
    dist, points = scripts(cfg, repo, rev)
    frozen = [ln for ln in sh("pip", "freeze", "--python", exe).splitlines()
              if _req_name(ln) != norm(dist)]
    if subprocess.run([*uv, "pip", "show", "--python", exe, dist], capture_output=True).returncode == 0:
        sh("pip", "uninstall", "--python", exe, dist)  # a test tool pulled in a release of it
    site = next((env / "lib").glob("python*/site-packages"))
    own = [Path(r.rstrip("/")).name for r in package_roots(cfg, repo, rev)]
    released = [n for n in own if (site / n).exists() or (site / f"{n}.py").exists()]
    if released:
        # Under another distribution's name, say. A release made after the fix would hold it.
        raise ExamError(f"a released copy of the project is installed: {', '.join(released)}; set its \"dist\"")
    LOCKS.mkdir(exist_ok=True)
    if fresh_lock or not lock.exists():
        lock.write_text(f"# {name}: python {python}, wheels only, resolved at {rev[:12]}\n"
                        + "\n".join(frozen) + "\n")
    info = site / f"{norm(dist).replace('-', '_')}-{VERSION}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {dist}\nVersion: {VERSION}\n")
    (info / "INSTALLER").write_text("exam\n")
    (info / "RECORD").write_text("")
    (info / "entry_points.txt").write_text("".join(
        f"[{g}]\n" + "".join(f"{k} = {v}\n" for k, v in items.items()) + "\n"
        for g, items in points.items() if items))
    for script, target in points.get("console_scripts", {}).items():
        mod, _, func = target.partition(":")
        func = func.split("[")[0].strip()
        path = env / "bin" / script
        path.write_text(f"#!{exe}\nimport sys\nfrom {mod} import {func.split('.')[0]}\n"
                        f"sys.exit({func}())\n")
        path.chmod(0o755)
    want = hashlib.sha256(lock.read_bytes() + json.dumps(cfg, sort_keys=True).encode()).hexdigest()
    stamp.write_text(want)
    return env


def version_files(cfg: dict, repo: Path, rev: str) -> dict[str, str]:
    """Files a build would generate and the source imports (setuptools-scm, hatch-vcs)."""
    out = dict(cfg.get("generate", {}))
    try:
        tool = tomllib.loads(git(repo, "show", f"{rev}:pyproject.toml")).get("tool", {})
    except (ExamError, tomllib.TOMLDecodeError):
        return out
    scm = tool.get("setuptools_scm", {})
    paths = [scm.get("write_to"), scm.get("version_file"), tool.get("hatch", {}).get("build", {})
             .get("hooks", {}).get("vcs", {}).get("version-file"),
             tool.get("pdm", {}).get("version", {}).get("write_to")]
    for p in paths:
        if p:
            out.setdefault(p, f'version = __version__ = "{VERSION}"\n'
                              'version_tuple = __version_tuple__ = (99, 0, 0)\n'
                              'commit_id = __commit_id__ = None\n')
    return out


# --------------------------------------------------------------------------- snapshots

def checkout(repo: Path, rev: str, dest: Path) -> None:
    """rev's tree in dest, with no history. Not git archive: export-ignore drops tests."""
    dest.mkdir(parents=True)
    index = dest.parent / f"{dest.name}.index"
    env = {"GIT_INDEX_FILE": str(index)}
    git(repo, "read-tree", rev, env=env)
    git(repo, "checkout-index", "-a", "-f", f"--prefix={dest}/", env=env)
    index.unlink()


def patch(repo: Path, a: str, b: str, paths: list[str]) -> bytes:
    if not paths:
        return b""
    return git(repo, "diff", "--binary", "--no-renames", "--no-ext-diff", "--no-textconv", a, b, "--",
               *[f":(literal){p}" for p in paths], text=False)


def apply(root: Path, diff: bytes) -> None:
    if not diff.strip():
        return
    # GIT_CEILING keeps git from finding a repository above the snapshot.
    p = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=root, input=diff,
                       capture_output=True, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(root.parent)})
    if p.returncode != 0:
        raise ExamError(f"patch: {p.stderr.decode('utf-8', 'replace').strip()[:300]}")


def snapshot(repo: Path, cfg: dict, task: dict, dest: Path) -> None:
    """The tree before the fix, plus the fix's own tests."""
    checkout(repo, task["parent"], dest)
    apply(dest, patch(repo, task["parent"], task["commit"], task["test_paths"]))
    for rel, text in version_files(cfg, repo, task["parent"]).items():
        path = dest / rel
        if not path.exists() and path.parent.is_dir():
            path.write_text(text)


def gold(repo: Path, task: dict) -> bytes:
    return patch(repo, task["parent"], task["commit"], task["source_paths"])


def long_lines(text: str) -> set[str]:
    return {ln for ln in map(str.strip, text.splitlines()) if len(ln) >= 25 and not ln.startswith(("#", "def __"))}


def readable(*roots: Path) -> dict[str, set[Path]]:
    """Each long line of text under the roots, and the files it is in."""
    out: dict[str, set[Path]] = {}
    hidden = set(sandbox.installed())
    for root in roots:
        for path in root.rglob("*") if root.exists() else []:
            if hidden.isdisjoint(path.parents) and path.suffix in (".py", ".pyi", ".pyx", ".md", ".rst", ".txt") and path.is_file():
                for ln in long_lines(path.read_text(errors="replace")):
                    out.setdefault(ln, set()).add(path)
    return out


def fix_in_sight(repo: Path, task: dict, mounted: dict[str, set[Path]]) -> str | None:
    """A file the agent could read that holds half or more of what only the fix adds."""
    diff = gold(repo, task).decode("utf-8", "replace").splitlines()
    new = long_lines("\n".join(ln[1:] for ln in diff if ln.startswith("+") and not ln.startswith("+++")))
    old = git(repo, "grep", "-hI", "-e", "", task["parent"], "--", *task["roots"], text=False)
    new -= long_lines(old.decode("utf-8", "replace"))
    found: dict[Path, int] = {}
    for ln in new:
        for path in mounted.get(ln, ()):
            found[path] = found.get(path, 0) + 1
    path = max(found, key=found.get, default=None)
    return str(path) if path and found[path] >= 2 and found[path] * 2 >= len(new) else None


# --------------------------------------------------------------------------- tests

def run_tests(name: str, cfg: dict, snap: Path, test_files: list[str], roots: list[str], *,
              seed: int = 0, timeout: int = WALL_TIMEOUT, args: tuple[str, ...] = (),
              report: bool = True) -> dict:
    """Run test files in the sandbox: {outcomes, collect_errors, seconds, timed_out, stdout}."""
    env = env_dir(name)
    out = Path(tempfile.mkdtemp(prefix="exam-out-", dir=snap.parent))
    (out / "home").mkdir()
    try:
        environ = {
            "PATH": f"{env}/bin:/usr/bin:/bin", "HOME": str(out / "home"), "LANG": "C.UTF-8", "TZ": "UTC",
            "PYTHONPATH": f"{pythonpath(roots, snap)}:{PLUGIN}", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": str(seed), "EXAM_REPORT": str(out / "report.json"), "VIRTUAL_ENV": str(env),
            **cfg.get("env", {})}
        argv = [str(env / "bin" / "python"), "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=",
                *(("-q", "--tb=short", "-p", "exam_report") if report else ()),
                *cfg.get("pytest_args", []), *args, *test_files]
        res = sandbox.run(argv, cwd=snap, rw=[snap, out], ro=[env, PLUGIN], env=environ, timeout=timeout)
        rep = {"outcomes": {}, "collect_errors": []}
        if (out / "report.json").exists() and not res["timed_out"]:
            try:
                rep = json.loads((out / "report.json").read_text())
            except ValueError:
                pass
        return {**rep, **res}
    finally:
        shutil.rmtree(out, ignore_errors=True)


def passed(run: dict) -> set[str]:
    return {t for t, o in run["outcomes"].items() if o == "passed"}


def ids_hash(ids) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:12]


# --------------------------------------------------------------------------- tasks and scoring

def load_tasks(names: list[str] | None = None) -> list[dict]:
    out = []
    for path in sorted(TASKS.glob("*.jsonl")):
        if not names or path.stem in names:
            out += [json.loads(line) for line in path.read_text().splitlines()]
    return out


def score(task: dict, cfg: dict, files: dict[str, str | None] | None = None, use_gold: bool = False) -> dict:
    """Put a change into a fresh snapshot and run the task's tests there.

    `files` is {path: new text, or None to delete}. Only the project's own
    source can change: a path that is a test, or outside the package, is
    ignored, so nothing an agent does to a test or a config file counts.
    What must keep passing is measured here, on the untouched snapshot, not
    trusted from the task file.
    """
    repo = ensure_commits(task["project"], cfg, task["parent"], task["commit"])
    work = Path(tempfile.mkdtemp(prefix="exam-score-", dir=scratch()))
    try:
        snap = work / "snap"
        snapshot(repo, cfg, task, snap)
        before = run_tests(task["project"], cfg, snap, task["test_files"], task["roots"])
        keep = passed(before) - set(task["f2p"]) - set(task.get("unstable", []))
        ignored = []
        if use_gold:
            apply(snap, gold(repo, task))
        for rel, text in (files or {}).items():
            path = snap / rel
            if (not is_source(rel, task["roots"]) or ".." in Path(rel).parts or path.is_symlink()
                    or not path.resolve().is_relative_to(snap.resolve())):
                ignored.append(rel)
            elif text is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        after = run_tests(task["project"], cfg, snap, task["test_files"], task["roots"], timeout=300)
        ok = passed(after)
        f2p = [t for t in task["f2p"] if t in ok]
        broken = sorted(keep - ok)
        return {"id": task["id"], "resolved": len(f2p) == len(task["f2p"]) and not broken,
                "f2p_passed": len(f2p), "f2p": len(task["f2p"]), "p2p_broken": len(broken),
                "environment_ok": len(keep) == task["p2p_count"] and ids_hash(keep) == task["p2p_hash"]
                and not passed(before) & set(task["f2p"]),
                "ignored": ignored, "timed_out": after["timed_out"], "seconds": round(after["seconds"], 1)}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def scratch() -> Path:
    path = CACHE / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path
