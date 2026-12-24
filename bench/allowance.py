#!/usr/bin/env python3
"""The paid allowance: what experiments and exams may spend, enforced per request.

  python bench/allowance.py                      # the limits and what has been spent
  python bench/allowance.py --set-daily 3 --set-monthly 60

Nothing is spent until the owner sets both limits: bench/allowance.json ships
with zeros, and bench/ is outside the agent's allowed_modification_paths. The
key is its own (BENCH_PAID_API_KEY), so the live agent's free quota is never
touched.

The cap is hard because it is checked before a request leaves, not after:
paid_gateway.py reserves the most the request can cost (every prompt byte as a token,
plus the full max_tokens) and refuses it if spent + reserved would pass either
limit. The real cost replaces the reservation when the reply arrives. A reply
without a usable cost keeps the whole reservation.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
import uuid
from pathlib import Path

BENCH = Path(__file__).resolve().parent
LIMITS = BENCH / "allowance.json"
# One line per event: time, reservation id, source, dollars (a settlement is the
# correction to its reservation, usually negative). Append-only.
SPEND = Path(os.environ.get("BENCH_SPEND_LEDGER") or BENCH / "results" / "spend.tsv")


class OverAllowance(RuntimeError):
    pass


def limits() -> tuple[float, float]:
    """(daily, monthly) in US dollars. Missing, broken or negative reads as zero."""
    try:
        data = json.loads(LIMITS.read_text())
        daily, monthly = float(data["daily_usd"]), float(data["monthly_usd"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0, 0.0
    ok = daily > 0 and monthly > 0 and daily < 1e6 and monthly < 1e6
    return (daily, monthly) if ok else (0.0, 0.0)


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _sum(lines: list[str], prefix: str) -> float:
    return sum(float(ln.split("\t")[3]) for ln in lines if ln.startswith(prefix))


def spent() -> tuple[float, float]:
    """(today, this month), reservations still open included. UTC, like OpenRouter's days."""
    lines = SPEND.read_text().splitlines() if SPEND.exists() else []
    day = _today()
    return _sum(lines, day), _sum(lines, day[:7])


def left() -> float:
    (daily, monthly), (day, month) = limits(), spent()
    return max(0.0, min(daily - day, monthly - month))


def _line(when: str, rid: str, source: str, usd: float) -> str:
    return f"{when}\t{rid}\t{source}\t{usd:.8f}\n"


def reserve(source: str, usd: float) -> tuple[str, str, str, float]:
    """Set aside usd, or raise. Safe across processes: check and write share one lock."""
    SPEND.parent.mkdir(parents=True, exist_ok=True)
    with open(SPEND, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        lines = f.read().splitlines()
        daily, monthly = limits()
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        day, month = _sum(lines, when[:10]), _sum(lines, when[:7])
        if not usd >= 0 or day + usd > daily or month + usd > monthly:
            raise OverAllowance(f"${usd:.4f} more would pass the paid allowance (${day:.4f} of ${daily:.2f} "
                                f"today, ${month:.4f} of ${monthly:.2f} this month; bench/allowance.json)")
        ticket = (when, uuid.uuid4().hex[:12], source.replace("\t", " ").replace("\n", " "), usd)
        f.write(_line(*ticket))
    return ticket


def settle(ticket: tuple[str, str, str, float], actual: float) -> None:
    """Replace a reservation with what was charged, on the day it was reserved."""
    when, rid, source, held = ticket
    with open(SPEND, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(_line(when, rid, source, actual - held))


def by_source() -> dict[str, float]:
    out: dict[str, float] = {}
    for ln in SPEND.read_text().splitlines() if SPEND.exists() else []:
        _, _, source, usd = ln.split("\t")
        out[source] = out.get(source, 0.0) + float(usd)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set-daily", type=float)
    ap.add_argument("--set-monthly", type=float)
    args = ap.parse_args()
    if (args.set_daily is None) != (args.set_monthly is None):
        print("set both limits together", file=sys.stderr)
        return 2
    if args.set_daily is not None:
        LIMITS.write_text(json.dumps({"daily_usd": args.set_daily, "monthly_usd": args.set_monthly},
                                     indent=2) + "\n")
    (daily, monthly), (day, month) = limits(), spent()
    print(f"today ${day:.4f} of ${daily:.2f}; this month ${month:.4f} of ${monthly:.2f}")
    if not daily:
        print("no paid request will be made: set both limits first")
    for source, usd in sorted(by_source().items(), key=lambda kv: -kv[1])[:10]:
        print(f"  ${usd:9.4f}  {source}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
