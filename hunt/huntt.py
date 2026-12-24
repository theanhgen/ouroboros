#!/usr/bin/env python3
"""Hunt t-write WOM codes (known write number) with search/womt. Logs every attempt.
usage: huntt.py <womt binary> <total seconds> <seconds per run> <n:t[,t..]> ...
The table prints one or a few rows per (n,t); a code beats it if its product (sum rate) is higher
than every row of that n and t, side-by-side combinations included. Row dominance is recorded too."""
import json, math, os, random, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "check")]
from baseline import TABLE, FRONT
from check_wom import check
from hunt2 import CAND, log

rows = {}
for e in TABLE["entries"]:
    rows.setdefault((e["n"], len(e["sizes"])), []).append(e["sizes"])


def table_product(n, t):
    """Highest M1*...*Mt from printed rows, unused writes/bits, and side-by-side products."""
    memo = {}

    def f(n):
        if n not in memo:
            r = [math.prod(s) for (a, b), v in rows.items() if a == n and b <= t for s in v]
            memo[n] = max(r + [2 if n == 1 else 1] + [f(a) * f(n - a) for a in range(1, n // 2 + 1)])
        return memo[n]
    return f(n)


def main():
    binary, total, per = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    targets = [(int(a.split(":")[0]), int(t)) for a in sys.argv[4:] for t in a.split(":")[1].split(",")]
    end, seen = time.time() + total, {}
    while time.time() < end:
        for n, t in targets:
            if time.time() > end:
                break
            seed = random.getrandbits(31)
            lines = subprocess.run([binary, str(n), str(t), str(seed), str(per)], capture_output=True, text=True).stdout.strip().split("\n")
            parts = lines[-1].split("|")
            head = parts[0].split()
            prod, sizes, base = int(head[1]), [int(x) for x in head[3:]], table_product(n, t)
            log(time.strftime("%FT%TZ", time.gmtime()), "womt", n, f"t={t}", prod, base, "BEATS" if prod > base else "equal" if prod == base else "below", f"seed={seed} s={per} sizes={sizes}")
            path = os.path.join(CAND, f"womt_n{n}_t{t}.json")
            old = math.prod(json.load(open(path))["sizes"]) if os.path.exists(path) else 0
            if prod > max(base, old):
                writes = [[[int(x)] for x in parts[1].split()]]
                for p, q in zip(parts[2:], sizes[1:]):
                    colour = [int(x) for x in p.split()]
                    writes.append([[w for w, c in enumerate(colour) if c == i] for i in range(q)])
                cert = dict(kind="known", n=n, sizes=sizes, writes=writes)
                ok, why = check(cert)
                if not ok:
                    raise SystemExit(f"CHECKER REJECTED {n} {sizes}: {why}")
                cert.update(beats=dict(table="Dobbelaere, multi-write WOM codes", previous_best_product=base,
                                       previous_sum_rate=round(math.log2(base) / n, 5), new_product=prod, new_sum_rate=round(math.log2(prod) / n, 5),
                                       printed_rows=rows.get((n, t), []), printed_rows_dominated=[r for r in rows.get((n, t), []) if all(a >= b for a, b in zip(sizes, r)) and sizes != r],
                                       source=TABLE["source"] + "MultiWOM.html", source_commit=TABLE["commit"], table_last_changed="2017-05-09"),
                            found=time.strftime("%Y-%m-%d"), method="chained annealing (search/womt.c)", checked_by="hunt/check/check_wom.py")
                json.dump(cert, open(path, "w"))
            if prod > seen.get((n, t), 0):
                seen[n, t] = prod
                print(f"n={n} t={t} {sizes} product {prod} table {base}", "BEATS" if prod > base else "", flush=True)


if __name__ == "__main__":
    main()
