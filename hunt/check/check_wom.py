#!/usr/bin/env python3
"""Exact, independent checker for write-once-memory (WOM) codes. Standard library only.

It shares no code with the search programs and uses plain sets and backward induction.

A t-write <M1,...,Mt>/n code stores one of M_i symbols at write i in n bits that
can only go 0 -> 1. Two kinds, as in Bert Dobbelaere's tables:
  known    the reader knows how many writes have happened: one symbol table per write
  unknown  the reader does not know: one single symbol table shared by all writes

Certificate (JSON): {"kind": "known"|"unknown", "n": n, "sizes": [M1,...,Mt], ...}
  known:    "writes": [table_1, ..., table_t]  each table: list of M_i lists of n-bit integers
  unknown:  "map": list of 2^n symbols; write i uses symbols 0..M_i-1; -1 = unused word
  linear:   "matrix": [col_1..col_n], "r": r   (2 writes, known, M2 = 2^r)
  labelled: "columns": [col_1..col_n], "k": k, "labels": [2^k symbols]   (2 writes, known)
            second-write symbol of a word = labels[xor of the columns at its 1-bits]
"""
import json
import sys


def usable(table, following, n):
    """Words of `table` from which every symbol of the next write can still be reached.

    following: list of sets (usable words per symbol of the next write), or None at the end."""
    out = []
    for words in table:
        keep = set()
        for w in words:
            if following is None or all(any(w & v == w for v in nxt) for nxt in following):
                keep.add(w)
        out.append(keep)
    return out


def check_tables(tables, n):
    for t, table in enumerate(tables, 1):
        seen = set()
        for words in table:
            for w in words:
                if not (isinstance(w, int) and 0 <= w < 2 ** n):
                    return False, f"write {t}: word {w} is not an {n}-bit word"
                if w in seen:
                    return False, f"write {t}: word {w} has two meanings"
                seen.add(w)
    following = None
    for t in range(len(tables), 0, -1):
        following = usable(tables[t - 1], following, n)
        if any(not s for s in following):
            return False, f"write {t}: a symbol has no usable word"
    return True, "ok"      # every word contains the blank word 0, so write 1 is always possible


def linear_count(cols, r):
    """Number of first-write words x whose ZERO positions carry columns spanning F_2^r."""
    n = len(cols)
    total = 0
    stack = [(0, ())]
    while stack:                       # include/exclude each column, keep a reduced basis
        i, basis = stack.pop()
        if len(basis) == r:
            total += 2 ** (n - i)
            continue
        if len(basis) + n - i < r:
            continue
        v = cols[i]
        for b in basis:
            v = min(v, v ^ b)
        stack.append((i + 1, basis))
        stack.append((i + 1, tuple(sorted(basis + (v,), reverse=True)) if v else basis))
    return total


def labelled_count(cols, k, labels, q):
    """Number of first-write words from which every symbol 0..q-1 can still be written.

    For a word x keep the set (a 2^k-bit mask) of label positions reachable by words containing
    x. Bit i already 1 moves the whole set by column i; bit i still 0 allows both."""
    def moved(mask, c):
        return sum(1 << (p ^ c) for p in range(2 ** k) if mask >> p & 1)
    states = {1: 1}
    for c in cols:
        nxt = {}
        for mask, count in states.items():
            one = moved(mask, c)
            for m in (one, mask | one):
                nxt[m] = nxt.get(m, 0) + count
        states = nxt
    wanted = set(range(q))
    return sum(count for mask, count in states.items()
               if wanted <= {labels[p] for p in range(2 ** k) if mask >> p & 1})


def check(cert):
    n, sizes = cert["n"], list(cert["sizes"])
    if "labels" in cert:
        cols, k, labels = cert["columns"], cert["k"], cert["labels"]
        if len(cols) != n or len(labels) != 2 ** k or any(not 0 <= c < 2 ** k for c in cols) or len(sizes) != 2:
            return False, "bad labelled code"
        got = labelled_count(cols, k, labels, sizes[1])
        return got >= sizes[0], f"labels give <{got},{sizes[1]}>/{n}"
    if "matrix" in cert:
        cols, r = cert["matrix"], cert["r"]
        if len(cols) != n or any(not 0 <= c < 2 ** r for c in cols) or sizes[1:] != [2 ** r]:
            return False, "bad matrix"
        got = linear_count(cols, r)
        return got >= sizes[0], f"matrix gives <{got},{2 ** r}>/{n}"
    if cert["kind"] == "unknown":
        m = cert["map"]
        if len(m) != 2 ** n:
            return False, "map has the wrong length"
        tables = [[[w for w, s in enumerate(m) if s == k] for k in range(size)] for size in sizes]
    else:
        tables = cert["writes"]
        if [len(t) for t in tables] != sizes:
            return False, "sizes do not match the tables"
    return check_tables(tables, n)


if __name__ == "__main__":
    bad = 0
    for path in sys.argv[1:]:
        c = json.load(open(path))
        ok, why = check(c)
        bad += not ok
        print("PASS" if ok else "FAIL", c["kind"], "<" + ",".join(map(str, c["sizes"])) + f">/{c['n']}", why, path)
    sys.exit(bool(bad))
