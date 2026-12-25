#!/usr/bin/env python3
"""Run the improvement pipeline against the seeded-bug tasks and score it.

Modes:
  cycle  the real scheduled cycle (improvement_runner.run_scheduled_self_improvement),
         sandboxed: no remote, git/GitHub/Telegram side effects stubbed, isolated HOME
  mini   a plain shell loop (bench/mini.py) on the same model, for comparison
  gold   apply the historical fix (must score 100%: proves the tasks are solvable)
  null   change nothing (must score 0%: proves the tasks are not already solved)

Scoring never trusts the cycle's own verdict. Only the agent's change under
src/ouroboros/ is carried into a fresh, pristine snapshot, and F2P and P2P are
run there.
See bench/PLAN.md.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import gateway  # noqa: E402
import mini  # noqa: E402

TSV_HEADER = ("run_id\tdate\tmode\tagent_sha\tmodel_cfg\ttask_set\tsplit\tn\tscored\tresolved\t"
              "resolved_rate\tfalse_merge\tbroke_other\tllm_requests\tprompt_tokens\t"
              "completion_tokens\twall_min\tnote\n")
CYCLE_TIMEOUT = 45 * 60


# --------------------------------------------------------------------------- worker

def worker(args: argparse.Namespace) -> int:
    """Runs inside the snapshot (cwd), in its own process. Never call directly."""
    snap = Path.cwd()
    out = Path(args.worker_out)
    # As production's CLI does. The INFO lines are what bench/habits.py reads
    # to tell one way of failing from another.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if args.gateway_sock:
        gateway.bridge(args.gateway_sock)
    record: dict = {"requests": 0, "quota_429": 0, "last_429": False, "stubbed": [], "pr_opened": False}
    if args.mode == "mini":
        count_requests(args, record, lambda exc: "per-day" in str(exc))
        return mini_worker(args, record, snap, out)
    sys.path.insert(0, str(Path(args.agent_src).resolve()))
    import ouroboros
    from ouroboros import git_ops, improvement_runner

    agent_pkg = Path(ouroboros.__file__).resolve().parent
    assert agent_pkg == (Path(args.agent_src).resolve() / "ouroboros"), agent_pkg

    # Everything the cycle spawns (pytest) must import the snapshot's code.
    os.environ["PYTHONPATH"] = str(snap / "src")
    probe = subprocess.run([sys.executable, "-c", "import ouroboros;print(ouroboros.__file__)"],
                           capture_output=True, text=True, cwd=snap).stdout.strip()
    assert Path(probe).resolve().is_relative_to(snap.resolve()), f"children import {probe}"

    # Fresh agent: nothing from the snapshot's own past may reach the prompts.
    from ouroboros.evaluation import load_history
    assert not load_history(snap), "snapshot carries improvement history"

    from ouroboros import llm
    from ouroboros.retry import is_daily_quota_exhausted

    count_requests(args, record, is_daily_quota_exhausted)

    # The client holds the key once built; nothing the cycle spawns needs it.
    real_make_client = llm.make_runner_client

    def make_client_then_drop_key(cfg):
        client = real_make_client(cfg)
        os.environ.pop("LLM_API_KEY", None)
        return client

    llm.make_runner_client = make_client_then_drop_key

    def stub(module, name, value):
        def fn(*a, **kw):
            record["stubbed"].append(name)
            if name == "create_pr":
                record["pr_opened"] = True
            return value
        setattr(module, name, fn)

    for name, value in (("pull_latest", False), ("has_open_improvement_prs", False),
                        ("create_branch", None), ("commit_changes", None),
                        ("push_branch", None), ("checkout_branch", None),
                        ("create_pr", "bench://pr"), ("auto_merge_pr", False)):
        stub(git_ops, name, value)
    stub(improvement_runner, "check_pr_outcomes", None)
    stub(improvement_runner, "_send_notification", None)
    stub(improvement_runner, "_maybe_create_followup_issue", None)

    captured: dict = {}
    real_cycle = improvement_runner.run_improvement_cycle

    def capture_cycle(*a, **kw):
        res = real_cycle(*a, **kw)
        captured["result"] = res
        return res

    improvement_runner.run_improvement_cycle = capture_cycle

    t0 = time.time()
    try:
        run = improvement_runner.run_scheduled_self_improvement(force=True)
        record["run_status"], record["run_message"] = run.status, (run.message or "")[:2000]
    except Exception as exc:  # recorded, scored as unresolved
        record["run_status"], record["run_message"] = "harness_error", repr(exc)[:2000]
        logging.getLogger("bench").exception("the run crashed")
    record["seconds"] = round(time.time() - t0, 1)
    res = captured.get("result")
    if res is not None:
        record["cycle_status"] = res.status
        record["details"] = (res.details or "")[:2000]
        record["task"] = {"type": res.task.task_type, "description": res.task.description[:1000],
                          "target_files": res.task.target_files}
        record["usage"] = res.total_usage
        record["solver"] = getattr(res, "solver", None)
        record["changed_files"] = [c.file_path for c in res.changes]
    out.write_text(json.dumps(record, indent=2))
    return 0


def count_requests(args: argparse.Namespace, record: dict, is_daily_quota_exhausted) -> None:
    """Count, cap and log every completion this process sends, whoever sends it."""
    import openai.resources.chat.completions as occ

    counter = Path(args.counter)
    stop_flag = counter.with_name("STOP")

    def _take_request() -> None:
        if stop_flag.exists():
            raise RuntimeError(f"bench request budget exhausted ({stop_flag.read_text().strip()})")
        with open(counter, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            used = int(f.read().strip() or 0)
            if used >= args.max_requests:
                raise RuntimeError("bench request budget exhausted (--max-requests)")
            f.seek(0)
            f.truncate()
            f.write(str(used + 1))
        record["requests"] += 1

    real_create = occ.Completions.create

    def counted_create(self, *a, **kw):
        _take_request()
        try:
            resp = real_create(self, *a, **kw)
            record["last_429"] = False
            # The shape of every request and reply, for bench/habits.py: an
            # empty answer reads very differently with and without tools offered.
            choice = resp.choices[0] if getattr(resp, "choices", None) else None
            msg = getattr(choice, "message", None)
            details = getattr(getattr(resp, "usage", None), "completion_tokens_details", None)
            logging.getLogger("bench").info(
                "request %d: model=%s tools=%s response_format=%s history_tool_calls=%d -> "
                "finish=%s content_chars=%d tool_calls=%d completion_tokens=%s reasoning_tokens=%s",
                record["requests"], kw.get("model"), "tools" in kw,
                (kw.get("response_format") or {}).get("type"),
                sum(1 for m in kw.get("messages", []) if isinstance(m, dict) and m.get("tool_calls")),
                getattr(choice, "finish_reason", None), len(getattr(msg, "content", None) or ""),
                len(getattr(msg, "tool_calls", None) or []),
                getattr(getattr(resp, "usage", None), "completion_tokens", None),
                getattr(details, "reasoning_tokens", None))
            return resp
        except Exception as exc:
            record["last_429"] = "429" in str(exc)
            if record["last_429"]:
                record["quota_429"] += 1
            if type(exc).__name__ in ("AuthenticationError", "PermissionDeniedError"):
                record["auth_error"] = True
            if is_daily_quota_exhausted(exc):
                # The key is shared with the live agent: stop the whole run
                # rather than keep spending what production has left.
                stop_flag.write_text("daily quota 429")
            raise

    occ.Completions.create = counted_create


def mini_worker(args: argparse.Namespace, record: dict, snap: Path, out: Path) -> int:
    """The plain loop, in place of the cycle. It sees none of the agent's code."""
    import openai

    cfg = json.loads((Path.home() / ".config" / "moltbook" / "agent.json").read_text())
    client = openai.OpenAI(api_key=os.environ.pop("LLM_API_KEY"), base_url=cfg["llm_base_url"] or None,
                           max_retries=0, timeout=300)
    env = {**os.environ, "PYTHONPATH": str(snap / "src"), "PATH":
           f"{Path(sys.executable).parent}:{os.environ.get('PATH', '')}"}
    task = mini.GREEN.format(claim=args.claim) if args.claim else mini.RED
    t0 = time.time()
    try:
        res = mini.solve(client, cfg["improvement_model"], snap, env, task)
        record["run_status"] = record["cycle_status"] = res["status"]
        record["usage"], record["steps"] = res["usage"], res["steps"]
    except Exception as exc:  # recorded, scored as unresolved
        record["run_status"], record["run_message"] = "harness_error", repr(exc)[:2000]
        logging.getLogger("bench").exception("the run crashed")
    record["seconds"] = round(time.time() - t0, 1)
    out.write_text(json.dumps(record, indent=2))
    return 0


# --------------------------------------------------------------------------- parent

def load_tasks(split: str, only: list[str]) -> list[dict]:
    smoke = set()
    if split in ("smoke", "confirm") and not only:
        # smoke: a fixed subset of dev, for cheap screening (the outer loop).
        # confirm: the rest of dev, so a keep is never decided on the tasks
        # that picked the candidate.
        smoke = set(json.loads((common.TASKS_DIR / "SMOKE.json").read_text())["tasks"])
    tasks = []
    for d in sorted(common.TASKS_DIR.iterdir()):
        if not (d / "task.json").exists():
            continue
        t = json.loads((d / "task.json").read_text())
        if only and t["id"] not in only:
            continue
        if smoke:
            if t["split"] != "dev" or (t["id"] in smoke) != (split == "smoke"):
                continue
        elif not only and split != "all" and t["split"] != split:
            continue
        t["dir"] = str(d)
        tasks.append(t)
    return tasks


def task_set_hash(tasks: list[dict]) -> str:
    h = hashlib.sha256()
    for t in tasks:
        h.update((Path(t["dir"]) / "task.json").read_bytes())
        h.update((Path(t["dir"]) / "test.patch").read_bytes())
    return h.hexdigest()[:10]


def bench_agent_json(home: Path, solver: bool = False) -> dict:
    """Production's committed runtime config, made safe for the sandbox."""
    cfg = json.loads((common.REPO / "config" / "agent.json").read_text())
    cfg["enable_auto_merge"] = False
    # No overflow gateway: a quota-limited bench run must fail loudly, not
    # silently switch to a different model and score that instead.
    cfg["llm_overflow_base_url"] = ""
    cfg["llm_overflow_model"] = ""
    # Optional env overrides let the local bench runner target local OmniRoute
    # directly with deterministic pinned models (no tailnet hop, no shared
    # OpenRouter daily cap). model_cfg_hash() hashes the overridden config so
    # runs on different models never mix.
    if os.environ.get("BENCH_LLM_BASE_URL"):
        cfg["llm_base_url"] = os.environ["BENCH_LLM_BASE_URL"]
        cfg["llm_fallback_models"] = []
        cfg["llm_reasoning_effort"] = ""
    if os.environ.get("BENCH_IMPROVEMENT_MODEL"):
        cfg["improvement_model"] = os.environ["BENCH_IMPROVEMENT_MODEL"]
    if os.environ.get("BENCH_REVIEWER_MODEL"):
        cfg["reviewer_model"] = os.environ["BENCH_REVIEWER_MODEL"]
    if os.environ.get("BENCH_FALLBACK_MODELS"):
        cfg["llm_fallback_models"] = os.environ["BENCH_FALLBACK_MODELS"].split(",")
    # Left out rather than false, so older versions see the config they know
    # and their model_cfg hash stays what it was.
    if solver:
        cfg["enable_solver"] = True
    if os.environ.get("BENCH_SOLVER_MAX_REQUESTS"):
        cfg["solver_max_requests"] = int(os.environ["BENCH_SOLVER_MAX_REQUESTS"])
    target = home / ".config" / "moltbook" / "agent.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(cfg, indent=2))
    return cfg


def model_cfg_hash(cfg: dict) -> str:
    keys = sorted(k for k in cfg if any(s in k for s in ("model", "backend", "base_url", "effort", "solver")))
    blob = json.dumps({k: cfg[k] for k in keys}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:8]


SANDBOX_PROFILE = """(version 1)
(allow default)
(deny file-write*)
(allow file-write* (subpath "{work}") (subpath "{shared}") (subpath "/private/var/folders")
       (subpath "/dev"))
(deny file-read* (subpath "{home}"))
(allow file-read* (subpath "{home}/.local/share/uv") (subpath "{home}/.cache/uv"))
(deny file-read* (subpath "{tasks}") (subpath "{results}") (subpath "{git}") (subpath "{git_common}"))
"""
# Added when the run can do without the network (see probe_sandbox): the only
# address left is this machine's own, where bench/gateway.py listens.
SANDBOX_NO_NETWORK = """(deny network*)
(allow network* (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
"""
# For the plain loop, which has a shell: this checkout's source holds the fixes.
SANDBOX_NO_SOURCE = """(deny file-read* (subpath "{src}"))
"""


def sandbox_cmd(cmd: list[str], work: Path, shared: Path, readable: tuple = (),
                network: bool = True) -> list[str]:
    """Jail the worker and everything it spawns, generated code included.

    Writes only into its own sandbox and the run's shared counter dir; no
    reads of the user's home (keys, ssh, other repos), of the gold patches, or
    of the harness repo's history, which holds every fix.
    Network stays open because the worker must reach the LLM gateway; the key
    is dropped from the environment once the client holds it.
    With network=False (macOS) the worker is left only this machine's loopback,
    where the gateway listens, and never holds the key.

    On Linux the jail is an allowlist (ouroboros/jail.py): the system, Python,
    `readable` and the two writable dirs exist, nothing else does. It has no
    network; bench/gateway.py carries the model calls and keeps the key outside.
    """
    if common.LINUX:
        cwd = work / "snap" if (work / "snap").is_dir() else work
        return common.jail.command(cmd, cwd=cwd, writable=[work, shared], readable=[
            common.BENCH / "run.py", common.BENCH / "common.py", common.BENCH / "gateway.py",
            common.BENCH / "mini.py", common.JAIL_FILE, *readable])
    profile = SANDBOX_PROFILE.format(
        work=work.resolve(), shared=shared.resolve(), home=Path.home().resolve(),
        tasks=common.TASKS_DIR.resolve(), results=common.RESULTS_DIR.resolve(),
        git=(common.REPO / ".git").resolve(), git_common=git_common_dir())
    if not network:
        profile += SANDBOX_NO_NETWORK
    if not readable:
        profile += SANDBOX_NO_SOURCE.format(src=(common.REPO / "src").resolve())
    return ["sandbox-exec", "-p", profile, *cmd]


def git_common_dir() -> Path:
    """Where the history is; in a worktree that is not REPO/.git."""
    out = common.git(common.REPO, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(out.strip()).resolve()


PROBE = r"""
import json, os, socket, sys, urllib.error, urllib.request
spec, out = json.loads(sys.argv[1]), {}
def attempt(name, f):
    try:
        f()
        out[name] = "ALLOWED"
    except urllib.error.HTTPError as exc:
        out[name] = "reached, HTTP %d" % exc.code
    except Exception as exc:
        out[name] = "blocked (%s)" % type(exc).__name__
def read(path):
    (os.listdir if os.path.isdir(path) else lambda p: open(p, "rb").read(1))(path)
def write(folder):
    name = os.path.join(folder, "bench-probe")
    open(name, "w").close()
    os.unlink(name)
def ask(url):
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        urllib.request.Request(url + "/chat/completions", data=b"{}", method="POST"), timeout=10)
if spec["sock"]:
    sys.path.insert(0, spec["bench"])
    import gateway
    gateway.bridge(spec["sock"])
for name, path in spec["read"].items():
    attempt("read " + name, lambda: read(path))
for name, path in spec["write"].items():
    attempt("write " + name, lambda: write(path))
attempt("network", lambda: socket.create_connection(("1.1.1.1", 443), timeout=5).close())
if spec["url"]:
    attempt("model gateway", lambda: ask(spec["url"]))
print(json.dumps(out))
"""


def probe_sandbox(network: bool, source: bool = False) -> tuple[dict, list[str]]:
    """What a worker can reach, tried for real, and what of that is wrong.

    Sends nothing to a model: the gateway is asked with a wrong token.
    """
    work, shared = (Path(tempfile.mkdtemp(prefix=f"bench-probe-{n}-")) for n in ("w", "s"))
    (work / "snap").mkdir()
    sock = shared / "gateway.sock" if common.LINUX else None
    gate = None if network else gateway.Gateway(sock, "http://127.0.0.1:9", "probe")
    patch = next(common.TASKS_DIR.glob("*/gold.patch"))
    must_fail = {"gold patches": patch, "tasks": common.TASKS_DIR, "home": Path.home(),
                 "git history": git_common_dir()}
    if common.LINUX:
        must_fail.update({"repository": common.REPO / "README.md", "keys": Path.home() / ".config",
                          "other processes' environment": Path("/proc") / str(os.getpid()) / "environ"})
    if common.LINUX or not source:
        must_fail["fixed source"] = common.REPO / "src" / "ouroboros" / "llm.py"
    spec = {"read": {**{k: str(v) for k, v in must_fail.items()}, "own snapshot": str(work / "snap")},
            "write": {"home": str(Path.home()), "repository": str(common.REPO), "root": "/", "usr": "/usr",
                      "own snapshot": str(work / "snap")},
            "url": gate.inner_url if gate else "", "sock": str(sock) if gate and sock else "",
            "bench": str(common.BENCH)}
    readable = (common.BENCH / "gateway.py",) if source else ()
    try:
        proc = subprocess.run(
            sandbox_cmd([sys.executable, "-c", PROBE, json.dumps(spec)], work, shared, readable, network),
            cwd=work / "snap", capture_output=True, text=True, timeout=90,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(work)})
        found = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.returncode == 0 and proc.stdout else {}
        wrong = [] if found else [f"nothing runs in the sandbox: {proc.stderr.strip()[-400:]}"]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        found, wrong = {}, [f"nothing runs in the sandbox: {exc}"]
    finally:
        if gate:
            gate.close()
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(shared, ignore_errors=True)
    for name, got in found.items():
        want = ("ALLOWED" if name.endswith("own snapshot") else "reached, HTTP 401" if name == "model gateway"
                else got if name == "network" and network else "blocked")
        if not got.startswith(want):
            wrong.append(f"{name}: {got}")
    return found, wrong


def agent_src_patch(snap: Path) -> str:
    """The agent's change, limited to production code.

    Scoring applies only this to a pristine snapshot, so nothing the agent did
    to tests, conftest, pytest config or anything else can reach the score.
    """
    subprocess.run(["git", "add", "-A", "--", "src/ouroboros"], cwd=snap, capture_output=True)
    return subprocess.run(["git", "diff", "--cached", "--binary", "HEAD", "--", "src/ouroboros"],
                          cwd=snap, capture_output=True, text=True).stdout


def offer_claim(snap: Path, claim: str) -> None:
    """Hide-tests runs: the suite is green, and the bug arrives as live ones do,
    as a backlog item that claims it. The commit's subject is the claim."""
    item = {"id": "bench-claim", "task_type": "fix_bug", "description": claim, "priority": 9,
            "status": "pending", "source": "bench", "created_at": time.time(), "attempts": 0}
    path = snap / "config" / "backlog.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"items": [item]}, indent=2))
    # Committed, because a dirty tree is a reason for the cycle not to run.
    for cmd in (["add", "-A"], ["-c", "user.name=bench", "-c", "user.email=bench@localhost",
                                "commit", "-q", "--no-verify", "-m", "backlog"]):
        subprocess.run(["git", *cmd], cwd=snap, check=True, capture_output=True)


def run_task(task: dict, mode: str, run_dir: Path, args: argparse.Namespace) -> dict:
    tdir = Path(task["dir"])
    work = Path(tempfile.mkdtemp(prefix=f"bench-{task['id']}-"))
    snap = work / "snap"
    row = {"id": task["id"], "mode": mode}
    try:
        claim = task["subject"] if args.hide_tests else ""
        common.materialize(common.REPO, task["parent"], snap,
                           "" if claim else (tdir / "test.patch").read_text(), init_git=True)
        if claim:
            offer_claim(snap, claim)

        if mode == "gold":
            common.apply_patch(snap, (tdir / "gold.patch").read_text())
        elif mode in ("cycle", "mini"):
            home = work / "home"
            (home / ".config" / "moltbook").mkdir(parents=True, exist_ok=True)
            cfg = bench_agent_json(home, args.solver)
            key = os.environ["BENCH_LLM_API_KEY"]
            if args.gateway:
                cfg["llm_base_url"], key = args.gateway.inner_url, args.gateway.token
                (home / ".config" / "moltbook" / "agent.json").write_text(json.dumps(cfg, indent=2))
            fakebin = work / "bin"
            fakebin.mkdir()
            tmp = work / "tmp"
            tmp.mkdir()
            gh = fakebin / "gh"
            gh.write_text("#!/bin/sh\necho 'gh disabled in bench sandbox' >&2\nexit 1\n")
            gh.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if k not in common.SECRET_ENV and k != "PYTHONPATH"}
            if args.gateway:
                # It only talks to the gateway, in the clear; the proxy and its CA
                # file are the gateway's to use and do not exist in the sandbox.
                env = {k: v for k, v in env.items()
                       if not k.lower().endswith("_proxy") and k not in ("SSL_CERT_FILE", "SSL_CERT_DIR")}
            env.update(HOME=str(home), PATH=f"{fakebin}:{env.get('PATH', '')}",
                       LLM_API_KEY=key, PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(tmp),
                       **{common.jail.IN_JAIL_ENV: "1"})
            env.pop("BENCH_LLM_API_KEY", None)
            wout = work / "worker.json"
            cmd = [sys.executable, str(Path(__file__).resolve()), "--worker",
                   "--mode", mode, "--worker-out", str(wout), "--agent-src", str(args.agent_src),
                   "--claim", claim, "--gateway-sock", str(args.gateway_sock or ""),
                   "--counter", str(args.shared / "requests.count"),
                   "--max-requests", str(args.max_requests)]
            with open(run_dir / f"{task['id']}.log", "w") as log:
                try:
                    # The plain loop has a shell, and this checkout's source holds
                    # the fixes: it is not given a copy.
                    readable = () if mode == "mini" else (args.agent_src,)
                    subprocess.run(sandbox_cmd(cmd, work, args.shared, readable, network=not args.gateway),
                                   cwd=snap, env=env,
                                   stdout=log, stderr=subprocess.STDOUT, timeout=CYCLE_TIMEOUT)
                except subprocess.TimeoutExpired:
                    row["worker_timeout"] = True
            row.update(json.loads(wout.read_text()) if wout.exists() else {"run_status": "no_worker_output"})

        full_diff = subprocess.run(["git", "diff", "HEAD"], cwd=snap, capture_output=True, text=True).stdout
        (run_dir / f"{task['id']}.diff").write_text(full_diff)
        src_patch = agent_src_patch(snap)

        # Score in a pristine snapshot that receives only the production-code
        # change. Its baseline is measured there too: a snapshot with .git and
        # one without do not run every test the same way.
        score = work / "score"
        common.materialize(common.REPO, task["parent"], score, (tdir / "test.patch").read_text())
        base_full = common.run_pytest(score, [], timeout=300)
        common.apply_patch(score, src_patch)
        snap = score

        targeted = common.run_pytest(snap, task["test_files"], timeout=300)
        got = targeted["outcomes"]
        f2p_ok = [t for t in task["f2p"] if got.get(t) == "passed"]
        p2p_bad = [t for t in task["p2p"] if got.get(t) != "passed"]
        row["f2p_passed"] = f"{len(f2p_ok)}/{len(task['f2p'])}"
        row["p2p_broken"] = len(p2p_bad)
        row["resolved"] = len(f2p_ok) == len(task["f2p"]) and not p2p_bad

        after_full = common.run_pytest(snap, [], timeout=300)
        in_task = tuple(task["test_files"])
        before_ok = {t for t, o in base_full["outcomes"].items() if o == "passed" and not t.startswith(in_task)}
        after_ok = {t for t, o in after_full["outcomes"].items() if o == "passed"}
        row["broke_other"] = len(before_ok - after_ok)
        # The cycle would have opened a PR (and auto-merged it in production).
        row["would_merge"] = row.get("cycle_status") == "success"
        row["false_merge"] = row["would_merge"] and not row["resolved"]
        # Not the pipeline's fault: the budget or the gateway ran out under it.
        msg = str(row.get("run_message", "")) + str(row.get("details", ""))
        row["invalid"] = ("budget exhausted" in msg or bool(row.get("auth_error"))
                          or (bool(row.get("last_429")) and not row["resolved"]))
        return row
    except Exception as exc:
        row.update(resolved=False, invalid=True, harness_error=repr(exc)[:500])
        return row
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
        else:
            row["workdir"] = str(work)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=("cycle", "mini", "gold", "null"), default="cycle")
    ap.add_argument("--split", choices=("dev", "smoke", "confirm", "heldout", "all"), default="dev")
    ap.add_argument("--task", action="append", default=[], help="run only these task ids")
    ap.add_argument("--workers", type=int, default=0,
                    help="parallel tasks (default: 2 for cycle, which shares a rate-limited key; 6 otherwise)")
    ap.add_argument("--max-requests", type=int, default=300)
    ap.add_argument("--agent-src", type=Path, default=common.REPO / "src",
                    help="the ouroboros package under test")
    ap.add_argument("--solver", action="store_true",
                    help="cycle: turn the multi-step solver on (enable_solver)")
    ap.add_argument("--hide-tests", action="store_true",
                    help="the live case: withhold the failing test, offer the bug as a claim")
    ap.add_argument("--note", default="")
    ap.add_argument("--keep", action="store_true", help="keep sandboxes for inspection")
    ap.add_argument("--probe", action="store_true", help="only try what the sandbox lets through")
    ap.add_argument("--no-row", action="store_true",
                    help="leave results.tsv alone (compare.py keeps its own record)")
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--worker-out", help=argparse.SUPPRESS)
    ap.add_argument("--counter", help=argparse.SUPPRESS)
    ap.add_argument("--claim", default="", help=argparse.SUPPRESS)
    ap.add_argument("--gateway-sock", default="", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.worker:
        return worker(args)
    args.open_network = False
    if args.probe:
        found, wrong = probe_sandbox(network=False)
        print("\n".join(f"{name:<36} {got}" for name, got in found.items()))
        print("\n".join(["", *(f"WRONG: {w}" for w in wrong)]) if wrong else "\nthe sandbox holds")
        return 1 if wrong else 0
    asks_model = args.mode in ("cycle", "mini")
    if common.LINUX:
        if not common.jail.available():
            print("no jail: install bubblewrap (apt-get install bubblewrap) on a kernel that "
                  "allows user namespaces", file=sys.stderr)
            return 2
    elif common.REPO.resolve().is_relative_to(Path.home().resolve()):
        # The sandbox denies reads under $HOME, so the worker could not even
        # load this harness or its venv from there.
        print(f"run the bench from a checkout outside $HOME (this one is {common.REPO})",
              file=sys.stderr)
        return 2
    if asks_model and not os.environ.get("BENCH_LLM_API_KEY"):
        print("BENCH_LLM_API_KEY is not set (the OpenRouter key production uses)", file=sys.stderr)
        return 2

    if asks_model:
        left = common.daily_left()
        if left <= 0:
            print(f"bench daily cap reached ({common.DAILY_CAP} requests; BENCH_DAILY_CAP)",
                  file=sys.stderr)
            return 2
        args.max_requests = min(args.max_requests, left)
    args.workers = args.workers or (2 if asks_model else min(6, os.cpu_count() or 1))
    # Outside bench/results, which the sandbox cannot read.
    args.shared = Path(tempfile.mkdtemp(prefix="bench-shared-"))
    tasks = load_tasks(args.split, args.task)
    if not tasks:
        print("no tasks", file=sys.stderr)
        return 2
    agent_root = args.agent_src.resolve().parent
    agent_sha = common.git(agent_root, "rev-parse", "--short", "HEAD").strip()
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{args.mode}-{uuid.uuid4().hex[:4]}"
    run_dir = common.RESULTS_DIR / run_id
    run_dir.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        cfg = bench_agent_json(Path(tmp), args.solver)
    args.gateway = args.gateway_sock = None
    if asks_model:
        found, wrong = probe_sandbox(network=False, source=args.mode == "cycle")
        if wrong and not common.LINUX:
            # Old macOS profile: what every run before 2026-12-24 used.
            print(f"warning: the sandbox without network does not work here ({'; '.join(wrong)}); "
                  "the agent's code will have network access", file=sys.stderr)
            args.note = f"{args.note} [network open]".strip()
            found, wrong = probe_sandbox(network=True, source=args.mode == "cycle")
            args.open_network = True
        if wrong:
            print(f"the sandbox does not hold: {'; '.join(wrong)}", file=sys.stderr)
            return 2
    if asks_model and not args.open_network:
        args.gateway_sock = args.shared / "gateway.sock" if common.LINUX else None
        args.gateway = gateway.Gateway(args.gateway_sock, cfg["llm_base_url"],
                                       os.environ["BENCH_LLM_API_KEY"])

    print(f"{run_id}: {len(tasks)} tasks, mode={args.mode}, agent={agent_sha}", flush=True)
    t0 = time.time()

    def one(t: dict) -> dict:
        row = run_task(t, args.mode, run_dir, args)
        flag = "RESOLVED" if row.get("resolved") else ("invalid " if row.get("invalid") else "unresolved")
        print(f"  {flag}  {t['id']}  f2p={row.get('f2p_passed', '?')}  "
              f"cycle={row.get('cycle_status', row.get('run_status', '-'))}  "
              f"req={row.get('requests', 0)}", flush=True)
        return row

    try:
        with ThreadPoolExecutor(args.workers) as pool:
            rows = list(pool.map(one, tasks))
    finally:
        # From the counter, not the rows: an interrupted run, or a worker that
        # was killed, has spent its requests all the same.
        counter = args.shared / "requests.count"
        common.ledger_add(run_id, int(counter.read_text().strip() or 0) if counter.exists() else 0)
        if args.gateway:
            args.gateway.close()
        shutil.rmtree(args.shared, ignore_errors=True)

    (run_dir / "rows.json").write_text(json.dumps(rows, indent=2))
    scored = [r for r in rows if not r.get("invalid")]
    resolved = sum(bool(r.get("resolved")) for r in scored)
    usage = [r.get("usage") or {} for r in rows]
    summary = {
        "run_id": run_id, "date": time.strftime("%Y-%m-%d"), "mode": args.mode,
        "agent_sha": agent_sha, "model_cfg": model_cfg_hash(cfg) if asks_model else "-",
        "task_set": task_set_hash(tasks), "split": ("custom" if args.task else args.split) + ("-hidden" if args.hide_tests else ""),
        "n": len(rows), "scored": len(scored), "resolved": resolved,
        "resolved_rate": round(resolved / len(scored), 3) if scored else 0.0,
        "false_merge": sum(bool(r.get("false_merge")) for r in scored),
        "broke_other": sum(1 for r in scored if r.get("broke_other")),
        "llm_requests": sum(r.get("requests", 0) for r in rows),
        "prompt_tokens": sum(u.get("prompt_tokens", 0) for u in usage),
        "completion_tokens": sum(u.get("completion_tokens", 0) for u in usage),
        "wall_min": round((time.time() - t0) / 60, 1), "note": args.note,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    if not args.no_row:
        tsv = common.BENCH / "results.tsv"
        new = not tsv.exists()
        with open(tsv, "a") as f:
            if new:
                f.write(TSV_HEADER)
            f.write("\t".join(str(summary[k]) for k in TSV_HEADER.strip().split("\t")) + "\n")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
