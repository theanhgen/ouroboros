"""Run a target's own code where it can do no harm.

A repository's tests are somebody else's program. They run with no network, no
secrets in the environment, no home directory, and a copy of the tree: a test
that plants a git hook or edits a source file changes a throwaway directory.

Linux only, through bubblewrap. Without it nothing runs: there is no
unsandboxed fallback, on purpose.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .target import Target, git

# The tree is mounted here whatever its real path, so tracebacks and node ids
# do not depend on the machine.
REPO = "/work/repo"
_PLUGIN = "nightcrew_report"
_OUT = "/work/out"

# Only for the step that downloads wheels, where a proxy may be the only way out.
_PROXY_ENV = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
              "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "PIP_INDEX_URL", "UV_INDEX_URL",
              "NODE_EXTRA_CA_CERTS", "CARGO_HTTP_CAINFO")

# Reports every test by its full node id. The "-rA" text cuts ids at a space,
# and parametrized ids have them.
_PLUGIN_SOURCE = '''
import json, os
import pytest
_out = {}
_path = os.environ.get("NIGHTCREW_DESELECT")
skip = set(json.load(open(_path))) if _path else set()

if skip and int(pytest.__version__.split(".")[0]) >= 7:
    # A file that cannot even be imported here is listed by its path.
    def pytest_ignore_collect(collection_path, config):
        try:
            rel = collection_path.relative_to(config.rootpath).as_posix()
        except ValueError:
            return None
        return True if rel in skip else None

def pytest_collection_modifyitems(config, items):
    if skip:
        gone = [i for i in items if i.nodeid in skip]
        items[:] = [i for i in items if i.nodeid not in skip]
        config.hook.pytest_deselected(items=gone)

def pytest_runtest_logreport(report):
    if report.failed:
        _out[report.nodeid] = "failed" if report.when == "call" else "error"
    elif report.when == "call" and report.passed:
        _out.setdefault(report.nodeid, "passed")
    elif report.skipped:
        _out.setdefault(report.nodeid, "skipped")

def pytest_collectreport(report):
    if report.failed:
        _out[report.nodeid] = "error"

def pytest_sessionfinish(session):
    with open(os.environ["NIGHTCREW_OUT"], "w") as f:
        json.dump(_out, f)
'''


class SandboxError(RuntimeError):
    pass


@dataclass
class TestRun:
    __test__ = False
    outcomes: Dict[str, str] = field(default_factory=dict)
    seconds: float = 0.0
    timed_out: bool = False
    returncode: int = 0
    output: str = ""

    @property
    def ran(self) -> bool:
        return bool(self.outcomes) and not self.timed_out

    def ids(self, *states: str) -> set:
        return {t for t, o in self.outcomes.items() if o in states}

    def counts(self) -> Dict[str, int]:
        return {s: len(self.ids(s)) for s in ("passed", "failed", "error", "skipped")}


def available() -> Optional[str]:
    """Why the sandbox cannot be used here, or None if it works."""
    if not sys.platform.startswith("linux"):
        return "needs Linux (bubblewrap); this machine is " + sys.platform
    if not shutil.which("bwrap"):
        return "bubblewrap is not installed (Debian/Ubuntu: apt install bubblewrap)"
    try:
        proc = run(["true"], timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"bubblewrap does not start: {exc}"
    return None if proc.returncode == 0 else f"bubblewrap does not start: {proc.stderr.strip()[:200]}"


def tool_dir(name: str) -> Optional[Path]:
    """The installation prefix of a tool on this machine's PATH, or None."""
    found = shutil.which(name)
    return Path(os.path.realpath(found)).parent.parent if found else None


def rust_toolchain() -> Optional[Path]:
    """The Rust toolchain itself: `cargo` on the PATH is usually rustup's proxy."""
    if not shutil.which("rustc"):
        return None
    proc = subprocess.run(["rustc", "--print", "sysroot"], capture_output=True, text=True, cwd="/")
    path = Path(proc.stdout.strip())
    return path if proc.returncode == 0 and (path / "bin" / "cargo").exists() else None


def _base_python() -> Path:
    return Path(os.path.realpath(sys.executable))


def run(
    cmd: Sequence[str],
    *,
    write: Iterable[Tuple[Path, str]] = (),
    read: Iterable[Tuple[Path, str]] = (),
    scratch: Iterable[str] = (),
    cwd: str = "/",
    env: Optional[Dict[str, str]] = None,
    network: bool = False,
    timeout: int = 300,
) -> subprocess.CompletedProcess:
    """Run cmd seeing the system's programs, the given mounts and nothing else.

    The mounts are a list of what may be seen, not of what is hidden: the home
    directory, other checkouts and the owner's settings are simply not there.
    """
    args = ["bwrap", "--unshare-all", "--unshare-user", "--uid", "1000", "--gid", "1000",
            "--die-with-parent", "--new-session", "--clearenv", "--hostname", "sandbox",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home",
            "--dir", "/home/crew", "--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = Path("/") / name
        if path.is_symlink():
            args += ["--symlink", os.readlink(path), str(path)]
        elif path.exists():
            args += ["--ro-bind", str(path), str(path)]
    for path in ("/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/alternatives",
                 "/etc/passwd", "/etc/group", "/etc/nsswitch.conf", "/etc/localtime", "/etc/mime.types",
                 "/etc/hosts", "/etc/ssl"):
        args += ["--ro-bind-try", path, path]
    base = _base_python().parent.parent
    if not base.is_relative_to("/usr"):
        args += ["--ro-bind", str(base), str(base)]
    child_env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/home/crew", "LANG": "C.UTF-8",
                 "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
    if network:
        args += ["--share-net", "--ro-bind-try", "/etc/resolv.conf", "/etc/resolv.conf"]
        for key in _PROXY_ENV:
            value = os.environ.get(key)
            if value:
                child_env[key] = value
                if value.startswith("/"):
                    args += ["--ro-bind-try", value, value]
    for src, dest in write:
        args += ["--bind", str(src), dest]
    # After the writable ones: installed packages are mounted inside the tree.
    for src, dest in read:
        args += ["--ro-bind", str(src), dest]
    for dest in scratch:
        args += ["--tmpfs", dest]
    child_env.update(env or {})
    for key, value in child_env.items():
        args += ["--setenv", key, value]
    args += ["--chdir", cwd, "--", *cmd]
    return subprocess.run(args, capture_output=True, text=True, errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL)


def python_in(env_dir: Path) -> str:
    return str(env_dir / "bin" / "python")


def run_pytest(
    tree: Path,
    env_dir: Path,
    paths: Sequence[str] = (),
    *,
    timeout: int = 300,
    deselect: Iterable[str] = (),
    extra: Sequence[str] = (),
) -> TestRun:
    """Run pytest on a throwaway tree. Outcomes are keyed by full node id."""
    with tempfile.TemporaryDirectory(prefix="nightcrew-out-") as tmp:
        out = Path(tmp)
        (out / f"{_PLUGIN}.py").write_text(_PLUGIN_SOURCE)
        env = {"PATH": f"{env_dir}/bin:/usr/local/bin:/usr/bin:/bin",
               # The snapshot before the installed copy, or the tests would
               # test whatever version was installed.
               "PYTHONPATH": f"{REPO}/src:{REPO}:{_OUT}",
               "NIGHTCREW_OUT": f"{_OUT}/outcomes.json"}
        skip = sorted(deselect)
        if skip:
            (out / "deselect.json").write_text(json.dumps(skip))
            env["NIGHTCREW_DESELECT"] = f"{_OUT}/deselect.json"
        cmd = [python_in(env_dir), "-m", "pytest", "-q", "--tb=short", "-rfE", "-o", "addopts=",
               "--continue-on-collection-errors", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", _PLUGIN, *extra, *paths]
        t0 = time.time()
        try:
            proc = run(cmd, write=[(tree, REPO), (out, _OUT)], read=[(env_dir, str(env_dir))],
                       cwd=REPO, env=env, timeout=timeout)
        except subprocess.TimeoutExpired:
            return TestRun(seconds=time.time() - t0, timed_out=True, returncode=-1, output="Tests timed out")
        try:
            outcomes = json.loads((out / "outcomes.json").read_text())
        except (OSError, ValueError):
            outcomes = {}
        return TestRun(outcomes=outcomes, seconds=time.time() - t0, returncode=proc.returncode,
                       output=proc.stdout + "\n" + proc.stderr)


# --------------------------------------------------------------------- trees

def copy_worktree(root: Path, dest: Path) -> None:
    """The files of a checkout as they are now, without .git or ignored files."""
    listing = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for rel in sorted(set(filter(None, listing.split("\0")))):
        src = root / rel
        if not (src.is_symlink() or src.is_file()):
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target, follow_symlinks=False)


def add_generated(state_dir: Path, generated: Iterable[str], dest: Path) -> None:
    """Put the build's generated files into a tree that lacks them."""
    for rel in generated:
        src, target = state_dir / "generated" / rel, dest / rel
        # Only where the package is already there: an old snapshot may
        # predate it, and a stray directory would shadow the real one.
        if src.is_file() and not target.exists() and target.parent.is_dir():
            shutil.copy2(src, target)


def run_target_tests(target: Target, paths: Sequence[str] = (), timeout: int = 300) -> TestRun:
    """The target's tests on a copy of its working tree as it stands."""
    from .runners import Runner

    problem = available()
    if problem:
        raise SandboxError(problem)
    with tempfile.TemporaryDirectory(prefix="nightcrew-tree-") as tmp:
        tree = Path(tmp) / "repo"
        tree.mkdir()
        copy_worktree(target.root_path, tree)
        add_generated(target.state_path, target.generated, tree)
        return Runner(target, trusted=False).run(tree, paths, timeout=timeout)[0]
