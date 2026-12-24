"""Best value the published table supports for two-write, known-write-number codes.

best(n, q) = largest M1 with a <M1, >=q>/n code, taking EVERY listed two-write entry (known or
unknown write number), every side-by-side product of them, and unused bits. So a code only
counts as beating the table if it beats everything the table implies, not just one row."""
import json, os
from math import comb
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


def cap(n, q):
    """Upper bound on M1: a first-write word of weight w is contained in only 2^(n-w) words."""
    return sum(comb(n, w) for w in range(n + 1) if 2 ** (n - w) >= q)


def rate_record(n, m1, q):
    """(best M1*M2 in the table for this length, does <m1,q> beat it, same for min(M1,M2))"""
    top = max(a * b for b, a in FRONT[n]); fixed = max(min(a, b) for b, a in FRONT[n])
    return dict(table_best_product=top, beats_sum_rate=m1 * q > top, table_best_fixed=fixed, beats_fixed_rate=min(m1, q) > fixed)


def row_beaten(n, m1, q):
    """Printed rows (M1',M2') of that length that <m1,q> dominates strictly."""
    return sorted((a, b) for b, a in LISTED.get(n, ()) if m1 >= a and q >= b and (m1, q) != (a, b))


if __name__ == "__main__":
    bad = [(n, m1, m2) for n in LISTED for m2, m1 in FRONT[n] if (m2, m1) not in LISTED[n] and m1 > 1 and m2 > 1]
    print("closure points missing from the printed table:", len(bad), bad[:12])
