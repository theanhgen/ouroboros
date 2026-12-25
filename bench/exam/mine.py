#!/usr/bin/env python3
"""The exam factory: find fixed bugs in public projects and prove each one.

  python bench/exam/mine.py                          # every project, fixes since 2026-09-01
  python bench/exam/mine.py --project sqlglot        # one project
  python bench/exam/mine.py --since 2026-12-25 --out DIR --fetch   # a weekly draw

Same recipe as bench/build_tasks.py. For a fix commit C with parent P the task
is P plus C's test changes. It is kept only if

  - the subject reads as a bug fix, and C changes the project's own Python code
    and at least one test module;
  - the source change fits the agent's caps (3 files, 200 lines);
  - fail-to-pass tests exist: fail or are absent in 3 of 3 runs before the fix
    and pass in 3 of 3 after it, each run with a different hash seed;
  - the fix breaks no test that passed before;
  - the tests finish inside 60 seconds;
  - the tests do not contain the fix.

Newest fixes come first: an old one may be in the model's training data. No LLM
calls. Writes bench/exam/tasks/<project>.jsonl (commit ids, paths, test ids:
nothing of the project's source) and tasks/BUILD.json.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import examlib as lib  # noqa: E402

FIX = re.compile(r"\b(fix(e[sd]|ing)?|bug(fix)?|regression|crash(es|ing)?|incorrect(ly)?|wrong(ly)?|broken|"
                 r"do(es)? not|don't|no longer|avoid|prevent|handle|respect|preserve|correct(ly)?|ensure)\b", re.I)
NOT_FIX = re.compile(r"^\W*(feat|docs?|chore|ci|build|refactor|perf|style|typing|types|tests?|bump|revert|"
                     r"release|add|drop|remove|deprecate|support|update|optimi[sz]e)\b"
                     r"|\b(typos?|lint(ing|er)?|mypy|ruff|pyright|type[- ]?(hints?|annotations?|check(ing|er)?)|"
                     r"docstrings?|documentation|flaky|coverage|changelog|pre-commit)\b", re.I)
MAX_FILES = 3
MAX_LINES = 200
REPEATS = 3
MAX_F2P = 150       # more failing tests than this is not one bug
PER_PROJECT = 16
TRIES = 90          # candidates tested per project before giving up on filling it


def candidates(repo: Path, cfg: dict, since: str, until: str | None = None) -> list[dict]:
    """Fix commits on the main line, newest first. A merge counts as one change."""
    out = lib.git(repo, "log", "--first-parent", "-m", "--no-renames", "--name-only",
                  "--format=%x1e%H%x1f%P%x1f%cI%x1f%s%x1f%b%x1f", *([f"--until={until}"] if until else []),
                  f"--since={since}")
    found = []
    for block in out.split("\x1e")[1:]:
        sha, parents, date, subject, body, names = block.split("\x1f", 5)
        if not parents:
            continue
        parent = parents.split()[0]
        if re.match(r"Merge (pull request|branch|remote)", subject):
            subject = next((ln.strip() for ln in body.splitlines() if ln.strip()), subject)
        if not FIX.search(subject) or NOT_FIX.search(subject):
            continue
        files = [f for f in names.splitlines() if f.strip()]
        if lib.git(repo, "cat-file", "-t", parent).strip() != "commit":
            continue
        found.append({"commit": sha, "parent": parent, "date": date[:10], "subject": subject, "files": files})
    return found


def diff_lines(repo: Path, cand: dict, paths: list[str]) -> int:
    rows = lib.git(repo, "diff", "--numstat", "--no-renames", cand["parent"], cand["commit"], "--",
                   *[f":(literal){p}" for p in paths]).splitlines()
    return sum(10 ** 6 if r.startswith("-") else sum(map(int, r.split("\t")[:2])) for r in rows)


def leaked(repo: Path, task: dict) -> bool:
    """Most of the fix's new lines already sit in the test changes the agent is shown."""
    def added(diff: bytes) -> set[str]:
        return {ln[1:].strip() for ln in diff.decode("utf-8", "replace").splitlines()
                if ln.startswith("+") and not ln.startswith("+++") and len(ln.strip()) > 20}
    fix = added(lib.gold(repo, task))
    shown = added(lib.patch(repo, task["parent"], task["commit"], task["test_paths"]))
    return len(fix) >= 2 and len(fix & shown) * 2 >= len(fix)


def build(name: str, cfg: dict, repo: Path, cand: dict) -> dict:
    tid = f"{name}-{cand['date']}-{cand['commit'][:8]}"
    verdict = {"id": tid, "commit": cand["commit"]}
    roots = lib.package_roots(cfg, repo, cand["parent"])
    source = [f for f in cand["files"] if lib.is_source(f, roots)]
    tests = [f for f in cand["files"] if lib.TEST_PATH.search(f)]
    if not any(f.endswith(".py") for f in source) or not tests:
        return {**verdict, "drop": "does not change both source and tests"}
    if any(re.search(r"\.(c|h|cc|cpp|pyx|pxd|rs|so)$", f) for f in source):
        return {**verdict, "drop": "touches compiled code"}
    lines = diff_lines(repo, cand, source)
    if len(source) > MAX_FILES or lines > MAX_LINES:
        return {**verdict, "drop": "fix exceeds caps"}
    alive = set(lib.git(repo, "ls-tree", "-r", "--name-only", cand["commit"]).splitlines())
    modules = [f for f in tests if f in alive and lib.TEST_MODULE.search(f)
               and not any(re.search(p, f) for p in cfg.get("skip_tests", []))]
    if not modules:
        return {**verdict, "drop": "no test module changed"}
    task = {"id": tid, "project": name, "commit": cand["commit"], "parent": cand["parent"],
            "date": cand["date"], "roots": roots, "test_files": modules, "test_paths": tests,
            "source_paths": source, "source_lines": lines}
    if leaked(repo, task):
        return {**verdict, "drop": "tests contain the fix"}

    work = Path(tempfile.mkdtemp(prefix="exam-build-", dir=lib.scratch()))
    try:
        old, new = work / "before", work / "after"
        lib.snapshot(repo, cfg, task, old)
        lib.snapshot(repo, cfg, task, new)
        lib.apply(new, lib.gold(repo, task))

        def run(snap: Path, seed: int) -> dict:
            res = lib.run_tests(name, cfg, snap, modules, roots, seed=seed)
            if res["timed_out"]:
                raise TimeoutError
            return res

        before, after = [run(old, 0)], [run(new, 0)]
        if not after[0]["outcomes"]:
            return {**verdict, "drop": "tests do not run on the fixed tree",
                    "log": after[0]["stdout"][-600:]}
        if before[0]["collect_errors"]:
            # They use a name the fix adds. Ouroboros since #778 calls such a fix unproven, by rule.
            return {**verdict, "drop": "tests cannot load without the fix"}
        if not lib.passed(after[0]) - lib.passed(before[0]):
            return {**verdict, "drop": "no fail-to-pass test"}
        if min(before[0]["seconds"], after[0]["seconds"]) > lib.TARGETED_TIMEOUT:
            raise TimeoutError
        for seed in range(1, REPEATS):
            before.append(run(old, seed))
            after.append(run(new, seed))
        if min(r["seconds"] for r in after) > lib.TARGETED_TIMEOUT:
            raise TimeoutError
        b, a = [lib.passed(r) for r in before], [lib.passed(r) for r in after]
        f2p = set.intersection(*a) - set.union(*b)
        p2p = set.intersection(*a, *b)
        unstable = (set.union(*a) ^ set.intersection(*a)) | (set.union(*b) ^ set.intersection(*b))
        if not f2p:
            return {**verdict, "drop": "flaky: not the same in 3 of 3 runs"}
        if set.intersection(*b) - set.intersection(*a):
            return {**verdict, "drop": "fix breaks tests that passed before"}
        if len(f2p) > MAX_F2P:
            return {**verdict, "drop": f"more than {MAX_F2P} fail-to-pass tests"}
        # keep = what scoring recomputes: seed-0 passes on the untouched tree.
        keep = b[0] - f2p - unstable
        assert keep == p2p, "stable passes differ"
        task.update(f2p=sorted(f2p), p2p_count=len(keep), p2p_hash=lib.ids_hash(keep),
                    unstable=sorted(unstable & b[0]),
                    seconds=round(min(r["seconds"] for r in after), 1))
        return {**verdict, "task": task}
    except TimeoutError:
        return {**verdict, "drop": f"tests exceed {lib.TARGETED_TIMEOUT}s"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def mine(name: str, cfg: dict, args) -> dict:
    t0 = time.time()
    report = {"project": name, "url": cfg["url"], "license": cfg["license"]}
    try:
        repo = lib.repo_dir(name)
        if args.fetch or not (repo / ".git").exists():
            # Reach past the window, so that every candidate's parent is here too.
            shallow = time.strftime("%Y-%m-%d", time.gmtime(
                time.mktime(time.strptime(args.since, "%Y-%m-%d")) - 8 * 86400))
            repo = lib.fetch(name, cfg, shallow)
        head = lib.git(repo, "rev-parse", "HEAD").strip()
        cands = candidates(repo, cfg, args.since, args.until)
        report.update(head=head, candidates=len(cands))
        lib.build_env(name, cfg, repo, head, fresh_lock=args.relock)
    except Exception as exc:
        return {**report, "error": f"{type(exc).__name__}: {str(exc)[-500:]}", "kept": 0, "tasks": []}
    kept, dropped, logs = [], {}, []
    tried = 0
    for cand in cands:
        if len(kept) >= args.per_project or tried >= args.tries or time.time() - t0 > args.minutes * 60:
            break
        try:
            res = build(name, cfg, repo, cand)
        except Exception as exc:
            res = {"id": cand["commit"][:8], "drop": f"error: {type(exc).__name__}",
                   "log": traceback.format_exc()[-600:]}
        if "task" in res:
            kept.append(res["task"])
        else:
            dropped[res["drop"]] = dropped.get(res["drop"], 0) + 1
            if "log" in res and len(logs) < 3:
                logs.append(f"{res['id']}: {res['log']}")
        if res.get("drop") not in ("does not change both source and tests", "fix exceeds caps",
                                   "touches compiled code", "no test module changed"):
            tried += 1  # only candidates that cost test runs count
        if tried == 5 and dropped.get("tests do not run on the fixed tree", 0) == 5:
            break  # the environment is wrong, not the commits
    return {**report, "kept": len(kept), "tasks": kept, "dropped": dropped, "logs": logs,
            "tested": tried, "seconds": round(time.time() - t0)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", action="append", default=[])
    ap.add_argument("--since", default="2026-09-01")
    ap.add_argument("--until", default=None)
    ap.add_argument("--out", type=Path, default=lib.TASKS)
    ap.add_argument("--per-project", type=int, default=PER_PROJECT)
    ap.add_argument("--tries", type=int, default=TRIES)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--minutes", type=float, default=60, help="stop looking in a project after this long")
    ap.add_argument("--fetch", action="store_true", help="bring the clones up to date first")
    ap.add_argument("--relock", action="store_true", help="resolve dependencies again")
    args = ap.parse_args()
    known = lib.projects()
    todo = {n: known[n] for n in args.project or known}
    args.out.mkdir(parents=True, exist_ok=True)
    build_path = args.out / "BUILD.json"
    built = json.loads(build_path.read_text()) if build_path.exists() else {}

    def one(item: tuple[str, dict]) -> dict:
        rep = mine(*item, args)
        print(f"{rep['project']:<24} kept {rep['kept']:>3} of {rep.get('candidates', 0)} candidates "
              f"({rep.get('tested', 0)} tested, {rep.get('seconds', 0)}s) {rep.get('error', '')[:300]}", flush=True)
        for k, v in sorted(rep.get("dropped", {}).items(), key=lambda kv: -kv[1]):
            print(f"    dropped {v:>3}  {k}", flush=True)
        for log in rep.pop("logs", []):
            print("    | " + log.replace("\n", "\n    | "), flush=True)
        path = args.out / f"{rep['project']}.jsonl"
        tasks = rep.pop("tasks")
        path.unlink(missing_ok=True)
        if tasks:
            path.write_text("".join(json.dumps(t) + "\n" for t in tasks))
        built[rep["project"]] = {**rep, "since": args.since, "built": time.strftime("%Y-%m-%d")}
        build_path.write_text(json.dumps(built, indent=1, sort_keys=True) + "\n")
        return rep

    with ThreadPoolExecutor(args.workers) as pool:
        reps = list(pool.map(one, todo.items()))
    print(f"verified {sum(r['kept'] for r in reps)} tasks in {sum(r['kept'] > 0 for r in reps)} projects")
    return 0


if __name__ == "__main__":
    sys.exit(main())
