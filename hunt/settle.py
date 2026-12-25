#!/usr/bin/env python3
"""Re-check every candidate with the exact checker, against a given clone of the table, and write its status.
usage: settle.py <fresh clone of bertdobbelaere.github.io>   Drops nothing; prints a summary table.
'searched' rows are codes the author found directly; 'derived' rows he filled in by combining shorter codes;
'stricter rule' rows are listed in the known-write table but also work when the write number is unknown, which ours do not claim."""
import glob, json, math, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "check")]
from check_wom import check
clone = sys.argv[1]
git = lambda *a: subprocess.run(["git", "-C", clone, *a], capture_output=True, text=True).stdout.strip()
head, day = git("log", "-1", "--format=%H"), git("log", "-1", "--format=%cs")
data = json.load(open(os.path.join(HERE, "data/wom_table.json")))
if data["commit"].split()[0] != head:
    sys.exit("run check/import_table.py on this clone first")
from baseline import best, cap, rate_record, row_beaten
stricter = {(e["n"], *e["sizes"]) for e in data["entries"] if "individual finds, unknown" in e["section"]}
searched = {(e["n"], *e["sizes"]) for e in data["entries"] if "individual finds" in e["section"] or "-write codes" in e["section"]}
import huntt

print("code\ttable value\tupper bound\tprinted rows it strictly beats\tnote")
for path in sorted(glob.glob(os.path.join(HERE, "candidates/*.json")), key=lambda s: [int(x) for x in re.findall(r"\d+", os.path.basename(s))]):
    c = json.load(open(path)); n, sizes = c["n"], c["sizes"]
    ok, why = check(c)
    if len(sizes) == 2:
        m1, q = sizes; base = best(n, q); beats = m1 > base; rate = rate_record(n, m1, q)
        rows, bound = row_beaten(n, m1, q), cap(n, q)
        optimal = m1 == bound
        note = ("best sum rate for this length " if rate["beats_sum_rate"] else "") + ("cannot be improved" if optimal else "")
    else:
        base = huntt.table_product(n, len(sizes)); beats = math.prod(sizes) > base; bound = ""; optimal = False
        rows = [r for r in huntt.rows.get((n, len(sizes)), []) if all(a >= b for a, b in zip(sizes, r)) and sizes != r]
        note = f"product {math.prod(sizes)}: best sum rate for this length and {len(sizes)} writes"
    kinds = ["stricter rule" if (n, *r) in stricter else "searched" if (n, *r) in searched else "derived" for r in rows]
    c["beats"]["printed_rows_dominated"] = [dict(row=list(r), kind=k) for r, k in zip(rows, kinds)]
    c["status"] = dict(exact_checker="pass" if ok else "FAIL: " + why,
                       against_table=("beats" if beats else "DOES NOT BEAT") + f" the live table (value {base}), commit {head[:10]} read 2026-12-25; WOM pages last changed in content 2017-07-21",
                       proven_optimal=optimal,
                       against_later_papers="UNCONFIRMED: no later value found by web search, but the length table in Chee, Kiah, Vardy, Yaakobi (IEEE Trans. Inf. Theory 66(5), 2020) could not be opened from the build session",
                       submitted=False)
    json.dump(c, open(path, "w"))
    print(f"<{','.join(map(str, sizes))}>/{n}\t{base}\t{bound}\t{' '.join('<' + ','.join(map(str, r)) + '>' + ("" if k == "searched" else f" ({k})") for r, k in zip(rows, kinds)) or '-'}\t{note}{'' if ok and beats else ' **PROBLEM**'}")
