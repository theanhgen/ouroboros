#!/usr/bin/env python3
"""Self-test of the checker: brute force against the definition, plus certificates that must fail."""
import itertools, random
from check_wom import check, labelled_count, linear_count
random.seed(7)


def brute(n, colour, q):
    return sum(all(any(y & x == x and colour(y) == s for y in range(2 ** n)) for s in range(q)) for x in range(2 ** n))


def syndrome(cols, y):
    v = 0
    for i, c in enumerate(cols):
        if y >> i & 1:
            v ^= c
    return v


for _ in range(60):
    n, k = random.randint(2, 7), random.randint(1, 4)
    q = random.randint(2, 2 ** k)
    cols, lab = [random.randrange(2 ** k) for _ in range(n)], [random.randrange(q) for _ in range(2 ** k)]
    assert labelled_count(cols, k, lab, q) == brute(n, lambda y: lab[syndrome(cols, y)], q)
    assert linear_count(cols, k) == brute(n, lambda y: syndrome(cols, y), 2 ** k) == labelled_count(cols, k, list(range(2 ** k)), 2 ** k)

# Rivest & Shamir 1982: <4,4>/3
rs = dict(kind="known", n=3, sizes=[4, 4], writes=[[[0], [1], [2], [4]], [[0, 7], [1, 6], [2, 5], [4, 3]]])
assert check(rs)[0]
assert check(dict(kind="unknown", n=3, sizes=[4, 4], map=[0, 1, 2, 3, 3, 2, 1, 0]))[0]
assert not check(dict(kind="unknown", n=3, sizes=[4, 4], map=[0, 1, 2, 3, 3, 1, 2, 0]))[0]
assert not check({**rs, "sizes": [5, 4]})[0]
assert not check({**rs, "writes": [[[0], [1], [2], [3]], rs["writes"][1]]})[0]       # 3 cannot reach 4
assert not check({**rs, "writes": [rs["writes"][0], [[0, 7], [1, 6], [2, 5], [4, 3, 7]]]})[0]  # 7 used twice
assert not check(dict(kind="known", n=4, sizes=[11, 4], matrix=[3, 2, 2, 1], r=2))[0]
assert check(dict(kind="known", n=4, sizes=[10, 4], matrix=[3, 2, 2, 1], r=2))[0]
print("checker self-test passed")
