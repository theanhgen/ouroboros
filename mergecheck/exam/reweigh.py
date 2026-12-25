"""Apply the current rules to the evidence kept from tune runs, without running any project again."""
import collections
import gzip
import json
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mergecheck.check import weigh  # noqa: E402


def main(folder: Path) -> None:
    tally = collections.Counter()
    for path in sorted(folder.glob("*.pickle.gz")):
        case = json.loads(path.with_name(path.name.replace(".pickle.gz", ".json")).read_text())
        with gzip.open(path) as fh:
            ev = pickle.load(fh)
        r = weigh(ev)
        if not r.counts["tests passing on the old code"]:
            tally[case["label"], "not run"] += 1
            continue
        tally[case["label"], "blocked" if r.block else "passed"] += 1
        for f in r.findings:
            tally["~" + f.code + ":" + f.weight, case["label"]] += 1
        print(case["label"], case["project"], case["sha"][:9], r.kind, "BLOCK" if r.block else "", r.answer, [f.code + ("!" if f.weight == "strong" else "") for f in r.findings], r.title[:70])
    for k in sorted(tally):
        print(*k, tally[k])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
