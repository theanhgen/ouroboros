#!/usr/bin/env python3
"""Hunt structured two-write codes (labelled quotient) with search/womk. Logs every attempt.
usage: huntk.py <womk binary> <total seconds> <seconds per run> <nlo-nhi> <q,q,...> [k,k,...]"""
import os, random, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "check")]
from baseline import best
from hunt2 import log, save

binary, total, per = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
lo, hi = map(int, sys.argv[4].split("-"))
qs = [int(x) for x in sys.argv[5].split(",")]
ks = [int(x) for x in sys.argv[6].split(",")] if len(sys.argv) > 6 else [4, 5, 6]
end, seen = time.time() + total, {}
while time.time() < end:
    for n in range(lo, hi + 1):
        for q in qs:
            k = random.choice([x for x in ks if 2 ** x >= q])
            if time.time() > end:
                break
            seed, t0 = random.getrandbits(31), random.choice([.03, .01, .003])
            t1, sat = t0 / random.choice([10, 30]), random.choice([1.5, 2.5, 4])
            out = subprocess.run([binary, *map(str, (n, k, q, seed, per, t0, t1, sat))], capture_output=True, text=True).stdout.split("\n")
            m1, base = int(out[0].split()[1]), best(n, q)
            log(time.strftime("%FT%TZ", time.gmtime()), "womk", n, q, m1, base, "BEATS" if m1 > base else "equal" if m1 == base else "below", f"k={k} seed={seed} s={per} tau={t0}-{t1:g} sat={sat}")
            save(n, m1, q, dict(kind="known", n=n, sizes=[m1, q], k=k, columns=[int(x) for x in out[1].split()], labels=[int(x) for x in out[2].split()]), "annealing on f(Ly), L binary k x n, f arbitrary (search/womk.c)")
            if m1 > seen.get((n, q), 0):
                seen[n, q] = m1
                print(f"<{m1},{q}>/{n} k={k} table {base}", "BEATS" if m1 > base else "", flush=True)
