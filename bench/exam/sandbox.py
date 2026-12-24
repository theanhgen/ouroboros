"""Run other people's code with no network, no secrets and no view of this machine.

Linux uses bubblewrap: its own network, process and user namespaces, a cleared
environment, and only the paths named here mounted. macOS has no equivalent
without a container, so it falls back to sandbox-exec (network and writes
denied, home unreadable). There is no unsandboxed fallback: without either
tool, nothing runs.
"""

from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ETC = ("passwd", "group", "hosts", "nsswitch.conf", "ld.so.cache", "ld.so.conf", "ld.so.conf.d",
       "localtime", "mime.types", "alternatives", "python3", "python3.12", "python3.13", "fonts")
MAX_MEMORY = 8 * 1024 ** 3
MAX_FILE = 512 * 1024 ** 2

MAC_PROFILE = """(version 1)
(allow default)
(deny network*)
(allow network* (local ip "localhost:*") (remote ip "localhost:*") (remote unix-socket))
(deny file-write*)
(allow file-write* {writes} (subpath "/dev"))
(deny file-read* (subpath "{home}"))
(allow file-read* (subpath "{home}/.local/share/uv"))
"""


class SandboxMissing(RuntimeError):
    pass


def backend() -> str:
    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        return "bwrap"
    if sys.platform == "darwin" and shutil.which("sandbox-exec"):
        return "sandbox-exec"
    raise SandboxMissing("no sandbox: install bubblewrap (Linux) or run on macOS")


def command(argv: list[str], *, cwd: Path, rw: list[Path], ro: list[Path],
            env: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """The sandboxed argv and the environment to start it with."""
    # HOME is created by the caller inside a writable path, never the real one.
    if backend() == "sandbox-exec":
        writes = " ".join(f'(subpath "{Path(p).resolve()}")' for p in rw)
        profile = MAC_PROFILE.format(writes=writes, home=Path.home().resolve())
        return ["sandbox-exec", "-p", profile, *argv], {"PATH": "/usr/bin:/bin", **env}
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--uid", "1000", "--gid", "1000", "--hostname", "exam",
           "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
           "--tmpfs", "/var/tmp"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = Path("/") / name
        if path.is_symlink():
            cmd += ["--symlink", os.readlink(path), str(path)]
        elif path.exists():
            cmd += ["--ro-bind", str(path), str(path)]
    for name in ETC:
        if Path("/etc", name).exists():
            cmd += ["--ro-bind", f"/etc/{name}", f"/etc/{name}"]
    for p in ro:
        cmd += ["--ro-bind", str(p), str(p)]
    for p in rw:
        cmd += ["--bind", str(p), str(p)]
    for k, v in {"PATH": "/usr/bin:/bin", **env}.items():
        cmd += ["--setenv", k, v]
    return [*cmd, "--chdir", str(cwd), "--", *argv], {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}


def _limits() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY, MAX_MEMORY))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE, MAX_FILE))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(argv: list[str], *, cwd: Path, rw: list[Path], ro: list[Path], env: dict[str, str],
        timeout: float) -> dict:
    """Run argv in the sandbox: {returncode, stdout, seconds, timed_out}."""
    cmd, outer = command(argv, cwd=cwd, rw=rw, ro=ro, env=env)
    t0 = time.time()
    proc = subprocess.Popen(cmd, env=outer, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True,
                            preexec_fn=_limits if sys.platform.startswith("linux") else None)
    try:
        out, _ = proc.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        timed_out = True
    return {"returncode": proc.returncode, "stdout": out.decode("utf-8", "replace"),
            "seconds": time.time() - t0, "timed_out": timed_out}
