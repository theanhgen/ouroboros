#!/usr/bin/env python3
"""The versions of Ouroboros that sit the exam.

  python bench/exam/arms.py                 # list them
  python bench/exam/arms.py --freeze        # start the race: pin main as the twin (once)
  python bench/exam/arms.py --replay        # show what the agent-only arm contains now

Three arms race from one starting commit:

  twin    the starting commit, for ever;
  agent   the twin plus only the changes Ouroboros made to itself since;
  main    everything merged since, by the agent and by people.

agent minus twin is what self-improvement is worth. main minus agent is what
people added. The agent arm is rebuilt from main's history: every squash merge
titled "ouroboros: <type> - ..." is replayed onto the twin in order, src/ouroboros
only. One that no longer applies without the human changes around it is left
out, and listed.

One version per month since February 2026 (the last commit on main of each
month) sits the calibration exam.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import examlib as lib  # noqa: E402

ARMS = lib.HERE / "arms.json"
OUROBOROS = lib.HERE.parent.parent
SRC = "src/ouroboros"
AGENT_COMMIT = re.compile(r"^ouroboros: \w+ - ")


def load() -> dict:
    return json.loads(ARMS.read_text())


def git(*args: str) -> str:
    return lib.git(OUROBOROS, *args)


def main_ref() -> str:
    """The merged history, not whatever branch this checkout is on."""
    for ref in ("origin/main", "main"):
        try:
            return git("rev-parse", "--verify", "-q", ref).strip()
        except lib.ExamError:
            continue
    raise lib.ExamError("no main branch here")


def export(sha: str) -> tuple[Path, str]:
    """(src directory, tree id) of the agent at sha: its package only, no history."""
    tree = git("rev-parse", f"{sha}:{SRC}").strip()
    dest = lib.CACHE / "arms" / tree
    if not dest.exists():
        tmp = Path(tempfile.mkdtemp(prefix="arm-", dir=lib.scratch()))
        data = lib.git(OUROBOROS, "archive", sha, SRC, text=False)
        subprocess.run(["tar", "-x", "-C", str(tmp)], input=data, check=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        (tmp / "src").rename(dest)
        shutil.rmtree(tmp)
    return dest, tree


def changes(start: str, end: str) -> list[dict]:
    """Commits on main after start that touch the agent's code, oldest first, each with who made it."""
    out = git("log", "--first-parent", "--reverse", "--format=%H%x1f%cs%x1f%s", f"{start}..{end}", "--", SRC)
    rows = [ln.split("\x1f") for ln in out.splitlines()]
    return [{"commit": h, "date": d, "subject": s[:140], "by": "agent" if AGENT_COMMIT.match(s) else "people"}
            for h, d, s in rows]


def replay(start: str, end: str) -> tuple[Path, str, list[dict]]:
    """The agent-only arm: (src directory, tree id, every change with what became of it)."""
    rows = changes(start, end)
    tmp = Path(tempfile.mkdtemp(prefix="replay-", dir=lib.scratch()))
    wt = tmp / "wt"
    git("worktree", "add", "-q", "--detach", str(wt), start)
    try:
        for row in rows:
            if row["by"] != "agent":
                row["arm"] = "main only"
                continue
            diff = lib.git(OUROBOROS, "diff", "--binary", f"{row['commit']}^1", row["commit"], "--", SRC, text=False)
            p = subprocess.run(["git", "apply", "--index", "--3way", "-"], cwd=wt, input=diff, capture_output=True)
            ok = p.returncode == 0 and all(
                _compiles(wt / f) for f in lib.git(wt, "diff", "--cached", "--name-only").split())
            if ok:
                lib.git(wt, "-c", "user.name=exam", "-c", "user.email=exam@localhost", "commit", "-q",
                        "--no-verify", "--allow-empty", "-m", row["subject"])
            else:
                lib.git(wt, "reset", "-q", "--hard")
            row["arm"] = "agent and main" if ok else "main only: does not apply without the human changes"
        tree = lib.git(wt, "rev-parse", f"HEAD:{SRC}").strip()
        dest = lib.CACHE / "arms" / tree
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(wt / "src", dest)
        return dest, tree, rows
    finally:
        subprocess.run(["git", "-C", str(OUROBOROS), "worktree", "remove", "--force", str(wt)], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


def _compiles(path: Path) -> bool:
    if path.suffix != ".py" or not path.exists():
        return True
    try:
        compile(path.read_bytes(), str(path), "exec")
        return True
    except (SyntaxError, ValueError):
        return False


def monthly(first: str = "2026-02") -> dict[str, str]:
    """The last commit on main of each finished month since `first`."""
    out, (y, m) = {}, map(int, first.split("-"))
    ref = main_ref()
    while (y, m) < tuple(map(int, time.strftime("%Y-%m", time.gmtime()).split("-"))):
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        sha = git("log", "-1", "--first-parent", f"--before={ny}-{nm:02d}-01T00:00:00Z", "--format=%H", ref).strip()
        if sha:
            out[f"{y}-{m:02d}"] = sha
        y, m = ny, nm
    return out


def freeze() -> dict:
    data = load()
    if data.get("race"):
        raise SystemExit(f"the race already started from {data['race']['start'][:12]} on {data['race']['frozen']}; "
                         "restarting would throw its results away (see PREREGISTRATION.md)")
    data["race"] = {"start": main_ref(), "frozen": time.strftime("%Y-%m-%d", time.gmtime())}
    ARMS.write_text(json.dumps(data, indent=2) + "\n")
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--from", dest="start", help="with --replay: another starting commit")
    ap.add_argument("--update-monthly", action="store_true", help="recompute the monthly versions")
    args = ap.parse_args()
    if args.update_monthly:
        data = load() if ARMS.exists() else {"race": None}
        data["monthly"] = monthly()
        ARMS.write_text(json.dumps(data, indent=2) + "\n")
    if args.freeze:
        freeze()
    data = load()
    for month, sha in data["monthly"].items():
        print(f"{month}  {sha[:12]}  {git('log', '-1', '--format=%cs', sha).strip()}  tree {export(sha)[1][:12]}")
    race = data.get("race")
    print(f"race: started from {race['start'][:12]} on {race['frozen']}" if race else "race: not started")
    if args.replay:
        start = args.start or (race or {}).get("start")
        if not start:
            print("nothing to replay before --freeze", file=sys.stderr)
            return 2
        _, tree, rows = replay(git("rev-parse", start).strip(), main_ref())
        for r in rows:
            print(f"  {r['commit'][:10]} {r['date']} {r['by']:<6} {r['arm']:<16} {r['subject'][:80]}")
        kept = sum(r["arm"] == "agent and main" for r in rows)
        print(f"{len(rows)} changes: {sum(r['by'] == 'agent' for r in rows)} by the agent, {kept} replayed; tree {tree[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
