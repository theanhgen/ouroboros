#!/usr/bin/env python3
"""Score the model-free repairer (src/ouroboros/repair.py) on the bench's tasks.

It gets what the cycle gets: the snapshot with its failing tests, nothing about
which tests or files matter. Its patch then goes through run.run_task's own
scoring, in the slot the gold patch uses, so the pass rule is the bench's and
is not restated here. No LLM, no network.

    python bench/score_repair.py                    # the 29 dev tasks
    python bench/score_repair.py --task <id> --budget 120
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
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import run  # noqa: E402


def jail(cmd: list[str], work: Path) -> list[str]:
    """Run mutated code with no network, no view of the answers, and writes only in work."""
    hidden = [common.TASKS_DIR.resolve(), common.RESULTS_DIR.resolve()]
    git = common.REPO / ".git"
    if sys.platform == "darwin":
        profile = run.SANDBOX_PROFILE.format(
            work=work.resolve(), shared=work.resolve(), home=Path.home().resolve(),
            tasks=hidden[0], results=hidden[1], git=git.resolve())
        return ["sandbox-exec", "-p", profile + "(deny network*)\n", *cmd]
    if not shutil.which("bwrap"):
        raise SystemExit("bubblewrap (bwrap) is needed: the repairer runs mutated code")
    args = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", str(Path.home()),
            "--bind", str(work), str(work), "--unshare-net", "--unshare-pid", "--die-with-parent"]
    for path in hidden:
        if path.exists():
            args += ["--tmpfs", str(path)]
    args += ["--tmpfs", str(git)] if git.is_dir() else []
    common_git = Path(common.git(common.REPO, "rev-parse", "--git-common-dir").strip())
    if not common_git.is_absolute():
        common_git = common.REPO / common_git
    if common_git.is_dir() and common_git.resolve() != git.resolve():
        args += ["--tmpfs", str(common_git.resolve())]
    return [*args, "--setenv", "TMPDIR", str(work / "tmp"), "--chdir", str(work), *cmd]


def clean_env() -> dict:
    """Only what python needs: no secrets, and no proxy the jail could not reach."""
    return {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TZ") if k in os.environ}


def repair_task(task: dict, budget: float, lanes: int) -> tuple[dict, str]:
    """(the repairer's report, its patch to src/ouroboros)."""
    work = Path(tempfile.mkdtemp(prefix=f"repair-{task['id']}-"))
    snap = work / "snap"
    try:
        (work / "tmp").mkdir()
        common.materialize(common.REPO, task["parent"], snap,
                           (Path(task["dir"]) / "test.patch").read_text(), init_git=True)
        report = work / "report.json"
        cmd = [sys.executable, "-I", str(common.REPO / "src" / "ouroboros" / "repair.py"), str(snap),
               "--budget", str(budget), "--lanes", str(lanes), "--json", str(report)]
        for name in common.forbidden_paths():
            cmd += ["--forbid", name]
        try:
            proc = subprocess.run(jail(cmd, work), env=clean_env(), capture_output=True, text=True,
                                  timeout=budget + 1200)
            tail = (proc.stdout + proc.stderr)[-2000:]
        except subprocess.TimeoutExpired:
            tail = "timed out"
        found = json.loads(report.read_text()) if report.exists() else {"status": "crashed", "log": tail}
        return found, run.agent_src_patch(snap)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def score(task: dict, patch: str, run_dir: Path) -> dict:
    """run.run_task's verdict on this patch: it sits where the gold patch would."""
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        shutil.copy(Path(task["dir"]) / "test.patch", tdir / "test.patch")
        (tdir / "gold.patch").write_text(patch)
        return run.run_task({**task, "dir": str(tdir)}, "gold", run_dir, argparse.Namespace(keep=False))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", choices=("dev", "smoke", "confirm"), default="dev")
    ap.add_argument("--task", action="append", default=[], help="run only these dev task ids")
    ap.add_argument("--budget", type=float, default=600.0, help="seconds of trying per task")
    ap.add_argument("--lanes", type=int, default=2)
    ap.add_argument("--note", default="")
    ap.add_argument("--resume", default="", metavar="RUN_ID", help="go on with a run that was cut off")
    args = ap.parse_args()

    tasks = run.load_tasks(args.split, args.task)
    if any(t["split"] == "heldout" for t in tasks):
        print("held-out tasks are not for this script", file=sys.stderr)
        return 2
    run_id = args.resume or f"{time.strftime('%Y%m%d-%H%M%S')}-repair-{uuid.uuid4().hex[:4]}"
    run_dir = common.RESULTS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=bool(args.resume))
    rows = json.loads((run_dir / "rows.json").read_text()) if args.resume else []
    done = {r["id"] for r in rows}
    print(f"{run_id}: {len(tasks)} tasks, {len(done)} already scored", flush=True)
    for task in tasks:
        if task["id"] in done:
            continue
        report, patch = repair_task(task, args.budget, args.lanes)
        # No patch cannot score: the null control is 0 of 43.
        row = score(task, patch, run_dir) if patch else {"id": task["id"], "resolved": False}
        row.update(mode="repair", report=report, patch=patch)
        row["false_merge"] = report["status"] == "repaired" and not row["resolved"]
        rows.append(row)
        (run_dir / "rows.json").write_text(json.dumps(rows, indent=2))
        print(f"  {'RESOLVED  ' if row['resolved'] else 'unresolved'}  {task['id']}  {report['status']}  "
              f"tried={report.get('tried')}/{report.get('generated')}  plausible={report.get('plausible')}  "
              f"f2p={row.get('f2p_passed', '-')}  {report.get('seconds')}s", flush=True)

    invalid = [r for r in rows if r.get("invalid")]
    scored = [r for r in rows if not r.get("invalid")]
    resolved = sum(bool(r["resolved"]) for r in scored)
    summary = {
        "run_id": run_id, "date": time.strftime("%Y-%m-%d"), "mode": "repair",
        "agent_sha": common.git(common.REPO, "rev-parse", "--short", "HEAD").strip(), "model_cfg": "-",
        "task_set": run.task_set_hash(tasks), "split": args.split if not args.task else "custom",
        "n": len(rows), "scored": len(scored), "resolved": resolved,
        "resolved_rate": round(resolved / len(scored), 3) if scored else 0.0,
        "false_merge": sum(r["false_merge"] for r in scored),
        "broke_other": sum(1 for r in scored if r.get("broke_other")),
        "llm_requests": 0, "prompt_tokens": 0, "completion_tokens": 0,
        "wall_min": round(sum(r["report"].get("seconds") or 0 for r in rows) / 60, 1), "note": args.note,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    with open(common.BENCH / "results.tsv", "a") as f:
        f.write("\t".join(str(summary[k]) for k in run.TSV_HEADER.strip().split("\t")) + "\n")
    print(json.dumps(summary, indent=2))
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main())
