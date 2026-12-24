#!/usr/bin/env python3
"""Hunt two-write known-write-number WOM codes with search/wom2. Logs every attempt.
usage: hunt2.py <wom2 binary> <total seconds> <n:q[,q...]> ...   e.g. hunt2.py ./wom2 600 7:4,8 8:8"""
import json, os, random, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "check")]
from baseline import best, cap, rate_record, row_beaten, TABLE
from check_wom import check

LOG = os.path.join(HERE, "log/attempts.tsv")
CAND = os.path.join(HERE, "candidates")


def save(n, m1, q, cert, method):
    """Keep a certificate only if the checker passes it and it beats the table and our own best."""
    base = best(n, q)
    if m1 <= base:
        return False
    path = os.path.join(CAND, f"wom2_n{n}_q{q}.json")
    if os.path.exists(path) and json.load(open(path))["sizes"][0] >= m1:
        return False
    ok, why = check(cert)
    if not ok:
        raise SystemExit(f"CHECKER REJECTED {n} {m1} {q}: {why}")
    cert.update(beats=dict(table="Dobbelaere, two-write WOM codes, known write number", previous_M1=base,
                           printed_rows_dominated=row_beaten(n, m1, q),
                           upper_bound_M1=cap(n, q), optimal=m1 == cap(n, q), **rate_record(n, m1, q),
                           source=TABLE["source"] + "WOM2_catalogue.html",
                           source_commit=TABLE["commit"], table_last_changed="2017-07-21"),
                found=time.strftime("%Y-%m-%d"), method=method, checked_by="hunt/check/check_wom.py")
    json.dump(cert, open(path, "w"))
    return True


def log(*row):
    with open(LOG, "a") as f:
        f.write("\t".join(map(str, row)) + "\n")


def main():
    binary, total = sys.argv[1], float(sys.argv[2])
    targets = [(int(a.split(":")[0]), int(q)) for a in sys.argv[3:] for q in a.split(":")[1].split(",")]
    end = time.time() + total
    seen, k = {}, 0
    while time.time() < end:
        n, q = targets[k % len(targets)]
        rnd = k // len(targets)
        k += 1
        if seen.get((n, q), 0) >= cap(n, q):          # nothing left to gain
            if all(seen.get(t, 0) >= cap(*t) for t in targets):
                break
            continue
        seed = random.getrandbits(31)
        secs = min(60, 3 * 2 ** min(rnd, 4)) * (1 if n < 9 else 2)
        sat, t0, t1 = random.choice([2, 2.5, 3, 3.5]), random.choice([1, .7, .5]), random.choice([.1, .2, .3])
        out = subprocess.run([binary, *map(str, (n, q, seed, secs, t0, t1, cap(n, q), sat))], capture_output=True, text=True).stdout.split("\n")
        m1 = int(out[0].split()[1])
        colour = [int(x) for x in out[1].split()]
        base = best(n, q)
        log(time.strftime("%FT%TZ", time.gmtime()), "wom2", n, q, m1, base, "BEATS" if m1 > base else "equal" if m1 == base else "below", f"seed={seed} s={secs} T={t0}-{t1} sat={sat}")
        if m1 > base:
            table2 = [[w for w, c in enumerate(colour) if c == i] for i in range(q)]
            sets = [set(t) for t in table2]
            good = [x for x in range(2 ** n) if all(any(x & w == x for w in s) for s in sets)]
            save(n, len(good), q, dict(kind="known", n=n, sizes=[len(good), q], writes=[[[x] for x in good], table2]), "annealing on an arbitrary second-write table (search/wom2.c)")
        if m1 > seen.get((n, q), 0):
            seen[n, q] = m1
            print(f"<{m1},{q}>/{n} table {base}", "BEATS" if m1 > base else "", flush=True)


if __name__ == "__main__":
    main()
