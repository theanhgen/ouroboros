"""Choose the exam's cases once, before any is run on the final check, and write them down.

At most MAX_EACH undone/regression cases per project, so one busy project cannot decide the score."""
import json
import random
import sys
from pathlib import Path

from split import PROJECTS, half

MAX_EACH, BAD, KEPT = 5, 60, 90


def choose(folder: Path) -> list:
    out = []
    for side in ("tune", "sealed"):
        rng = random.Random("mergecheck-" + side)
        bad, kept = [], []
        for p in PROJECTS:
            path = folder / (p.replace("/", "_").lower() + ".json")
            if half(p) != side or not path.exists():
                continue
            cases = json.loads(path.read_text())["cases"]
            mine = [c for c in cases if c["label"] != "kept"][:MAX_EACH]
            bad += [(p, c) for c in mine]
            kept += [(p, c) for c in cases if c["label"] == "kept"][:max(2, round(1.5 * len(mine)))]
        rng.shuffle(bad)
        rng.shuffle(kept)
        out += [{"half": side, "project": p, **c} for p, c in bad[:BAD] + kept[:KEPT]]
    return out


if __name__ == "__main__":
    rows = choose(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text("".join(json.dumps(r) + "\n" for r in rows))
    for side in ("tune", "sealed"):
        n = {k: sum(r["half"] == side and r["label"] == k for r in rows) for k in ("undone", "regression", "kept")}
        print(side, n, "from", len({r["project"] for r in rows if r["half"] == side}), "projects")
