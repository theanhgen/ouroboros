#!/usr/bin/env python3
"""Race versions of the pipeline on the same bugs: before, repaired, and the new solver.

    bench/compare.py                       # what it would cost; sends nothing
    bench/compare.py --go                  # run it, as far as today's cap allows
    bench/compare.py --go                  # tomorrow: the same command goes on

old    the cycle as it was before any of this work (--old-rev)
fixed  the same one-shot cycle with its eight faults repaired (--fixed-rev)
new    the cycle at this checkout with the solver on
plain  bench/mini.py: the same model with a shell, no pipeline. Not run unless asked
       for: --versions old,plain,new

Taken a few tasks at a time, each few by every version before the next few, so
a day the model is bad hits all versions alike, and so that a stop costs at
most one batch. Everything it learns is in one file,
bench/results/compare-<name>.json: that is the file to bring back.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import gateway  # noqa: E402
import outer  # noqa: E402
import run  # noqa: E402

VERSIONS = ("old", "fixed", "plain", "new")
BATCH = 5
MAX_TRIES = 3  # per task, version and round, when quota or the gateway cut it short
# Requests per task until this comparison has runs of its own to go by. old is
# measured (results.tsv, 5.8 to 6.7); the others are guesses.
FIRST_GUESS = {"old": 6.5, "fixed": 6.5, "plain": 20.0, "new": 14.0}
# Production's own models live on a gateway only the owner's network reaches.
# These two are its OpenRouter ones: its overflow model, and its last reviewer.
OPENROUTER = {
    "BENCH_LLM_BASE_URL": "https://openrouter.ai/api/v1",
    "BENCH_IMPROVEMENT_MODEL": "z-ai/glm-5.3:free",
    "BENCH_REVIEWER_MODEL": "nvidia/nemotron-3-ultra-550b-a55b:free",
}


def ceilings() -> dict:
    """The most a task can cost: the loops' own limits. The new cycle adds up to
    two reviews of up to two requests."""
    solver = int(os.environ.get("BENCH_SOLVER_MAX_REQUESTS", "30"))
    return {"old": 25, "fixed": 25, "plain": 40, "new": solver + 4}


def missing_models() -> list[str]:
    """Which of the models to be used OpenRouter no longer lists. Free, needs no key."""
    if "openrouter.ai" not in os.environ["BENCH_LLM_BASE_URL"]:
        return []
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=gateway.tls()))
    with opener.open("https://openrouter.ai/api/v1/models", timeout=60) as resp:
        listed = {m["id"] for m in json.load(resp)["data"]}
    wanted = [os.environ["BENCH_IMPROVEMENT_MODEL"], os.environ["BENCH_REVIEWER_MODEL"],
              *filter(None, os.environ.get("BENCH_FALLBACK_MODELS", "").split(","))]
    return [m for m in wanted if m not in listed]


class State:
    """Every attempt so far, by version, round and task, in the one results file."""

    def __init__(self, name: str):
        self.path = common.RESULTS_DIR / f"compare-{name}.json"
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {"attempts": []}

    def add(self, attempts: list[dict]) -> None:
        self.data["attempts"] += attempts

    def save(self, **about) -> None:
        self.data.update(about)
        text = json.dumps(self.data, indent=1)
        key = os.environ.get("BENCH_LLM_API_KEY")
        if key:  # it should be nowhere in here; this file travels
            text = text.replace(key, "[key]")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text)
        tmp.replace(self.path)

    def tries(self, version: str, round_: int, task: str) -> list[dict]:
        return [a for a in self.data["attempts"]
                if (a["version"], a["round"], a["id"]) == (version, round_, task)]

    def settled(self, version: str, round_: int, task: str) -> bool:
        tries = self.tries(version, round_, task)
        return len(tries) >= MAX_TRIES or any(not a.get("invalid") for a in tries)

    def per_task(self, version: str) -> float:
        spent = [a.get("requests", 0) for a in self.data["attempts"]
                 if a["version"] == version and not a.get("invalid")]
        return sum(spent) / len(spent) if len(spent) >= BATCH else FIRST_GUESS[version]


def plan(state: State, versions: list, runs: int, tasks: list[str]) -> list[tuple]:
    """(round, version, tasks) still to do, in order."""
    todo = []
    for round_ in range(1, runs + 1):
        for n, at in enumerate(range(0, len(tasks), BATCH)):
            shift = (n + round_ - 1) % len(versions)  # nobody always goes first
            for version in versions[shift:] + versions[:shift]:
                left = [t for t in tasks[at:at + BATCH] if not state.settled(version, round_, t)]
                if left:
                    todo.append((round_, version, left))
    return todo


def print_plan(state: State, todo: list, versions: list) -> None:
    likely = most = 0
    print(f"model {os.environ['BENCH_IMPROVEMENT_MODEL']}, reviewer {os.environ['BENCH_REVIEWER_MODEL']}")
    print(f"{common.daily_left()} of today's {common.DAILY_CAP} bench requests are left "
          f"(BENCH_DAILY_CAP; the live agent shares the key)")
    for version in versions:
        n = sum(len(tasks) for _, v, tasks in todo if v == version)
        each = state.per_task(version)
        measured = sum(1 for a in state.data["attempts"] if a["version"] == version and not a.get("invalid")) >= BATCH
        likely += each * n
        most += ceilings()[version] * n
        print(f"  {version:<6}{n:>4} tasks to go x {each:4.1f} requests ({'measured' if measured else 'guess'}) "
              f"= {each * n:4.0f}, at most {ceilings()[version] * n}")
    days = math.ceil(likely / max(1, common.DAILY_CAP))
    print(f"  total about {likely:.0f} requests, at most {most}: about {days} day(s) at this cap")


def run_batch(args: argparse.Namespace, version: str, round_: int, tasks: list[str], budget: int) -> list[dict]:
    cmd = [sys.executable, str(common.BENCH / "run.py"), "--no-row", "--workers", str(args.workers),
           "--max-requests", str(budget), "--note", f"compare {args.name}: {version}, round {round_}"]
    for t in tasks:
        cmd += ["--task", t]
    if args.hide_tests:
        cmd.append("--hide-tests")
    if version in ("old", "fixed"):
        with outer.Worktree(args.old_rev if version == "old" else args.fixed_rev) as tree:
            return collect(version, round_, [*cmd, "--mode", "cycle", "--agent-src", str(tree / "src")])
    return collect(version, round_, [*cmd, *(["--mode", "mini"] if version == "plain"
                                             else ["--mode", "cycle", "--solver"])])


def collect(version: str, round_: int, cmd: list[str]) -> list[dict]:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    run_id = ""
    for line in proc.stdout:
        run_id = run_id or line.split(":")[0]
        if line.startswith("  ") and not line.startswith('  "'):
            print(f"  {version:<6}{line.rstrip()}", flush=True)
    if proc.wait() != 0:
        raise SystemExit(f"run.py failed ({proc.returncode}); what was done so far is kept")
    run_dir = common.RESULTS_DIR / run_id
    summary = json.loads((run_dir / "summary.json").read_text())
    attempts = []
    for row in json.loads((run_dir / "rows.json").read_text()):
        log, diff = run_dir / f"{row['id']}.log", run_dir / f"{row['id']}.diff"
        attempts.append({
            "version": version, "round": round_, "run_id": run_id, "agent_sha": summary["agent_sha"],
            "model_cfg": summary["model_cfg"], "note": summary["note"], **row,
            "diff": diff.read_text(errors="replace")[:12_000] if diff.exists() else "",
            "log_tail": log.read_text(errors="replace")[-12_000:] if log.exists() else ""})
    return attempts


def report(state: State, versions: list) -> str:
    """The score so far. Versions are compared only on what every one of them has done."""
    by = defaultdict(dict)
    for a in state.data["attempts"]:
        if not a.get("invalid"):
            by[a["version"]][(a["round"], a["id"])] = a
    shared = set.intersection(*(set(by[v]) for v in versions)) if versions else set()
    lines = [f"{len(shared)} task runs done by all of: {', '.join(versions)}",
             f"{'':<8}{'solved':>8}{'false merges':>14}{'broke other':>13}{'requests/task':>15}{'min/task':>10}"
             f"{'cut short':>11}"]
    for v in versions:
        rows = [by[v][k] for k in shared]
        n = max(1, len(rows))
        cut = sum(1 for a in state.data["attempts"] if a["version"] == v and a.get("invalid"))
        lines.append(f"{v:<8}{sum(bool(r.get('resolved')) for r in rows):>8}"
                     f"{sum(bool(r.get('false_merge')) for r in rows):>14}"
                     f"{sum(bool(r.get('broke_other')) for r in rows):>13}"
                     f"{sum(r.get('requests', 0) for r in rows) / n:>15.1f}"
                     f"{sum(r.get('seconds', 0) for r in rows) / n / 60:>10.1f}{cut:>11}")
    for a, b in ((x, y) for i, x in enumerate(versions) for y in versions[i + 1:]):
        won = sum(1 for k in shared if by[b][k].get("resolved") and not by[a][k].get("resolved"))
        lost = sum(1 for k in shared if by[a][k].get("resolved") and not by[b][k].get("resolved"))
        lines.append(f"{b} solved {won} that {a} did not, and missed {lost} that {a} solved")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--versions", default="old,fixed,new", help=f"any of {', '.join(VERSIONS)}")
    ap.add_argument("--split", choices=("dev", "smoke", "confirm"), default="dev")
    ap.add_argument("--task", action="append", default=[], help="only these task ids")
    ap.add_argument("--runs", type=int, default=1, help="rounds: how often each version does each task")
    ap.add_argument("--name", default="", help="which comparison this is (default: from the options)")
    ap.add_argument("--old-rev", default="978440c3")
    ap.add_argument("--fixed-rev", default="d3b6ae92")
    ap.add_argument("--hide-tests", action="store_true", help="the live case (see run.py)")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--go", action="store_true", help="send the requests; without it only the plan is shown")
    args = ap.parse_args()
    for name, value in OPENROUTER.items():
        os.environ[name] = os.environ.get(name) or value
    versions = args.versions.split(",")
    if set(versions) - set(VERSIONS):
        ap.error(f"--versions takes any of {', '.join(VERSIONS)}")
    tasks = run.load_tasks(args.split, args.task)
    if not tasks or any(t["split"] == "heldout" for t in tasks):
        ap.error("no tasks" if not tasks else "held-out tasks are not for comparing versions")
    args.name = args.name or ("custom" if args.task else args.split) + ("-hidden" if args.hide_tests else "")

    state = State(args.name)
    models = [os.environ["BENCH_IMPROVEMENT_MODEL"], os.environ["BENCH_REVIEWER_MODEL"]]
    if state.data.get("models", models) != models:
        ap.error(f"{state.path.name} was made with {state.data['models']}; use --name for another comparison")
    ids = [t["id"] for t in tasks]
    todo = plan(state, versions, args.runs, ids)
    print_plan(state, todo, versions)
    gone = missing_models()
    if gone:
        print(f"OpenRouter no longer lists {', '.join(gone)}: set BENCH_IMPROVEMENT_MODEL / "
              "BENCH_REVIEWER_MODEL", file=sys.stderr)
        return 2
    if not args.go:
        if state.data["attempts"]:
            print("\n" + report(state, versions))
        print("\nNothing was sent. Add --go to run it.")
        return 0
    if not os.environ.get("BENCH_LLM_API_KEY"):
        print("BENCH_LLM_API_KEY is not set", file=sys.stderr)
        return 2

    finished = True
    for round_, version, batch in todo:
        left = common.daily_left()
        need = math.ceil(state.per_task(version) * len(batch) * 1.3)  # what is cut short is done again
        if left < need:
            print(f"\nstopping: the next step needs about {need} requests and {left} are left today")
            finished = False
            break
        attempts = run_batch(args, version, round_, batch, min(left, ceilings()[version] * len(batch)))
        state.add(attempts)
        state.save(name=args.name, models=models, task_set=run.task_set_hash(tasks), versions=versions,
                   old_rev=args.old_rev, fixed_rev=args.fixed_rev, new_sha=common.git(common.REPO, "rev-parse", "HEAD").strip(),
                   machine=f"{platform.system()} {platform.machine()}", updated=time.strftime("%Y-%m-%d %H:%M"),
                   report=report(state, versions).splitlines())
        if attempts and all(a.get("invalid") for a in attempts):
            why = next((a.get("run_message") or a.get("details") or a.get("harness_error") for a in attempts), "")
            print(f"\nstopping: nothing in that batch could be scored ({str(why)[:300]})")
            finished = False
            break
    if finished:
        finished = not plan(state, versions, args.runs, ids)
    print("\n" + report(state, versions))
    print(f"\n{'Done' if finished else 'Not finished: run the same command again tomorrow'}. "
          f"Results file: {state.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
