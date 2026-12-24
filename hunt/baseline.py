"""Best value the published table supports for two-write, known-write-number codes.

best(n, q) = largest M1 with a <M1, >=q>/n code, taking EVERY listed two-write entry (known or
unknown write number), every side-by-side product of them, and unused bits. So a code only
counts as beating the table if it beats everything the table implies, not just one row."""
import json, os
HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = json.load(open(os.path.join(HERE, "data/wom_table.json")))


def pareto(points):
    out, top = [], -1
    for m2, m1 in sorted(points, reverse=True):
        if m1 > top:
            out.append((m2, m1)); top = m1
    return out


def build(nmax=40):
    front = {0: [(1, 1)], 1: [(2, 1), (1, 2)]}
    listed = {}
    for e in TABLE["entries"]:
        if len(e["sizes"]) == 2:
            listed.setdefault(e["n"], set()).add((e["sizes"][1], e["sizes"][0]))
    for n in range(2, nmax + 1):
        pts = set(listed.get(n, ()))
        for a in range(1, n // 2 + 1):
            pts |= {(p * r, q * s) for p, q in front[a] for r, s in front[n - a]}
        front[n] = pareto(pts)
    return front, listed


FRONT, LISTED = build()


def best(n, q):
    return max((m1 for m2, m1 in FRONT[n] if m2 >= q), default=0)


def row_beaten(n, m1, q):
    """Printed rows (M1',M2') of that length that <m1,q> dominates strictly."""
    return sorted((a, b) for b, a in LISTED.get(n, ()) if m1 >= a and q >= b and (m1, q) != (a, b))


if __name__ == "__main__":
    bad = [(n, m1, m2) for n in LISTED for m2, m1 in FRONT[n] if (m2, m1) not in LISTED[n] and m1 > 1 and m2 > 1]
    print("closure points missing from the printed table:", len(bad), bad[:12])
