"""Run the check over mined cases and count its mistakes.

    run.py cases.jsonl REPOS_DIR WORK_DIR --half tune
    run.py cases.jsonl REPOS_DIR WORK_DIR --half sealed --open-sealed     # once

Every change is judged with the packages that existed when it was made. Packages come as
wheels only, so installing them runs none of their code; the project's own tests run in
the sandbox.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mergecheck.change import git  # noqa: E402
from mergecheck.check import run_check  # noqa: E402
from split import half  # noqa: E402

COMMON = ["pytest", "pytest-asyncio", "pytest-mock", "hypothesis", "mock", "freezegun", "pytest-timeout", "setuptools", "attrs",
          "requests", "responses", "pyyaml", "typing-extensions", "trustme", "pytest-xdist", "pytest-cov", "pretend"]
NAMES = {"django-rest-framework": "djangorestframework", "filesystem_spec": "fsspec", "webob": "WebOb", "cli": "httpie", "parser": "lark",
         "openai-agents-python": "openai-agents", "markdown": "Markdown", "strawberry": "strawberry-graphql", "docker-py": "docker",
         "python-prompt-toolkit": "prompt-toolkit", "google-auth-library-python": "google-auth", "python-fire": "fire", "yapf": "yapf",
         "wtforms": "WTForms", "keyring": "keyring", "coveragepy": "coverage", "dbt-core": "dbt-core", "hydra": "hydra-core", "wcwidth": "wcwidth",
         "dateutil": "python-dateutil", "boltons": "boltons", "aws-cli": "awscli", "dspy": "dspy", "babel": "Babel", "faker": "Faker"}


def python_for(when: int) -> str:
    year = time.gmtime(when).tm_year
    return "3.8" if year <= 2021 else "3.10" if year <= 2023 else "3.12"


def wanted(repo: Path, sha: str) -> list:
    """What the project itself lists for its tests, at that commit."""
    out = []
    show = lambda p: git(repo, "show", f"{sha}:{p}", check=False)  # noqa: E731
    try:
        conf = tomllib.loads(show("pyproject.toml") or "")
    except tomllib.TOMLDecodeError:
        conf = {}
    project = conf.get("project", {})
    out += project.get("dependencies", []) if isinstance(project.get("dependencies"), list) else []
    groups = {**conf.get("dependency-groups", {}), **project.get("optional-dependencies", {})}
    for name, items in groups.items():
        if re.search(r"test|dev|all", name, re.I):
            out += [i for i in items if isinstance(i, str)]
    poetry = conf.get("tool", {}).get("poetry", {})
    out += [n for n in poetry.get("dependencies", {}) if n != "python"]
    for g in [poetry.get("dev-dependencies", {})] + [g.get("dependencies", {}) for g in poetry.get("group", {}).values()]:
        out += list(g)
    listed = git(repo, "ls-tree", "-r", "--name-only", sha, check=False).splitlines()
    for path in listed:
        if re.search(r"(^|/)(requirements[^/]*|test[^/]*|dev[^/]*|[^/]*requirements)\.(txt|in)$", path) and path.count("/") <= 2 and "doc" not in path:
            out += [l.split("#")[0].strip() for l in show(path).splitlines() if l.strip() and not l.strip().startswith(("-", "#", "git+", "http", "."))]
    for text in (show("setup.cfg"), show("setup.py"), show("tox.ini")):
        for block in re.findall(r"(?:install_requires|tests_require|extras_require|deps|test|tests|testing|dev)\s*[=:]\s*[\[{(]?([^\]})]*)", text):
            out += re.findall(r"^[\s'\"]*([A-Za-z][A-Za-z0-9_.\-]*(?:\[[a-z,]+\])?\s*(?:[<>=!~]=?[^'\",;\n#]*)?)", block, re.M)
    keep = []
    for item in out:
        item = item.strip().strip("'\"")
        if re.match(r"^[A-Za-z][A-Za-z0-9_.\-]*(\[[A-Za-z0-9_,\- ]+\])?\s*([<>=!~].*|;.*|@.*)?$", item) and "@" not in item and len(item) < 120:
            keep.append(item)
    return list(dict.fromkeys(keep))[:120]


def environment(repo: Path, project: str, case: dict, envs: Path) -> str:
    """A virtual environment for this project as of that half year."""
    t = time.gmtime(case["date"])
    bucket = f"{t.tm_year}{'a' if t.tm_mon <= 6 else 'b'}"
    env = envs / f"{project.replace('/', '_').lower()}-{bucket}"
    exe = str(env / "bin" / "python")
    done = env / "ready"
    if done.exists():
        return exe
    shutil.rmtree(env, ignore_errors=True)
    limit = time.strftime("%Y-%m-%d", time.gmtime(min(case["date"] + 45 * 86400, time.time())))
    uv = {**os.environ, "UV_EXCLUDE_NEWER": limit}
    subprocess.run(["uv", "venv", "-q", "--python", python_for(case["date"]), str(env)], env=uv, check=True, capture_output=True)

    def install(items, dated=True):
        return subprocess.run(["uv", "pip", "install", "-q", "--python", exe, "--only-binary", ":all:", *items],
                              env=uv if dated else os.environ, capture_output=True, text=True, timeout=600).returncode == 0

    name = project.split("/")[1]
    name = NAMES.get(name.lower(), name)
    if not install(COMMON):
        for c in COMMON:
            install([c])
    install([name])
    items = [i for i in wanted(repo, case["sha"]) if not re.match(r"^(%s)\b" % re.escape(name), i, re.I)]
    # All at once when it works; otherwise halve, so one bad name does not lose the rest.
    def attempt(rows, depth=0):
        if not rows or install(rows):
            return
        if len(rows) > 1 and depth < 7:
            attempt(rows[:len(rows) // 2], depth + 1)
            attempt(rows[len(rows) // 2:], depth + 1)
        elif len(rows) == 1:                            # no wheel that old: take the oldest reachable one, a newer wheel
            install([re.split(r"[<>=!~; ]", rows[0])[0]], dated=False)
    attempt(items)
    done.write_text("ok")
    return exe


def mend(exe: str, log: str, when: int) -> bool:
    """Install what the tests could not import, or drop a pytest plugin too old for this pytest. True when something changed."""
    broken = re.search(r"site-packages/(pytest_\w+)[./]", log)
    missing = [m for m in re.findall(r"No module named '([\w]+)", log) if not m.startswith("_")]
    if broken and ("ImportError" in log or "_pytest" in log or "AttributeError" in log):
        name = broken[1].replace("_", "-")
        gone = subprocess.run(["uv", "pip", "uninstall", "-q", "--python", exe, name], capture_output=True, text=True)
        return gone.returncode == 0 and "warning" not in gone.stderr.lower()
    for name in dict.fromkeys(missing):
        name = {"yaml": "pyyaml", "git": "gitpython", "attr": "attrs", "dateutil": "python-dateutil", "PIL": "pillow"}.get(name, name)
        limit = time.strftime("%Y-%m-%d", time.gmtime(min(when + 45 * 86400, time.time())))
        for env in ({**os.environ, "UV_EXCLUDE_NEWER": limit}, dict(os.environ)):
            if subprocess.run(["uv", "pip", "install", "-q", "--python", exe, "--only-binary", ":all:", name], capture_output=True, env=env).returncode == 0:
                return True
    if ("argparsing.py" in log or "argparse.py" in log) and not Path(exe).with_name("mended").exists():
        Path(exe).with_name("mended").touch()           # a plugin and a pytest from different years
        return subprocess.run(["uv", "pip", "install", "-q", "-U", "--python", exe, "--only-binary", ":all:", "pytest", "pytest-asyncio", "pytest-xdist", "pytest-cov", "pytest-forked", "pytest-mock"],
                              capture_output=True).returncode == 0
    return False


SETTINGS = {"replay_seconds": 25, "variations": 12, "inputs_per_function": 8}


def one(project: str, case: dict, repos: Path, work: Path, out: Path) -> dict:
    repo = repos / project.replace("/", "_").lower()
    target = out / f"{project.replace('/', '_').lower()}-{case['sha'][:12]}.json"
    if target.exists():
        return json.loads(target.read_text())
    row = {"project": project, **case}
    try:
        exe = environment(repo, project, case, work / "envs")
        for _ in range(4):
            report = run_check(repo, case["sha"] + "^1", case["sha"], python=exe, seconds=90, limit=5, settings=SETTINGS, jobs=2,
                               evidence=target.with_suffix(".pickle.gz") if case["half"] == "tune" else None)
            if ran({"report": report.as_dict()}) or not mend(exe, str(report.counts.get("log", "")), case["date"]):
                break
        row["report"] = report.as_dict()
    except Exception as exc:  # noqa: BLE001 - a case that cannot run is counted, not hidden
        row["failed"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    part = target.with_suffix(".part")
    part.write_text(json.dumps(row, indent=1))
    part.replace(target)                                # never a half-written result
    return row


def ran(row: dict) -> bool:
    return row.get("report", {}).get("counts", {}).get("tests passing on the old code", 0) > 0


def table(rows: list) -> str:
    lines = []
    for label in ("undone", "regression", "kept"):
        mine = [r for r in rows if r["label"] == label]
        good = [r for r in mine if ran(r)]
        blocked = [r for r in good if r["report"]["block"]]
        lines.append(f"{label:11s} {len(mine):4d} cases, {len(good):4d} could be run, {len(blocked):4d} blocked, {len(good) - len(blocked):4d} let through")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cases", type=Path, help="cases.jsonl, written once by freeze.py")
    ap.add_argument("repos", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--half", choices=("tune", "sealed"), required=True)
    ap.add_argument("--open-sealed", action="store_true")
    ap.add_argument("--envs-only", action="store_true", help="install packages, run nothing")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--only", nargs="*", help="project names")
    ap.add_argument("--first", type=int, default=0, help="only the first N cases, in the frozen mixed order")
    ap.add_argument("--tag", default="", help="results folder suffix")
    a = ap.parse_args()
    if a.half == "sealed" and not (a.open_sealed or a.envs_only):
        ap.error("the sealed half is scored once; pass --open-sealed when the check is final")
    out = a.work / f"results-{a.half}{a.tag}"
    out.mkdir(parents=True, exist_ok=True)
    (a.work / "envs").mkdir(exist_ok=True)
    rows = [json.loads(line) for line in a.cases.read_text().splitlines()]
    jobs = [(r["project"], r) for r in rows if r["half"] == a.half and half(r["project"]) == a.half and (not a.only or r["project"] in a.only)]
    if a.envs_only:
        for project, case in jobs:
            try:
                environment(a.repos / project.replace("/", "_").lower(), project, case, a.work / "envs")
            except Exception as exc:  # noqa: BLE001
                print("environment failed:", project, type(exc).__name__)
        return 0
    jobs.sort(key=lambda j: j[1]["sha"])                # mix projects, so a partial run is still a fair sample
    jobs = jobs[:a.first or None]
    # Environments first, one at a time per project, then the checks.
    rows = []
    left = collections.Counter(p for p, _ in jobs)
    lock = threading.Lock()

    def step(job):
        if shutil.disk_usage(a.work).free < 4 * 2 ** 30:
            raise SystemExit("less than 4 GB of disk left; stopped")
        row = one(*job, a.repos, a.work, out)
        with lock:
            left[job[0]] -= 1
            if not left[job[0]]:                        # the project's last case: its environments are not needed again
                for env in (a.work / "envs").glob(job[0].replace("/", "_").lower() + "-20*"):
                    shutil.rmtree(env, ignore_errors=True)
            if sum(left.values()) % 8 == 0:
                subprocess.run(["uv", "cache", "clean", "-q"], capture_output=True)
        return row

    with ThreadPoolExecutor(a.workers) as pool:
        for row in pool.map(step, jobs):
            rows.append(row)
            if a.half == "tune":
                r = row.get("report", {})
                print(row["label"], row["project"], row["sha"][:10], "ran" if ran(row) else "NOT RUN", r.get("answer", row.get("failed", "")[:80]),
                      "BLOCK" if r.get("block") else "", [f["code"] for f in r.get("findings", [])], r.get("seconds"), flush=True)
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
