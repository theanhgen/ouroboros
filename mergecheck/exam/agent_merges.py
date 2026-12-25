"""The newest merged bug fixes the agent wrote itself: how many would the check have stopped, and why?

They carry no labels, so this shows how loud the check is on real agent work, not how right it is."""
import collections
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mergecheck"))
from mergecheck.check import run_check  # noqa: E402

KNOWN = ("(#756)", "(#533)", "(#503)", "(#527)", "(#715)", "(#748)", "(#752)")


def main(python: str, count: int) -> None:
    log = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H %s", "978440c3"], capture_output=True, text=True).stdout
    rows = [l.split(" ", 1) for l in log.splitlines() if "ouroboros: fix_bug" in l and not l.rstrip().endswith(KNOWN)][:count]
    tally = collections.Counter()
    for sha, title in rows:
        r = run_check(ROOT, sha + "^1", sha, python=python, seconds=200)
        tally["stopped" if r.block else r.answer] += 1
        print(title.rsplit("(", 1)[-1][:-1], "STOP" if r.block else "pass", r.answer, json.dumps([f"{f.code}({f.weight})" for f in r.findings]), flush=True)
    print(dict(tally))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
