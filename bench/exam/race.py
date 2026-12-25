#!/usr/bin/env python3
"""The twin race: a weekly exam for Ouroboros, its frozen twin and its older selves.

  python bench/exam/race.py --estimate          # what an exam costs at today's price (no key needed)
  python bench/exam/race.py --history           # first exam: every monthly version, and main twice
  python bench/exam/race.py --start             # freeze the twin; week 1 begins
  python bench/exam/race.py --week              # the weekly job, safe to repeat: finish the exam
                                                # that is open, draw and sit the next one if a week
                                                # has passed, freeze this week's versions
  python bench/exam/race.py --control gold|null # no model: the real fixes score 100%, no change 0%
  python bench/exam/race.py --report

The rules are fixed in PREREGISTRATION.md. An exam's bugs were fixed in their
projects after the versions sitting it were frozen. All versions get the same
bugs, model and request allowance; for each bug they run back to back, in an
order drawn from the exam's name. A bug that any version could not sit (money
ran out, the model was down) counts for none of them.

Paid requests need BENCH_PAID_API_KEY and limits in bench/allowance.json. When
the day's limit is reached the exam stops and the next call carries on.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import allowance  # noqa: E402
import arms as arms_mod  # noqa: E402
import examlib as lib  # noqa: E402
import paid_gateway as gateway  # noqa: E402
import runner  # noqa: E402
import stats  # noqa: E402

EXAMS = lib.HERE / "exams"          # one directory per exam: exam.json, tasks.jsonl, rows.jsonl
SETTINGS = lib.HERE / "exam.json"
LOGS = lib.HERE.parent / "results" / "exam-logs"
# Tokens in and out per version and bug, until 30 exam runs are measured. December's bench
# runs used 5.8 requests and 8,500 tokens out per bug. Other projects' files are longer than
# Ouroboros's: 47 runs with a scripted model sent about 15,400 tokens per request.
TOKENS = (90_000, 8_500)
MAX_ATTEMPTS = 3        # tries at a run that failed for reasons outside the version


def settings() -> dict:
    return json.loads(SETTINGS.read_text())


def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def days_since(date: str) -> float:
    return (time.time() - time.mktime(time.strptime(date, "%Y-%m-%d")) + time.timezone) / 86400


# --------------------------------------------------------------------------- drawing

def draw(pool: list[dict], name: str, count: int, per_project: int) -> list[dict]:
    """A random draw fixed by the exam's name: at most per_project bugs from one project."""
    rng = random.Random(hashlib.sha256(name.encode()).hexdigest())
    pool = sorted(pool, key=lambda t: t["id"])
    rng.shuffle(pool)
    taken: dict[str, int] = {}
    out = []
    for t in pool:
        if len(out) < count and taken.get(t["project"], 0) < per_project:
            taken[t["project"]] = taken.get(t["project"], 0) + 1
            out.append(t)
    return out


def create(name: str, versions: dict[str, dict], tasks: list[dict], cfg: dict, **extra) -> Path:
    path = EXAMS / name
    if path.exists():
        raise SystemExit(f"{name} exists already; an exam is drawn once")
    path.mkdir(parents=True)
    (path / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    (path / "exam.json").write_text(json.dumps({"name": name, "drawn": today(), "settings": cfg,
                                                "versions": versions, **extra}, indent=2) + "\n")
    return path


# --------------------------------------------------------------------------- sitting

def rows_of(path: Path) -> list[dict]:
    f = path / "rows.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def finals(rows: list[dict]) -> dict[tuple[str, str], dict]:
    """The row that counts per (bug, version): the last one tried."""
    return {(r["id"], r["version"]): r for r in rows}


def outstanding(tasks: list[dict], versions: dict, rows: list[dict]) -> list[tuple[dict, str]]:
    tries: dict[tuple[str, str], int] = {}
    for r in rows:
        if r.get("invalid") != "stopped by the paid allowance":
            tries[r["id"], r["version"]] = tries.get((r["id"], r["version"]), 0) + 1
    last = finals(rows)

    def open_(key) -> bool:
        r = last.get(key)
        return r is None or bool(r.get("invalid") and tries.get(key, 0) < MAX_ATTEMPTS)
    return [(t, v) for t in tasks for v in versions if open_((t["id"], v))]


def sit(path: Path, workers: int, post=None, price: gateway.Price | None = None, key: str | None = None) -> bool:
    """Run what is missing. True once every run is in, False if money ran out first."""
    exam = json.loads((path / "exam.json").read_text())
    cfg, versions = exam["settings"], exam["versions"]
    tasks = [json.loads(ln) for ln in (path / "tasks.jsonl").read_text().splitlines()]
    todo = outstanding(tasks, versions, rows_of(path))
    if not todo:
        return True
    projects = lib.projects()
    if post is None:
        key = os.environ.get("BENCH_PAID_API_KEY")
        if not key:
            raise SystemExit("BENCH_PAID_API_KEY is not set (a separate OpenRouter key, not the live agent's)")
        if allowance.left() <= 0:
            print(f"{path.name}: {len(todo)} runs to go, but the paid allowance is $0 or used up "
                  "(bench/allowance.py)", flush=True)
            return False
        price = gateway.fetch_price(cfg["model"])
    sources = {}
    for v, spec in versions.items():
        src = lib.CACHE / "arms" / spec["tree"]
        if not src.exists():
            src, tree, *_ = (arms_mod.replay(spec["replay_from"], spec["commit"]) if spec.get("replay_from")
                             else arms_mod.export(spec["commit"]))
            if tree != spec["tree"]:
                raise lib.ExamError(f"{v}: rebuilt tree {tree[:12]} is not the frozen {spec['tree'][:12]}")
        sources[v] = src
    by_task: dict[str, list[str]] = {}
    for t, v in todo:
        by_task.setdefault(t["id"], []).append(v)
    stop = []

    def one(task: dict) -> None:
        order = sorted(by_task[task["id"]])
        random.Random(f"{exam['name']}/{task['id']}").shuffle(order)
        for v in order:
            if stop:
                return
            try:
                row = runner.run_arm(task, projects[task["project"]], sources[v], model=cfg["model"],
                                     requests=cfg["requests_per_bug"], key=key or "", price=price,
                                     source=f"exam {exam['name']} {v}", post=post,
                                     extra={"provider": cfg["provider"]} if cfg.get("provider") else None,
                                     log_dir=LOGS / exam["name"] / v)
            except (lib.ExamError, OSError, subprocess.SubprocessError) as exc:
                row = {"id": task["id"], "resolved": False, "invalid": f"harness: {str(exc)[:200]}",
                       "usd": 0.0, "requests": 0}
            row.update(version=v, project=task["project"], date=today())
            with open(path / "rows.jsonl", "a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"  {'solved ' if row['resolved'] else 'invalid' if row.get('invalid') else 'missed '} "
                  f"{v:<8} {task['id']:<46} {row.get('cycle', '')} {row['requests']} requests ${row['usd']:.4f}"
                  f"{'  ' + row['invalid'] if row.get('invalid') else ''}", flush=True)
            if row.get("invalid") == "stopped by the paid allowance":
                stop.append(True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, [t for t in tasks if t["id"] in by_task]))
    done = not outstanding(tasks, versions, rows_of(path))
    print(f"{path.name}: {'complete' if done else 'not finished; run the same command again'}", flush=True)
    return done


def scores(path: Path) -> dict:
    """Per version: bugs solved among the bugs every version sat. Versions with one tree share a score."""
    exam = json.loads((path / "exam.json").read_text())
    last = finals(rows_of(path))
    ids = [json.loads(ln)["id"] for ln in (path / "tasks.jsonl").read_text().splitlines()]
    versions = exam["versions"]
    sat = [i for i in ids if all((i, v) in last and not last[i, v].get("invalid") for v in versions)]
    out = {v: {"solved": sum(last[i, v]["resolved"] for i in sat), "of": len(sat)} for v in versions}
    for v, spec in versions.items():
        for alias in spec.get("also", []):
            out[alias] = out[v]
    return {"exam": exam, "sat": sat, "drawn": len(ids), "last": last, "scores": out,
            "complete": not outstanding([{"id": i} for i in ids], versions, rows_of(path)),
            "usd": sum(r["usd"] for r in rows_of(path)), "requests": sum(r["requests"] for r in rows_of(path))}


# --------------------------------------------------------------------------- versions

def unique(versions: dict[str, dict]) -> dict[str, dict]:
    """One entry per distinct code tree; the others are listed as `also`."""
    out: dict[str, dict] = {}
    for v, spec in versions.items():
        twin = None if spec.get("repeat") else next(
            (k for k, s in out.items() if s["tree"] == spec["tree"]), None)
        if twin:
            out[twin].setdefault("also", []).append(v)
        else:
            out[v] = dict(spec)
    return out


def current_versions(race: dict) -> dict[str, dict]:
    """The three arms as they stand now. While nothing has merged they share one tree."""
    main = arms_mod.main_ref()
    _, agent_tree, rows = arms_mod.replay(race["start"], main)
    changes = lib.HERE / "changes.json"
    changes.write_text(json.dumps(rows, indent=1) + "\n")
    return {"twin": {"commit": race["start"], "tree": arms_mod.export(race["start"])[1]},
            "agent": {"commit": main, "tree": agent_tree, "replay_from": race["start"]},
            "main": {"commit": main, "tree": arms_mod.export(main)[1]}}


def history(cfg: dict, count: int) -> Path:
    data = arms_mod.load()
    versions = {m: {"commit": sha, "tree": arms_mod.export(sha)[1]} for m, sha in data["monthly"].items()}
    newest = max(arms_mod.git("log", "-1", "--format=%cs", sha).strip() for sha in data["monthly"].values())
    main = arms_mod.main_ref()
    versions["main"] = {"commit": main, "tree": arms_mod.export(main)[1]}
    # The same code twice: how many bugs change hands by luck alone sets the race's sample size.
    versions["main again"] = {**versions["main"], "repeat": True}
    pool = [t for t in lib.load_tasks() if t["date"] > max(newest, "2026-11-30")]
    tasks = draw(pool, "history", count, cfg["max_per_project"])
    return create("history", unique(versions), tasks, cfg, kind="history",
                  note="bugs fixed after every monthly version; main today is newer than some of them")


def luck(path: Path) -> float | None:
    """Share of bugs that only one of two runs of the same code solved."""
    s = scores(path)
    if not s["complete"] or not s["sat"]:
        return None
    return sum(s["last"][i, "main"]["resolved"] != s["last"][i, "main again"]["resolved"] for i in s["sat"]) / len(s["sat"])


def start(cfg: dict) -> dict:
    """Fix the sample size by the pre-registered rule, then freeze the twin."""
    changed = luck(EXAMS / "history") if (EXAMS / "history").exists() else None
    if changed is None:
        raise SystemExit("finish the first exam (--history) before starting: its repeated version sets "
                         "how many bugs a week the race needs")
    cfg["bugs_per_week"] = stats.bugs_per_week(changed, cfg["weeks"])
    arms_mod.freeze()
    SETTINGS.write_text(json.dumps(cfg, indent=2) + "\n")
    print(f"luck alone changed {changed:.0%} of results; the race sits {cfg['bugs_per_week']} bugs a week")
    return cfg


def week(cfg: dict, workers: int, mine=None) -> int:
    data = arms_mod.load()
    race = data.get("race")
    if not race:
        print("the race has not started: --start freezes the twin", file=sys.stderr)
        return 2
    exams = sorted(p for p in EXAMS.glob("week-*") if p.is_dir()) if EXAMS.exists() else []
    if exams and not sit(exams[-1], workers):
        return 0
    if len(exams) >= cfg["weeks"]:
        print("all planned weeks are done; --report has the verdict")
        return 0
    frozen = race.get("next")
    if frozen and days_since(frozen["date"]) >= 7:
        name = f"week-{len(exams) + 1:02d}"
        out = lib.CACHE / "draws" / name
        # Bugs fixed on or after the day following the freeze: no overlap by the hour.
        since = time.strftime("%Y-%m-%d", time.gmtime(time.mktime(time.strptime(frozen["date"], "%Y-%m-%d"))
                                                      - time.timezone + 86400))
        if mine is None:
            subprocess.run([sys.executable, str(lib.HERE / "mine.py"), "--fetch", "--since", since, "--out", str(out),
                            "--per-project", str(cfg["max_per_project"] + 2), "--workers", str(workers)], check=True)
            pool = [json.loads(ln) for f in sorted(out.glob("*.jsonl")) for ln in f.read_text().splitlines()]
        else:
            pool = mine(since)
        tasks = draw([t for t in pool if t["date"] > frozen["date"]], name, cfg["bugs_per_week"], cfg["max_per_project"])
        if not tasks:
            print(f"{name}: no fresh bugs were found; nothing drawn", file=sys.stderr)
            return 1
        path = create(name, unique(frozen["versions"]), tasks, cfg, kind="race", frozen=frozen["date"])
        race["next"] = None
        arms_mod.ARMS.write_text(json.dumps(data, indent=2) + "\n")
        sit(path, workers)
    if not frozen and not exams and days_since(race["frozen"]) < 7:
        # On day one the three arms are the same code; there is nothing to compare yet.
        print(f"the twin was frozen on {race['frozen']}; the first versions to race it are frozen 7 days later")
        return 0
    if not race.get("next") and len(exams) + bool(frozen) < cfg["weeks"]:
        race["next"] = {"date": today(), "versions": current_versions(race)}
        arms_mod.ARMS.write_text(json.dumps(data, indent=2) + "\n")
        print(f"froze this week's versions on {race['next']['date']}; their exam is drawn in 7 days")
    return 0


# --------------------------------------------------------------------------- reporting

def race_pairs(arm: str, other: str) -> list[dict]:
    pairs = []
    for path in sorted(EXAMS.glob("week-*")) if EXAMS.exists() else []:
        s = scores(path)
        name = {a: v for v, spec in s["exam"]["versions"].items() for a in (v, *spec.get("also", []))}
        for i in s["sat"]:
            r = s["last"]
            pairs.append({"project": r[i, name[arm]]["project"], "exam": path.name, "id": i,
                          "a": r[i, name[arm]]["resolved"], "b": r[i, name[other]]["resolved"]})
    return pairs


def verdicts(cfg: dict) -> dict:
    """The primary answer and the two secondary comparisons, none of them before the last week."""
    planned = cfg["bugs_per_week"] * cfg["weeks"]
    out = {k: stats.verdict(race_pairs(a, b), planned) for k, (a, b) in {
        "agent": ("agent", "twin"), "everything": ("main", "twin"), "people": ("main", "agent")}.items()}
    weeks = [p for p in EXAMS.glob("week-*")] if EXAMS.exists() else []
    out["final"] = len(weeks) >= cfg["weeks"] and all(scores(p)["complete"] for p in weeks)
    return out


def estimate(cfg: dict, prices: list[tuple[float, float]]) -> list[str]:
    measured = [r for p in (EXAMS.glob("*/rows.jsonl") if EXAMS.exists() else [])
                for r in map(json.loads, p.read_text().splitlines()) if r.get("prompt_tokens")]
    tin, tout = TOKENS
    basis = "a guess from December's bench and scripted runs of this exam"
    if len(measured) >= 30:
        tin = sum(r["prompt_tokens"] for r in measured) / len(measured)
        tout = sum(r["completion_tokens"] for r in measured) / len(measured)
        basis = f"{len(measured)} exam runs"
    versions = len(unique({m: {"tree": arms_mod.export(s)[1]} for m, s in arms_mod.load()["monthly"].items()})) + 2
    out = [f"{tin:,.0f} tokens in and {tout:,.0f} out per version and bug (from {basis})"]
    for pin, pout in prices:
        run = tin * pin / 1e6 + tout * pout / 1e6
        n = cfg["bugs_per_week"]
        out.append(f"at ${pin}/M in, ${pout}/M out: ${run:.4f} a run; a week (3 versions x {n} bugs) ${3 * n * run:.2f}; "
                   f"{cfg['weeks']} weeks ${3 * n * run * cfg['weeks']:.2f}; the first exam "
                   f"({versions} versions x {n} bugs) ${versions * n * run:.2f}")
    return out


def drop_tasks(ids: list[str]) -> None:
    for path in lib.TASKS.glob("*.jsonl"):
        lines = path.read_text().splitlines()
        keep = [ln for ln in lines if json.loads(ln)["id"] not in ids]
        if len(keep) < len(lines):
            path.write_text("".join(ln + "\n" for ln in keep))
            if not keep:
                path.unlink()


def control(mode: str, names: list[str], workers: int, limit: int, drop: bool = False) -> int:
    """No model: gold must solve every task and null none, or the exam itself is broken."""
    tasks, projects = lib.load_tasks(names), lib.projects()
    if limit:
        tasks = draw(tasks, "control", limit, limit)

    def one(t: dict) -> dict:
        try:
            lib.build_env(t["project"], projects[t["project"]], lib.ensure_commits(
                t["project"], projects[t["project"]], t["parent"], t["commit"]), t["parent"], fresh_lock=False)
            r = lib.score(t, projects[t["project"]], use_gold=mode == "gold")
        except Exception as exc:
            r = {"id": t["id"], "resolved": None, "environment_ok": False, "error": str(exc)[:200]}
        if r["resolved"] is not (mode == "gold") or not r["environment_ok"]:
            print(f"  WRONG {json.dumps(r)}", flush=True)
        return r

    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(one, tasks))
    solved = sum(r["resolved"] is True for r in rows)
    drift = sum(not r["environment_ok"] for r in rows)
    wrong = sorted(r["id"] for r in rows if r["resolved"] is not (mode == "gold") or not r["environment_ok"])
    out = {"mode": mode, "date": today(), "tasks": len(rows), "solved": solved, "environment_drift": drift,
           "wrong": wrong}
    if drop:
        drop_tasks([r["id"] for r in rows if r["id"] in wrong and r["resolved"] is not None])  # not what never ran
    if not names and not limit:
        right = sorted(r["id"] for r in rows if r["id"] not in wrong)
        (lib.TASKS / f"CONTROL-{mode}.json").write_text(json.dumps({**out, "right": right}, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return 0 if not wrong or drop and all(r["resolved"] is not None for r in rows) else 1


def leaks(names: list[str]) -> int:
    """No fix may be readable in anything the sandbox shows the agent.

    That is the snapshot (the tree before the fix, and the fix's tests), the
    project's environment, the agent's own, and the system's libraries.
    """
    projects, by, found = lib.projects(), {}, []
    for t in lib.load_tasks(names):
        by.setdefault(t["project"], []).append(t)
    system = lib.readable(Path("/usr/lib"), Path("/usr/local/lib"), runner.agent_env() / "lib")
    for name, tasks in sorted(by.items()):
        for n, t in enumerate(tasks):
            repo = lib.ensure_commits(name, projects[name], t["parent"], t["commit"])
            if not n:
                env = lib.readable(lib.build_env(name, projects[name], repo, t["parent"], fresh_lock=False) / "lib")
            with tempfile.TemporaryDirectory(dir=lib.scratch()) as tmp:
                lib.snapshot(repo, projects[name], t, Path(tmp) / "snap")
                shown = lib.readable(Path(tmp) / "snap")
                for path in filter(None, (lib.fix_in_sight(repo, t, m) for m in (shown, env, system))):
                    found.append({"id": t["id"], "file": path.replace(f"{tmp}/", "")})
                    print(f"  LEAK {json.dumps(found[-1])}", flush=True)
    out = {"mode": "leak", "date": today(), "tasks": sum(map(len, by.values())), "leaks": found}
    if not names:
        (lib.TASKS / "CONTROL-leak.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"{out['tasks']} bugs checked, {len(found)} fixes in sight")
    return 1 if found else 0


def report(cfg: dict) -> str:
    out = []
    for path in sorted(EXAMS.iterdir()) if EXAMS.exists() else []:
        s = scores(path)
        out.append(f"{path.name}: {len(s['sat'])} of {s['drawn']} bugs scored"
                   f"{'' if s['complete'] else ' (still running)'}, ${s['usd']:.2f}")
        out += [f"  {v:<8} {x['solved']} solved" for v, x in s["scores"].items()]
    if not out:
        return "no exam has run yet"
    v = verdicts(cfg)
    if not v["final"]:
        return "\n".join([*out, "no verdict before the last planned week (PREREGISTRATION.md)"])
    return "\n".join([*out, *(f"{k}: {json.dumps(v[k])}" for k in ("agent", "everything", "people"))])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--estimate", action="store_true")
    g.add_argument("--history", action="store_true")
    g.add_argument("--start", action="store_true")
    g.add_argument("--week", action="store_true")
    g.add_argument("--control", choices=("gold", "null", "leak"))
    g.add_argument("--report", action="store_true")
    ap.add_argument("--price", type=float, nargs=2, metavar=("IN", "OUT"), help="with --estimate: $ per million tokens")
    ap.add_argument("--project", action="append", default=[], help="with --control")
    ap.add_argument("--limit", type=int, default=0, help="with --control: a random sample")
    ap.add_argument("--drop", action="store_true", help="with --control: take the bugs that come out wrong off the list")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    cfg = settings()
    if args.control == "leak":
        return leaks(args.project)
    if args.control:
        return control(args.control, args.project, args.workers, args.limit, args.drop)
    if args.estimate:
        prices = [tuple(args.price)] if args.price else None
        if not prices:
            p = gateway.fetch_price(cfg["model"])
            prices = [(round(p.prompt * 1e6, 4), round(p.completion * 1e6, 4))]
        print("\n".join(estimate(cfg, prices)))
        return 0
    if args.report:
        print(report(cfg))
        return 0
    if args.start:
        return week(start(cfg), args.workers)
    if args.week:
        return week(cfg, args.workers)
    path = EXAMS / "history"
    if not path.exists():
        if not os.environ.get("BENCH_PAID_API_KEY") or allowance.left() <= 0:
            print("nothing drawn: the first exam needs BENCH_PAID_API_KEY and limits set with "
                  "bench/allowance.py --set-daily X --set-monthly Y", file=sys.stderr)
            return 2
        history(cfg, cfg["bugs_per_week"])
    sit(path, args.workers)
    print(report(cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
