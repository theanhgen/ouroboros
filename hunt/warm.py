#!/usr/bin/env python3
"""Start from a published unknown-write-number code and push M2 up (or M1 up) under the known-write
rule, where first-write words need not carry their own symbol in the second table.
usage: warm.py <wom2 binary> <total seconds> <seconds per run> <published file>:<n>:<M1>:<M2> ..."""
import os, random, re, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "check")]
from baseline import best, cap
from hunt2 import log, save

binary, total, per = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
state = []
for spec in sys.argv[4:]:
    path, n, m1, m2 = spec.rsplit(":", 3)
    text = re.sub(r"^#.*$", "", open(path).read(), flags=re.M)
    colours = [int(x) for x in re.findall(r"\d+", text)]
    assert len(colours) == 2 ** int(n)
    state.append(dict(n=int(n), want=int(m1), q=int(m2) + 1, start=colours, first=(int(m1), int(m2)), fails=0))
end = time.time() + total
while time.time() < end and state:
    for st in state:
        if time.time() > end:
            break
        n, q = st["n"], st["q"]
        seed, t0, sat = random.getrandbits(31), random.choice([.05, .1, .15, .2]), random.choice([1.5, 3, 6])
        t1 = t0 / random.choice([2, 4])
        with tempfile.NamedTemporaryFile("w") as f:
            f.write(" ".join(map(str, st["start"]))); f.flush()
            out = subprocess.run([binary, *map(str, (n, q, seed, per, t0, t1, cap(n, q), sat)), f.name], capture_output=True, text=True).stdout.split("\n")
        m1, colour, base = int(out[0].split()[1]), [int(x) for x in out[1].split()], best(n, q)
        log(time.strftime("%FT%TZ", time.gmtime()), "warm", n, q, m1, base, "BEATS" if m1 > base else "equal" if m1 == base else "below", f"from={st['first']} seed={seed} s={per} T={t0}-{t1:g} sat={sat}")
        if m1 > base:
            table2 = [[w for w, c in enumerate(colour) if c == i] for i in range(q)]
            sets = [set(t) for t in table2]
            good = [x for x in range(2 ** n) if all(any(x & w == x for w in s) for s in sets)]
            save(n, len(good), q, dict(kind="known", n=n, sizes=[len(good), q], writes=[[[x] for x in good], table2]), f"annealing from Dobbelaere's published <{st['first'][0]},{st['first'][1]}>/{n} table (search/wom2.c)")
        print(f"<{m1},{q}>/{n} want {st['want']} table {base}", "BEATS" if m1 > base else "", flush=True)
        if m1 >= st["want"]:
            st.update(q=q + 1, start=colour)
