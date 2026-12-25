#!/usr/bin/env python3
"""Run the bench against a model on this machine, with the network cut.

run.py does the work; this points it at a local OpenAI-compatible server and
changes three things that only make sense there:
- the jail may reach this machine and nothing else, and that is proved first;
- requests go to their own ledger: they cost none of the shared daily quota;
- slow replies are waited for.

    python bench/local.py --url http://127.0.0.1:8080/v1 --model ouroboros-local --check
    python bench/local.py --url http://127.0.0.1:8080/v1 --model ouroboros-local -- --split dev

tools/own_brain.sh installs a model, starts the server and calls this.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import run  # noqa: E402
import score_repair  # noqa: E402

LOCAL_ONLY = """(deny network*)
(allow network* (local ip "localhost:*"))
(allow network* (remote ip "localhost:*"))
(allow network* (remote unix-socket))
"""
OUTSIDE = ("1.1.1.1", 443)


def local_sandbox(cmd: list[str], work: Path, shared: Path) -> list[str]:
    """run.sandbox_cmd's jail, limited to this machine."""
    if sys.platform == "darwin":
        full = _real_sandbox(cmd, work, shared)
        return [*full[:2], full[2] + LOCAL_ONLY, *full[3:]]
    # Linux: for testing this path. bwrap would cut localhost along with the
    # rest, so the network stays open here and prove_cut() says so.
    args = score_repair.jail(cmd, work)
    args.remove("--unshare-net")
    return [*args[:1], *args[1:args.index("--setenv")], "--bind", str(shared), str(shared),
            *args[args.index("--setenv"):args.index("--chdir")], "--chdir", str(work / "snap"), *cmd]


_real_sandbox = run.sandbox_cmd


def prove_cut(host: str, port: int) -> bool:
    """From inside the jail: is the model reachable, and the outside not?"""
    probe = ("import socket,sys\n"
             "def up(h,p):\n"
             "    try: socket.create_connection((h,p),5).close(); return True\n"
             "    except OSError: return False\n"
             f"print(up({host!r},{port}), up(*{OUTSIDE!r}))")
    work = Path(tempfile.mkdtemp(prefix="bench-probe-"))
    try:
        (work / "snap").mkdir()
        (work / "tmp").mkdir()
        out = subprocess.run(local_sandbox([sys.executable, "-c", probe], work, work), cwd=work / "snap",
                             capture_output=True, text=True, timeout=60)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    model, outside = (out.stdout.split() + ["?", "?"])[:2]
    if model != "True":
        raise SystemExit(f"the jail cannot reach the model at {host}:{port}: {out.stderr.strip()[-300:]}")
    # A machine that is offline anyway also answers False, which is as good.
    return outside == "False"


def check_client(url: str, model: str, key: str, cap: int = 4000) -> list[str]:
    """Send what the agent sends, through the agent's own client. Problems found."""
    sys.path.insert(0, str(common.REPO / "src"))
    from ouroboros import llm

    client = llm.make_client(key, base_url=url)
    problems = []
    tool = [{"type": "function", "function": {
        "name": "read_file", "description": "Read one file of the project.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}]
    ask = [{"role": "user", "content": "Use the tool to read src/app.py. Do not answer in text."}]

    def step(name: str, look, **kwargs) -> None:
        t0 = time.time()
        try:
            resp = llm.create_completion(client, model=model, **kwargs)
            choice = resp.choices[0]
            verdict = look(choice)
            speed = (getattr(resp, "timings", None) or {}).get("predicted_per_second")
            detail = f"{resp.usage.completion_tokens} tokens" + (f", {speed:.0f}/s" if speed else "")
        except Exception as exc:
            verdict, detail = f"{type(exc).__name__}: {str(exc)[:200]}", ""
        print(f"  {'ok ' if verdict is None else 'BAD'} {name}  {time.time() - t0:.1f}s  {detail}"
              + (f"  {verdict}" if verdict else ""), flush=True)
        if verdict:
            problems.append(f"{name}: {verdict}")

    def is_text(choice):
        return None if (choice.message.content or "").strip() else f"empty reply ({choice.finish_reason})"

    def is_tool_call(choice):
        calls = choice.message.tool_calls or []
        if not calls:
            return f"no tool call: {(choice.message.content or '')[:80]!r}"
        return None if "path" in json.loads(calls[0].function.arguments) else "wrong arguments"

    def is_json(choice):
        return None if isinstance(llm.parse_json_reply(choice.message.content), dict) else "not an object"

    step("plain reply", is_text, max_tokens=cap,
         messages=[{"role": "user", "content": "Reply with the single word: ready"}])
    step("tool call", is_tool_call, max_tokens=cap, messages=ask, tools=tool, tool_choice="auto")
    # As the cycle's own loop does it: a tool result, then a JSON answer.
    step("json after a tool result", is_json, max_tokens=cap, response_format={"type": "json_object"},
         messages=[*ask,
                   {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function", "function": {
                       "name": "read_file", "arguments": '{"path": "src/app.py"}'}}]},
                   {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": "x = 1\n"},
                   {"role": "user", "content": 'Answer as JSON: {"value_of_x": <number>}'}])
    return problems


def main() -> int:
    argv, rest = sys.argv[1:], []
    if "--" in argv:
        argv, rest = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--timeout", type=int, default=1800, help="seconds to wait for one reply")
    ap.add_argument("--check", action="store_true", help="only check the client path; no bench")
    ap.add_argument("--reply-cap", type=int, default=4000, help="longest reply the check allows, in tokens")
    ap.add_argument("--allow-open-network", action="store_true",
                    help="run although the jail could not be shown to cut the network")
    args = ap.parse_args(argv)
    where = urllib.parse.urlparse(args.url)
    if where.hostname not in ("127.0.0.1", "localhost"):
        ap.error("--url must be on this machine")

    key = os.environ.setdefault("BENCH_LLM_API_KEY", "local")
    os.environ.update(BENCH_LLM_BASE_URL=args.url, BENCH_IMPROVEMENT_MODEL=args.model,
                      BENCH_REVIEWER_MODEL=args.model, LLM_TIMEOUT_SECONDS=str(args.timeout))
    for name in list(os.environ):   # the model is here; a proxy only gets in the way
        if name.lower() in ("http_proxy", "https_proxy", "all_proxy"):
            del os.environ[name]
    print("client check:", flush=True)
    problems = check_client(args.url, args.model, key, args.reply_cap)
    if args.check:
        return 1 if problems else 0
    if problems:
        print("the server does not answer the way the agent needs; not running the bench", file=sys.stderr)
        return 1
    if prove_cut(where.hostname, where.port or 80):
        print("network: only this machine is reachable from the jail", flush=True)
    elif not args.allow_open_network:
        print("the jail can still reach the internet; stopping (--allow-open-network to go on)", file=sys.stderr)
        return 1

    run.sandbox_cmd = local_sandbox
    run.CYCLE_TIMEOUT = max(run.CYCLE_TIMEOUT, 4 * args.timeout)
    common.LEDGER = common.RESULTS_DIR / "ledger-local.tsv"
    common.DAILY_CAP = 10 ** 6
    # One at a time: two tasks share one model and only slow each other down.
    sys.argv = [str(Path(run.__file__)), "--mode", "cycle", "--workers", "1", "--max-requests", "5000", *rest]
    return run.main()


if __name__ == "__main__":
    sys.exit(main())
