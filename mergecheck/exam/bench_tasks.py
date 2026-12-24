"""Run the check over this repository's known-good fixes (bench/tasks) and known-bad changes.

For held-out tasks only the answer and the finding codes are printed or kept, never the
examples: their fixes must stay unread."""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mergecheck"))
from mergecheck.check import run_check  # noqa: E402

BAD = {"#756": "b98e2c50", "#533": "49cc3652", "#503": "8367eacc", "#527": "fcca3fdc",
       "#715 _shorten": "50cdf511", "#748 _shorten": "c695d7eb", "#752 _shorten": "36053c90"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--python", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    jobs = [("bad", name, sha + "^1", sha, "") for name, sha in BAD.items()]
    for path in sorted((ROOT / "bench" / "tasks").glob("*/task.json")):
        t = json.loads(path.read_text())
        jobs.append(("good", t["id"], t["parent"], t["commit"], t["split"]))
    jobs = [j for j in jobs if not a.only or any(o in j[1] for o in a.only)]

    def one(job):
        label, name, base, head, split = job
        path = a.out / (name.replace(" ", "").replace("#", "pr") + ".json")
        if path.exists():
            return job, json.loads(path.read_text())
        r = run_check(ROOT, base, head, python=a.python, seconds=240).as_dict()
        row = {k: r[k] for k in ("answer", "block", "counts", "seconds")}
        row["codes"] = [f"{f['code']}({f['weight']})" for f in r["findings"]]
        if split != "heldout":
            row["report"] = r
        row["counts"].pop("log", None)
        path.write_text(json.dumps(row, indent=1))
        return job, row

    tally = {"bad": [0, 0], "good": [0, 0]}
    with ThreadPoolExecutor(a.workers) as pool:
        for (label, name, _, _, split), row in pool.map(one, jobs):
            tally[label][0] += 1
            tally[label][1] += row["block"]
            print(f"{label:4s} {split:8s} {name:22s} {'BLOCK' if row['block'] else 'pass ':5s} {row['answer']:17s} {row['codes']} {row['seconds']:.0f}s", flush=True)
    print(f"bad changes stopped: {tally['bad'][1]} of {tally['bad'][0]}; good fixes stopped: {tally['good'][1]} of {tally['good'][0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
