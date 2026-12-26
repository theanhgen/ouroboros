"""Run the project's tests where they cannot reach the network, the user's files or any secret."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

INSIDE = Path(__file__).with_name("inside")
SYSTEM = ("/usr", "/lib", "/lib64", "/lib32", "/bin", "/sbin", "/opt/hostedtoolcache")
ETC = ("passwd", "group", "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "alternatives", "localtime", "mime.types",
       "nsswitch.conf", "ssl", "ca-certificates", "fonts", "services", "protocols", "python3", "python3.11", "python3.12",
       "python3.13")


@dataclass
class Python:
    exe: str
    prefixes: List[str]
    site: List[str]

    @classmethod
    def look(cls, exe: str) -> "Python":
        code = ("import json,sys,site,sysconfig;print(json.dumps([sorted({sys.prefix,sys.base_prefix,sys.exec_prefix}),"
                "sorted({sysconfig.get_path('purelib'),sysconfig.get_path('platlib')}),sys.version_info[:2]]))")
        done = subprocess.run([exe, "-I", "-c", code], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"cannot run {exe}: {done.stderr.strip()[-300:]}")
        prefixes, site, version = json.loads(done.stdout.strip().splitlines()[-1])
        if tuple(version) < (3, 8):
            raise RuntimeError("the project's Python must be 3.8 or newer")
        # Links inside a virtual environment point at the interpreter they were made from.
        real = Path(exe).resolve().parents[1]
        return cls(exe, sorted({*prefixes, str(real)}), site)


def works() -> bool:
    if not shutil.which("bwrap"):
        return False
    probe = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--unshare-all", "--proc", "/proc", "true"], capture_output=True)
    return probe.returncode == 0


def command(python: Python, tree: Path, out: Path, env: Dict[str, str]) -> List[str]:
    """The bubblewrap prefix: tree at /work/repo, results in /work/out, everything else read-only or absent."""
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home", "--tmpfs", "/root", "--tmpfs", "/var/tmp"]
    for path in SYSTEM:
        if os.path.islink(path):
            cmd += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            cmd += ["--ro-bind", path, path]
    for name in ETC:
        if os.path.exists("/etc/" + name):
            cmd += ["--ro-bind", "/etc/" + name, "/etc/" + name]
    for path in python.prefixes:
        if not path.startswith("/usr") and os.path.isdir(path):
            cmd += ["--ro-bind", path, path]
    cmd += ["--bind", str(tree), "/work/repo", "--bind", str(out), "/work/out", "--ro-bind", str(INSIDE), "/work/inside",
            "--chdir", "/work/repo"]
    for key, value in env.items():
        cmd += ["--setenv", key, value]
    return cmd


def run(python: Python, tree: Path, out: Path, args: List[str], env: Dict[str, str], seconds: int,
        isolated: bool, log: Path) -> Optional[int]:
    """Exit code, or None when stopped at the time limit."""
    if isolated:
        full = command(python, tree, out, env) + [python.exe, *args]
        kwargs = {}
    else:
        full = [python.exe, *args]
        kwargs = {"env": env, "cwd": tree}
    with open(log, "wb") as fh:
        proc = subprocess.Popen(full, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True, **kwargs)
        try:
            return proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            for sig in (signal.SIGKILL,):
                try:
                    os.killpg(proc.pid, sig)
                except OSError:
                    pass
            proc.wait()
            return None
