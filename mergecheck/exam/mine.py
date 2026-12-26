"""Find changes that were later undone, and ordinary ones that were not, in one project's history.

Labels come from the history alone, by rule, so the sealed half can be labelled without anyone reading it:

undone      a later commit says "This reverts commit <sha>" or is titled 'Revert "<title>"', and the change
            was not put back afterwards
regression  a later commit's message names this change as the one that introduced a regression or broke something
kept        none of that happened in at least 180 days; drawn at random from the same years
"""
from __future__ import annotations

import argparse
import ast
import json
import random
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mergecheck.change import NOT_SOURCE, TEST_FILE  # noqa: E402

DAY = 86400
SINCE = 1546300800          # 2019-01-01: older code rarely runs on a Python that is still supported
MAX_LINES, MAX_FILES = 400, 12
NAMED = re.compile(
    r"(?:regress(?:ion|ed)\w*|introduced|caused|broken|broke|breaks|breakage)\b[^.\n]{0,60}?\b(?:in|by|from|since|with|of|after)\b[^.\n]{0,40}?"
    r"(?:(?:PR\s*|pull request\s*|pull/|commit\s*)?#?(\d{2,6})\b|\b([0-9a-f]{7,40})\b)", re.I)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace").stdout


def bare(title):
    return re.sub(r"\s*\(#\d+\)\s*$", "", title.strip()).strip().rstrip(".").lower()


def history(repo):
    rows = []
    for rec in git(repo, "log", "--format=%x1e%H%x1f%P%x1f%ct%x1f%B").split("\x1e")[1:]:
        sha, parents, when, body = rec.split("\x1f", 3)
        body = body.strip()
        rows.append({"sha": sha, "parents": parents.split(), "when": int(when), "title": body.split("\n")[0], "body": body})
    return rows                                                     # newest first


def shape(repo, sha):
    """Changed source files and lines, or None when the change is not one this check is for."""
    source = lines = 0
    for row in git(repo, "diff", "--no-renames", "--numstat", sha + "^1", sha).splitlines():
        added, gone, path = row.split("\t", 2)
        if path.endswith(".py") and not TEST_FILE.search(path) and not NOT_SOURCE.search(path) and added != "-":
            source += 1
            lines += int(added) + int(gone)
    if not source or source > MAX_FILES or lines > MAX_LINES or lines < 2:
        return None
    return {"files": source, "lines": lines}


def changes_functions(repo, sha):
    from mergecheck.change import read_change
    try:
        c = read_change(Path(repo), sha + "^1", sha, history_days=0)
    except Exception:
        return False
    return bool(c.changed)


def mine(repo, per_kept=1.5, cap=12, seed=7):
    rows = history(repo)
    by_sha = {r["sha"]: r for r in rows}
    order = {r["sha"]: i for i, r in enumerate(rows)}               # smaller = newer
    first_parent = set(git(repo, "log", "--first-parent", "--format=%H").split())
    by_number, by_title = {}, {}
    for r in rows:
        m = re.search(r"\(#(\d+)\)\s*$", r["title"]) or re.match(r"Merge pull request #(\d+)", r["title"])
        if m:
            by_number.setdefault(m[1], r["sha"])
        by_title.setdefault(bare(r["title"]), []).append(r["sha"])

    def find(prefix):
        hits = [s for s in by_sha if s.startswith(prefix)] if len(prefix) < 40 else [prefix] if prefix in by_sha else []
        return hits[0] if len(hits) == 1 else None

    undone, named, suspect = {}, {}, set()
    for r in rows:
        targets = [find(m) for m in re.findall(r"[Tt]his reverts (?:commit|merge) ([0-9a-f]{7,40})", r["body"])]
        quoted = re.match(r"(?:\[[^\]]*\]\s*)?Revert:? [\"'“](.+)[\"'”]", r["title"])
        if quoted and not any(targets):
            older = [s for s in by_title.get(bare(quoted[1]), []) if order[s] > order[r["sha"]]]
            targets = older[:1]
        pull = re.match(r"Revert (?:PR |pull request )?#(\d+)", r["title"])
        if pull and not any(targets) and pull[1] in by_number:
            targets = [by_number[pull[1]]]
        targets = [t for t in targets if t]
        if len(targets) == 1 and order[targets[0]] > order[r["sha"]]:
            undone.setdefault(targets[0], []).append(r["sha"])
        suspect.update(targets)
        if not r["title"].lower().startswith("revert"):
            for m in NAMED.finditer(r["body"][:3000]):
                t = by_number.get(m[1]) if m[1] else find(m[2]) if m[2] and re.search(r"\d", m[2]) and re.search(r"[a-f]", m[2]) else None
                if t and t != r["sha"] and order[t] > order[r["sha"]]:
                    named.setdefault(t, []).append(r["sha"])
                    suspect.add(t)

    def usable(sha):
        r = by_sha[sha]
        return (r["when"] >= SINCE and r["parents"] and not r["title"].lower().startswith("revert")
                and shape(repo, sha) and changes_functions(repo, sha))

    def put_back(sha):
        last = min(order[s] for s in undone[sha])
        if any(s in undone for s in undone[sha]):
            return True                                             # the undo was itself undone
        title = bare(by_sha[sha]["title"])
        return any(order[s] < last for s in by_title.get(title, [])) or any(
            order[r["sha"]] < last and re.match(r"(re-?apply|re-?land|re-?introduce)", r["title"], re.I) and title in r["title"].lower() for r in rows[:last])

    bad = []
    for sha in undone:
        if usable(sha) and not put_back(sha):
            bad.append({"label": "undone", "sha": sha, "by": undone[sha][-1]})
    for sha in named:
        if sha not in undone and usable(sha):
            bad.append({"label": "regression", "sha": sha, "by": named[sha][-1]})
    rng = random.Random(seed)
    bad.sort(key=lambda b: b["sha"])
    rng.shuffle(bad)
    total = len(bad)
    bad = bad[:cap]
    newest = rows[0]["when"]
    pool = [r["sha"] for r in rows if r["sha"] in first_parent and r["sha"] not in suspect and r["when"] < newest - 180 * DAY and r["when"] >= SINCE]
    years = [by_sha[b["sha"]]["when"] for b in bad]
    rng.shuffle(pool)
    kept, want = [], max(4, round(per_kept * len(bad))) if bad else 0
    for sha in pool:
        if len(kept) >= want:
            break
        if years and not any(abs(by_sha[sha]["when"] - y) < 400 * DAY for y in years):
            continue
        if usable(sha):
            kept.append({"label": "kept", "sha": sha, "by": ""})
    out = []
    for b in bad + kept:
        r = by_sha[b["sha"]]
        out.append({**b, "date": r["when"], **shape(repo, b["sha"])})
    return {"commits": len(rows), "found_bad": total, "cases": out}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("repo", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--cap", type=int, default=12)
    a = ap.parse_args()
    got = mine(a.repo, cap=a.cap)
    a.out.write_text(json.dumps(got, indent=1))
    n = {k: sum(c["label"] == k for c in got["cases"]) for k in ("undone", "regression", "kept")}
    print(a.repo.name, got["commits"], "commits; bad found", got["found_bad"], n, flush=True)
