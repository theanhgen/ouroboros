"""Run one version of Ouroboros on one task, and score what it changed."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import examlib as lib  # noqa: E402
import focus as focus_mod  # noqa: E402
import paid_gateway as gateway  # noqa: E402
import sandbox  # noqa: E402

AGENT_REQS = ("openai", "pydantic", "numpy")
AGENT_LOCK = lib.LOCKS / "_agent.txt"
CYCLE_TIMEOUT = 45 * 60

PYTHON = """#!{python}
# `python -m pytest ...` as a version of Ouroboros writes it, run on the task's own tests.
import os, sys
args, exe = sys.argv[1:], {exe!r}
if args[:2] == ["-m", "pytest"]:
    keep, skip = [], False
    for a in args[2:]:
        if skip:
            skip = False
        elif a in ("-n", "--dist", "--maxprocesses", "--cov-config"):
            skip = True
        elif not a.startswith(("--cov", "-n", "--dist", "--no-cov", "--maxprocesses")):
            keep.append(a)
    if not any(os.path.exists(a.split("::")[0]) for a in keep if not a.startswith("-")):
        keep += {tests!r}
    args = ["-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", *{extra!r}, *keep]
env = dict(os.environ, PYTHONPATH={pythonpath!r}, **{env!r})
for k in ("OPENAI_API_KEY", "LLM_API_KEY", "OPENAI_BASE_URL"):
    env.pop(k, None)
os.execve(exe, [exe, *args], env)
"""
PYTEST = '#!/bin/sh\nexec "$(dirname "$0")/python" -m pytest "$@"\n'
GREP = """#!{python}
# The versions grep <repo>/src; point that at where this project keeps its source.
import os, sys
out = []
for a in sys.argv[1:]:
    out += {roots!r} if a == {src!r} and not os.path.isdir(a) else [a]
os.execv("/usr/bin/grep", ["grep", *out])
"""
REFUSE = "#!/bin/sh\necho \"$(basename \"$0\") is disabled in the exam\" >&2\nexit 1\n"


def agent_env() -> Path:
    with lib.alone("env-_agent"):
        return _agent_env()


def _agent_env() -> Path:
    """The interpreter the versions of Ouroboros themselves run in."""
    env = lib.env_dir("_agent")
    want = AGENT_LOCK.read_text() if AGENT_LOCK.exists() else None
    if want and (env / "exam.stamp").exists() and (env / "exam.stamp").read_text() == want:
        return env
    shutil.rmtree(env, ignore_errors=True)
    env.parent.mkdir(parents=True, exist_ok=True)
    uv = ["uv", "--no-config", "-q"]
    subprocess.run([*uv, "venv", "--python", "3.13", str(env)], check=True, cwd=env.parent)
    exe = str(env / "bin" / "python")
    base = [*uv, "pip", "install", "--python", exe, "--only-binary", ":all:"]
    if want:
        subprocess.run([*base, "--no-deps", "-r", str(AGENT_LOCK)], check=True, cwd=env.parent)
    else:
        subprocess.run([*base, *AGENT_REQS], check=True, cwd=env.parent)
        AGENT_LOCK.write_text(subprocess.run([*uv, "pip", "freeze", "--python", exe], check=True,
                                             capture_output=True, text=True, cwd=env.parent).stdout)
    (env / "exam.stamp").write_text(AGENT_LOCK.read_text())
    return env


def _script(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


def _source_state(snap: Path, roots: list[str]) -> dict[str, bytes]:
    out = {}
    for root in roots:
        for path in (snap / root).rglob("*"):
            rel = str(path.relative_to(snap))
            if path.is_file() and not path.is_symlink() and lib.is_source(rel, roots) \
                    and not rel.endswith(".pyc") and path.resolve().is_relative_to(snap.resolve()):
                out[rel] = path.read_bytes()
    return out


def agent_changes(before: dict[str, bytes], after: dict[str, bytes]) -> dict[str, str | None]:
    """The agent's change to the project's source. Compared by content, so nothing the
    agent left in .git (hooks, config) is ever read, let alone run."""
    out: dict[str, str | None] = {}
    for rel in sorted(before.keys() | after.keys()):
        if before.get(rel) != after.get(rel):
            out[rel] = after[rel].decode("utf-8", "replace") if rel in after else None
    return out


def run_arm(task: dict, cfg: dict, agent_src: Path, *, model: str, requests: int, key: str,
            price: gateway.Price, source: str, log_dir: Path | None = None, post=None,
            upstream: str = gateway.UPSTREAM, extra: dict | None = None) -> dict:
    """One version, one task: its score, what it cost and how its cycle ended."""
    name = task["project"]
    repo = lib.ensure_commits(name, cfg, task["parent"], task["commit"])
    env, agent = lib.build_env(name, cfg, repo, task["parent"], fresh_lock=False), agent_env()
    work = Path(tempfile.mkdtemp(prefix="exam-run-", dir=lib.scratch()))
    # A unix socket path must stay under 108 bytes, and the cache can be deep.
    sock_dir = Path(tempfile.mkdtemp(prefix="exam-"))
    meter = gateway.Meter(source, requests)
    try:
        snap, out, bins = work / "snap", work / "out", work / "bin"
        lib.snapshot(repo, cfg, task, snap)
        for d in (out, out / "home", bins):
            d.mkdir()
        before = _source_state(snap, task["roots"])
        # The versions find their repository with git; one commit, no history.
        quiet = {**os.environ, "GIT_AUTHOR_NAME": "exam", "GIT_AUTHOR_EMAIL": "exam@localhost",
                 "GIT_COMMITTER_NAME": "exam", "GIT_COMMITTER_EMAIL": "exam@localhost",
                 "GIT_CONFIG_GLOBAL": "/dev/null"}
        for args in (["init", "-q", "-b", "main"], ["add", "-A", "-f"], ["commit", "-q", "--no-verify", "-m", "snapshot"]):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=snap, check=True,
                           capture_output=True, env=quiet)

        exe, python = str(env / "bin" / "python"), str(agent / "bin" / "python")
        _script(bins / "python", PYTHON.format(
            python=python, exe=exe, tests=task["test_files"], extra=cfg.get("pytest_args", []),
            pythonpath=lib.pythonpath(task["roots"], snap), env=cfg.get("env", {})))
        _script(bins / "pytest", PYTEST)
        _script(bins / "grep", GREP.format(python=python, src=str(snap / "src"),
                                           roots=[str(snap / r) for r in task["roots"]]))
        for tool in ("gh", "pip", "docker", "ssh", "curl", "systemctl", "journalctl"):
            _script(bins / tool, REFUSE)
        spec = {"out": str(out), "socket": str(sock_dir / "g"), "agent_src": str(agent_src), "model": model,
                "bin": str(bins), "roots": task["roots"], "test_files": task["test_files"],
                "asked_model": "gpt-4o", "focus": focus_mod.focus(snap, task["roots"], task["test_files"])}
        (out / "spec.json").write_text(json.dumps(spec))
        shim = lib.HERE / "shim.py"
        environ = {"PATH": f"{bins}:{env}/bin:/usr/bin:/bin", "HOME": str(out / "home"), "LANG": "C.UTF-8",
                   "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0",
                   "OUROBOROS_IN_JAIL": "1",  # true: newer versions build their own jail a little differently here
                   "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
        kw = {"post": post} if post else {}
        with gateway.Gateway(meter, model, key, price, socket=sock_dir / "g", upstream=upstream,
                             extra=extra, **kw):
            res = sandbox.run([python, str(shim), str(out / "spec.json")], cwd=snap,
                              rw=[snap, out, sock_dir], ro=[env, agent, agent_src, shim, bins],
                              env=environ, timeout=CYCLE_TIMEOUT)
        record = {"cycle_status": "timeout" if res["timed_out"] else "no_record"}
        try:
            record = json.loads((out / "record.json").read_text())
        except (OSError, ValueError):
            record["details"] = res["stdout"][-800:]
        files = agent_changes(before, _source_state(snap, task["roots"]))
        row = {"id": task["id"], "resolved": False, "changed": sorted(files), "cycle": record.get("cycle_status"),
               **meter.summary()}
        if files:
            verdict = lib.score(task, cfg, files)
            row.update(resolved=verdict["resolved"], f2p_passed=verdict["f2p_passed"], f2p=verdict["f2p"],
                       p2p_broken=verdict["p2p_broken"])
            if not verdict["environment_ok"]:
                row["invalid"] = "environment drifted: the untouched tree does not test as it did when built"
        # A run the harness cut short is not a score. Running out of requests is:
        # every arm has the same allowance.
        if meter.over_allowance:
            row["invalid"] = "stopped by the paid allowance"
        elif meter.upstream_errors and not row["resolved"]:
            row["invalid"] = f"{meter.upstream_errors} model calls failed upstream"
        elif record.get("cycle_status") == "no_record" or (record.get("cycle_status") == "crashed" and not meter.requests):
            row["invalid"] = "the version did not start"
        if log_dir:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{task['id']}.log").write_text(res["stdout"])
            (log_dir / f"{task['id']}.json").write_text(json.dumps({"record": record, "files": files, "row": row},
                                                                   indent=1))
        return row
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(sock_dir, ignore_errors=True)
