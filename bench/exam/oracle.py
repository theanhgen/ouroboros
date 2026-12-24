#!/usr/bin/env python3
"""Can every version solve a bug at all here? Run them with a model that knows the fix.

  python bench/exam/oracle.py [--tasks 3] [--version 2026-02]

A scripted model names the right files and writes the right edit, in whichever
format the version asks for. No network, no key, no cost. A version that fails
even so is stopped by the exam's plumbing or by its own rules, not by its
thinking, and the log says which. This is a check of the harness: its scores
are never results.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["BENCH_SPEND_LEDGER"] = str(Path(tempfile.mkdtemp(prefix="exam-oracle-")) / "spend.tsv")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import arms  # noqa: E402
import examlib as lib  # noqa: E402
import paid_gateway as gateway  # noqa: E402
import race  # noqa: E402
import runner  # noqa: E402


def fixed_files(task: dict, cfg: dict) -> dict[str, tuple[str, str]]:
    repo = lib.ensure_commits(task["project"], cfg, task["parent"], task["commit"])

    def show(rev: str, path: str) -> str:
        try:
            return lib.git(repo, "show", f"{rev}:{path}")
        except lib.ExamError:
            return ""
    return {p: (show(task["parent"], p), show(task["commit"], p)) for p in task["source_paths"]}


def blocks(path: str, old: str, new: str) -> str:
    """One SEARCH/REPLACE block spanning every changed line, widened until it is unique."""
    a, b = old.splitlines(), new.splitlines()
    top = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    end = 0
    while end < min(len(a), len(b)) - top and a[-1 - end] == b[-1 - end]:
        end += 1
    while True:
        top, end = max(0, top - 3), max(0, end - 3)
        search = "\n".join(a[top:len(a) - end])
        if old.count(search) == 1 or (top == 0 and end == 0):
            break
    return f"{path}\n<<<<<<< SEARCH\n{search}\n=======\n" + "\n".join(b[top:len(b) - end]) + "\n>>>>>>> REPLACE\n"


def scripted(task: dict, files: dict[str, tuple[str, str]]):
    def post(url: str, key: str, body: dict, timeout: float = 0) -> dict:
        text = "\n".join(str(m.get("content") or "") for m in body["messages"])
        system = str(body["messages"][0].get("content") or "")
        if "approved" in system or "eviewer" in system:
            reply = json.dumps({"approved": True, "feedback": "correct", "concerns": []})
        elif "SEARCH" in system:
            reply = "\n".join(blocks(p, a, b) for p, (a, b) in files.items())
        elif "new_content" in system:
            reply = json.dumps({"changes": [{"file_path": p, "new_content": b, "description": "fix"}
                                            for p, (_, b) in files.items()]})
        elif "target_files" in text and "step-by-step plan" not in system:
            reply = json.dumps({"task_type": "fix_bug", "description": f"Fix the failing test {task['f2p'][0]}",
                                "target_files": list(files), "evidence": f"{task['f2p'][0]} fails",
                                "priority": "high"})
        else:
            reply = "1. Change " + ", ".join(files) + " so that the failing test passes."
        return {"id": "x", "object": "chat.completion", "created": 0, "model": "scripted", "provider": "scripted",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": reply}}],
                "usage": {"prompt_tokens": len(json.dumps(body)) // 4, "completion_tokens": len(reply) // 4,
                          "total_tokens": 0, "cost": 0}}
    return post


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tasks", type=int, default=3)
    ap.add_argument("--task", action="append", default=[])
    ap.add_argument("--version", action="append", default=[])
    args = ap.parse_args()
    projects = lib.projects()
    pool = [t for t in lib.load_tasks() if t["id"] in args.task or (
        not args.task and t["source_lines"] <= 30 and t["seconds"] < 10)]
    tasks = pool if args.task else race.draw(pool, "oracle", args.tasks, 1)
    versions = {m: {"commit": s, "tree": arms.export(s)[1]} for m, s in arms.load()["monthly"].items()}
    main_sha = arms.main_ref()
    versions["main"] = {"commit": main_sha, "tree": arms.export(main_sha)[1]}
    bad = 0
    for v, spec in race.unique(versions).items():
        if args.version and v not in args.version:
            continue
        for t in tasks:
            cfg = projects[t["project"]]
            row = runner.run_arm(t, cfg, arms.export(spec["commit"])[0], model="scripted", requests=20, key="",
                                 price=gateway.Price(0, 0), source="oracle", post=scripted(t, fixed_files(t, cfg)),
                                 log_dir=race.LOGS / "oracle" / v)
            bad += not row["resolved"]
            print(f"{'solved' if row['resolved'] else 'MISSED'}  {v:<8} {t['id']:<44} {row['cycle']:<9} "
                  f"{row['requests']} requests, {row['prompt_tokens']:,} tokens in  {row.get('invalid', '')}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
