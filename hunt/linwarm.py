#!/usr/bin/env python3
"""Start from the published linear code of a length and look for a higher sum rate near it:
drop up to three symbols (their words are recoloured) and anneal at low temperature.
usage: linwarm.py <wom2 binary> <total seconds> <seconds per run> <n:q> ..."""
import os, random, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "check")]
from baseline import TABLE, best, cap, rate_record
from hunt2 import log, save

binary, total, per = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
targets = [tuple(map(int, a.split(":"))) for a in sys.argv[4:]]
rows = {(e["n"], e["sizes"][1]): e["matrix"] for e in TABLE["entries"] if "matrix" in e and len(e["matrix"]) == e["n"] and "individual finds, known" in e["section"]}
end, top = time.time() + total, {}
while time.time() < end:
    for n, big in targets:
        if time.time() > end:
            break
        colours = [0] * 2 ** n
        for y in range(2 ** n):
            for i, c in enumerate(rows[n, big]):
                if y >> i & 1:
                    colours[y] ^= c
        q = big - random.choice([0, 0, 1, 1, 2, 3])
        seed, t0, sat = random.getrandbits(31), random.choice([.1, .2, .3, .4]), random.choice([1.5, 2.5, 3.5])
        t1 = t0 / random.choice([1.5, 4])
        with tempfile.NamedTemporaryFile("w") as f:
            f.write(" ".join(map(str, colours))); f.flush()
            out = subprocess.run([binary, *map(str, (n, q, seed, per, t0, t1, cap(n, q), sat)), f.name], capture_output=True, text=True).stdout.split("\n")
        m1, colour, base = int(out[0].split()[1]), [int(x) for x in out[1].split()], best(n, q)
        rate = rate_record(n, m1, q)
        log(time.strftime("%FT%TZ", time.gmtime()), "linwarm", n, q, m1, base, "BEATS" if m1 > base else "equal" if m1 == base else "below", f"seed={seed} s={per} T={t0}-{t1:g} sat={sat} product={m1 * q}/{rate['table_best_product']}")
        if m1 > base:
            table2 = [[w for w, c in enumerate(colour) if c == i] for i in range(q)]
            sets = [set(t) for t in table2]
            good = [x for x in range(2 ** n) if all(any(x & w == x for w in s) for s in sets)]
            save(n, len(good), q, dict(kind="known", n=n, sizes=[len(good), q], writes=[[[x] for x in good], table2]), f"annealing from the published linear <{best(n, big)},{big}>/{n} code (search/wom2.c)")
        if m1 * q > top.get(n, 0):
            top[n] = m1 * q
            print(f"<{m1},{q}>/{n} table {base} product {m1 * q}/{rate['table_best_product']}", "RATE RECORD" if rate["beats_sum_rate"] else "", flush=True)
