"""Run a command in a bubblewrap jail on Linux.

An allowlist: the command sees the system's libraries, the Python it runs on
and the paths the caller names. Everything else -- $HOME, credentials, other
checkouts -- is not "denied", it is not there. No network unless asked for.

Used by the solver loop, which runs tests a model wrote before any reviewer has
read them, and by bench/run.py. Imports nothing from the package, so the bench
can load this file while scoring some other version of the agent.
"""

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List

# Set by whoever already put this process in a jail (the bench does), so the
# loop knows it is contained even where no second jail can be built (macOS).
IN_JAIL_ENV = "OUROBOROS_IN_JAIL"

_SYSTEM_DIRS = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64")
# From /etc only what a program needs to start: no shadow, no service configs.
_ETC = ("passwd", "group", "nsswitch.conf", "hosts", "host.conf", "ld.so.cache", "ld.so.conf",
        "ld.so.conf.d", "alternatives", "localtime", "timezone", "os-release", "mime.types",
        "magic", "ssl/certs", "ssl/openssl.cnf", "ca-certificates", "protocols", "services")


def inside() -> bool:
    """Whether this process was started in a jail (the caller's word for it)."""
    return os.environ.get(IN_JAIL_ENV) == "1"


def _python_dirs() -> List[str]:
    dirs = {str(Path(p).resolve()) for p in (sys.prefix, sys.base_prefix)}
    # A venv's python is a link; what it points at has to exist inside too.
    dirs.add(str(Path(sys.executable).resolve().parents[1]))
    return sorted(d for d in dirs if d not in ("/", "/usr") and not d.startswith("/usr/"))


def command(cmd: List[str], *, cwd: Path, writable: Iterable[Path] = (),
            readable: Iterable[Path] = (), network: bool = False) -> List[str]:
    """`cmd` wrapped so that it can write only under `writable`."""
    args = ["bwrap", "--die-with-parent", "--new-session", "--unshare-user", "--unshare-pid",
            "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try", "--cap-drop", "ALL"]
    if os.geteuid() == 0:
        # Not root inside either: tests that expect "permission denied" behave
        # as on a normal account, and a jail can be nested in this one.
        args += ["--uid", "1000", "--gid", "1000"]
    if not network:
        args.append("--unshare-net")
    for d in _SYSTEM_DIRS:
        if os.path.islink(d):
            args += ["--symlink", os.readlink(d), d]
        elif os.path.isdir(d):
            args += ["--ro-bind", d, d]
    for name in _ETC:
        args += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    if network:
        args += ["--ro-bind-try", "/etc/resolv.conf", "/etc/resolv.conf"]
    # The kernel refuses a fresh /proc inside a jail that has one, and the outer
    # one would show the outer jail's files through /proc/<pid>/root. So none.
    args += [] if inside() else ["--proc", "/proc"]
    args += ["--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/var/tmp"]
    # Shorter paths first, so a bind never hides one nested inside it.
    ro = {str(Path(p).resolve()) for p in readable} | set(_python_dirs())
    rw = {str(Path(p).resolve()) for p in writable}
    for path in sorted(ro - rw, key=len):
        args += ["--ro-bind", path, path]
    for path in sorted(rw, key=len):
        args += ["--bind", path, path]
    # What bwrap built the root out of is a scratch filesystem; make it say no.
    args += ["--remount-ro", "/"]
    # As invoked, not resolved: a venv is found from the path of its link.
    return [*args, "--chdir", str(Path(cwd).resolve()), "--", *cmd]


@functools.lru_cache(maxsize=1)
def available() -> bool:
    """Whether a jail can really be built here, not just whether bwrap exists.

    Containers and hardened kernels often forbid user namespaces.
    """
    if not shutil.which("bwrap"):
        return False
    try:
        return subprocess.run(command([sys.executable, "-c", "pass"], cwd=Path("/")),
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
