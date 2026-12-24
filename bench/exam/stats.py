#!/usr/bin/env python3
"""The race's arithmetic: the paired test, the verdict and the power calculation.

  python bench/exam/stats.py        # prints the power table quoted in PREREGISTRATION.md
"""

from __future__ import annotations

import math
import random
from functools import lru_cache

ALPHA = 0.05        # one-sided, for "yes"
MATTERS = 0.05      # smallest lead worth calling improvement: 5 points
BOOTSTRAP = 10_000


def sign_p(wins: int, losses: int) -> float:
    """Exact one-sided McNemar: P(at least this many wins | a changed result is a coin toss)."""
    n = wins + losses
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / 2 ** n if n else 1.0


def lead_interval(pairs: list[dict], seed: int = 20261224) -> tuple[float, float]:
    """90% interval for the lead (so each side is a 5% bound), resampling whole projects.

    Bugs of one project are alike, so projects are the unit that was sampled.
    """
    groups: dict[str, list[int]] = {}
    for p in pairs:
        groups.setdefault(p["project"], []).append(int(p["a"]) - int(p["b"]))
    keys, rng, leads = sorted(groups), random.Random(seed), []
    for _ in range(BOOTSTRAP):
        total = n = 0
        for _ in keys:
            g = groups[keys[rng.randrange(len(keys))]]
            total += sum(g)
            n += len(g)
        leads.append(total / n)
    leads.sort()
    return leads[int(0.05 * BOOTSTRAP)], leads[int(0.95 * BOOTSTRAP) - 1]


def verdict(pairs: list[dict], planned: int, matters: float = MATTERS) -> dict:
    """pairs: [{"project", "a": arm resolved it, "b": twin resolved it}].

    yes         p <= ALPHA: the arm solves more than the twin;
    no          not yes, and the interval excludes a lead of `matters`;
    can't tell  neither, or fewer than 80% of the planned bugs were scored.
    """
    wins = sum(p["a"] and not p["b"] for p in pairs)
    losses = sum(p["b"] and not p["a"] for p in pairs)
    out = {"n": len(pairs), "planned": planned, "wins": wins, "losses": losses}
    if not pairs:
        return {**out, "answer": "can't tell", "why": "no exam has run"}
    lo, hi = lead_interval(pairs)
    p = sign_p(wins, losses)
    out.update(lead=(wins - losses) / len(pairs), low=lo, high=hi, p=p)
    if len(pairs) < 0.8 * planned:
        return {**out, "answer": "can't tell", "why": f"only {len(pairs)} of {planned} planned bugs were scored"}
    if p <= ALPHA:
        return {**out, "answer": "yes", "why": f"p = {p:.3f}"}
    if hi < matters:
        return {**out, "answer": "no", "why": f"a lead of {matters:.0%} or more is ruled out"}
    return {**out, "answer": "can't tell", "why": "the difference is within what chance produces"}


@lru_cache(None)
def _critical(n: int) -> int:
    """Fewest wins out of n changed results that give p <= ALPHA (n + 1 if none do)."""
    tail, c = 0.0, n + 1
    for k in range(n, -1, -1):
        tail += math.comb(n, k) / 2 ** n
        if tail > ALPHA:
            break
        c = k
    return c


def power(n: int, lead: float, changed: float) -> float:
    """P(yes) with n bugs, a true lead, and `changed` = share of bugs only one side solves."""
    if lead > changed:
        raise ValueError("the lead cannot exceed the share of changed results")
    win = (1 + lead / changed) / 2

    def pmf(k: int, m: int, p: float) -> float:
        if p in (0.0, 1.0):
            return float(k == m * p)
        return math.exp(math.lgamma(m + 1) - math.lgamma(k + 1) - math.lgamma(m - k + 1)
                        + k * math.log(p) + (m - k) * math.log1p(-p))

    total = 0.0
    for d in range(n + 1):
        weight = pmf(d, n, changed)
        if weight > 1e-9:
            total += weight * sum(pmf(k, d, win) for k in range(_critical(d), d + 1))
    return total


def bugs_per_week(changed: float, weeks: int, options: tuple[int, ...] = (75, 100, 125, 150)) -> int:
    """Fewest bugs a week that give an 80% chance of seeing a lead of MATTERS."""
    changed = max(changed, MATTERS + 0.01)
    return next((n for n in options if power(n * weeks, MATTERS, changed) >= 0.8), options[-1])


def main() -> int:
    print("chance of a yes, by true average lead and by how many bugs only one side solves")
    for weekly in (40, 60, 75, 100):
        n = weekly * 8
        print(f"{weekly} bugs a week, {n} in all")
        for changed in (0.10, 0.15, 0.20, 0.25):
            print(f"  {changed:.0%} changed: " + "  ".join(
                f"+{lead:.0%}: {power(n, lead, changed):.0%}" for lead in (0.0, 0.03, 0.04, 0.05, 0.07)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
