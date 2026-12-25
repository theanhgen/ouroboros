#!/usr/bin/env python3
"""Exact best M1 over ALL linear two-write codes <M1,2^r>/n (known write number), by enumeration.
usage: linear_optimum.py n r ...   Subsets of columns spanning F_2^r are counted by Moebius
inversion over subspaces: sum over U of mu(U) * 2^(columns inside U)."""
import sys
from itertools import combinations


def subspaces(r):
    found, layer = {frozenset([0])}, {frozenset([0])}
    while layer:
        layer = {frozenset(u | {a ^ v for a in u}) for u in layer for v in range(2 ** r) if v not in u}
        found |= layer
    return found


def best(n, r):
    subs = []
    for u in subspaces(r):
        c = r - len(u).bit_length() + 1
        subs.append((((-1) ** c) * 2 ** (c * (c - 1) // 2), [v for v in u if v]))
    top = (0, None)
    m = 2 ** r - 1
    # every multiset of n nonzero columns (a zero column only doubles the count of a shorter code)
    for zero in range(n - r + 1):
        for bars in combinations(range(n - zero + m - 1), m - 1):
            edge = (-1,) + bars + (n - zero + m - 1,)
            mult = [0] + [edge[i + 1] - edge[i] - 1 for i in range(m)]
            if r > 1 and mult[1] != max(mult):      # up to change of basis
                continue
            t = 2 ** zero * sum(mu * 2 ** sum(mult[v] for v in vs) for mu, vs in subs)
            if t > top[0]:
                top = (t, mult[1:])
    return top


for a, b in zip(sys.argv[1::2], sys.argv[2::2]):
    n, r = int(a), int(b)
    print(f"n={n} M2={2 ** r}: best linear M1 = {best(n, r)[0]}", flush=True)
