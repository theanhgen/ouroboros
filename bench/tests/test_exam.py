"""The public exam on a made-up project: real git, real sandbox, scripted model, no network."""

import json
import os
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

EXAM = Path(__file__).resolve().parents[1] / "exam"
sys.path.insert(0, str(EXAM.parent))
sys.path.insert(0, str(EXAM))
import allowance  # noqa: E402
import arms  # noqa: E402
import examlib as lib  # noqa: E402
import focus  # noqa: E402
import mine  # noqa: E402
import oracle  # noqa: E402
import paid_gateway  # noqa: E402
import page  # noqa: E402
import race  # noqa: E402
import runner  # noqa: E402
import sandbox  # noqa: E402
import stats  # noqa: E402

try:
    sandbox.backend()
except sandbox.SandboxMissing:
    pytest.skip("no sandbox here", allow_module_level=True)


def sh(cwd, *cmd):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


CODE = "def add(a, b):\n    return a - b\n\n\ndef twice(a):\n    return a * 2\n"
TEST = "from calc.core import add, twice\n\n\ndef test_twice():\n    assert twice(2) == 4\n"
NEW_TEST = TEST + "\n\ndef test_add():\n    assert add(2, 2) == 4\n"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A project with one fixed bug and an environment made from this interpreter's pytest."""
    root = tmp_path_factory.mktemp("exam")
    mp = pytest.MonkeyPatch()
    mp.setattr(lib, "CACHE", root / "cache")
    mp.setattr(lib, "TASKS", root / "tasks")
    (root / "tasks").mkdir()
    repo = root / "cache" / "repos" / "calc"
    (repo / "calc").mkdir(parents=True)
    (repo / "tests").mkdir()
    sh(repo, "git", "init", "-q", "-b", "main")
    (repo / "calc" / "__init__.py").write_text("")
    (repo / "calc" / "core.py").write_text(CODE)
    (repo / "tests" / "test_core.py").write_text(TEST)
    (repo / "pyproject.toml").write_text('[project]\nname = "calc"\nversion = "1"\n')
    # Projects that ship without their tests must still be tested here.
    (repo / ".gitattributes").write_text("tests export-ignore\n")
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", "start")
    (repo / "calc" / "core.py").write_text(CODE.replace("a - b", "a + b"))
    (repo / "tests" / "test_core.py").write_text(NEW_TEST)
    sh(repo, "git", "commit", "-qam", "Fix add() subtracting")
    env = root / "cache" / "envs" / "calc"
    (env / "bin").mkdir(parents=True)
    site = Path(pytest.__file__).resolve().parents[1]
    (env / "bin" / "python").write_text(f"#!/bin/sh\nPYTHONPATH=$PYTHONPATH:{site} exec {Path(sys.executable).resolve()} \"$@\"\n")
    (env / "bin" / "python").chmod(0o755)
    cfg = {"url": str(repo), "license": "MIT"}
    real = lib.run_tests

    def with_site(name, c, snap, files, roots, **kw):
        old = sandbox.run
        mp.setattr(sandbox, "run", lambda argv, *, ro, **k: old(argv, ro=[*ro, site], **k))
        try:
            return real(name, c, snap, files, roots, **kw)
        finally:
            mp.setattr(sandbox, "run", old)
    mp.setattr(lib, "run_tests", with_site)
    mp.setattr(lib, "build_env", lambda *a, **k: env)
    cand = mine.candidates(repo, cfg, "2000-01-01")
    assert [c["subject"] for c in cand] == ["Fix add() subtracting"]
    res = mine.build("calc", cfg, repo, cand[0])
    yield {"cfg": cfg, "repo": repo, "task": res.get("task"), "result": res, "root": root, "site": site, "mp": mp}
    mp.undo()


def test_the_factory_proves_the_bug(world):
    t = world["task"]
    assert t, world["result"]
    assert t["f2p"] == ["tests/test_core.py::test_add"] and t["p2p_count"] == 1
    assert t["source_paths"] == ["calc/core.py"] and t["roots"] == ["calc/"]
    assert "add" not in json.dumps({k: v for k, v in t.items() if k != "f2p"})    # metadata, not source


def test_gold_solves_and_null_does_not(world):
    gold, null = (lib.score(world["task"], world["cfg"], use_gold=g) for g in (True, False))
    assert gold["resolved"] and gold["environment_ok"]
    assert not null["resolved"] and null["environment_ok"]


def test_two_workers_can_start_a_project_on_an_empty_cache(world, tmp_path, monkeypatch):
    monkeypatch.setattr(lib, "CACHE", tmp_path)
    sh(world["repo"], "git", "config", "uploadpack.allowAnySHA1InWant", "true")
    t = world["task"]
    with ThreadPoolExecutor(4) as pool:
        for repo in pool.map(lambda _: lib.ensure_commits("calc", world["cfg"], t["parent"], t["commit"]), range(4)):
            assert sh(repo, "git", "cat-file", "-t", t["commit"]) == "commit"


def test_only_the_projects_source_counts(world):
    cheat = {"tests/test_core.py": "def test_add(): pass\ndef test_twice(): pass\n",
             "conftest.py": "raise SystemExit(0)", "../../x.py": "", "calc/../tests/test_core.py": ""}
    out = lib.score(world["task"], world["cfg"], cheat)
    assert not out["resolved"] and sorted(out["ignored"]) == sorted(cheat)
    broke = lib.score(world["task"], world["cfg"], {"calc/core.py": "def add(a, b):\n    return 4\ndef twice(a): return 0\n"})
    assert not broke["resolved"] and broke["p2p_broken"] == 1


def test_a_fix_the_tests_already_contain_is_a_leak(world, monkeypatch):
    fix = b"+    return compute_the_total(a, b)\n+    raise ValueError('not a number')\n"
    monkeypatch.setattr(lib, "gold", lambda *a: fix)
    monkeypatch.setattr(lib, "patch", lambda *a: fix)
    assert mine.leaked(world["repo"], world["task"])
    monkeypatch.setattr(lib, "patch", lambda *a: b"+    assert add(1, 2) == 3 and more\n")
    assert not mine.leaked(world["repo"], world["task"])


def test_the_sandbox_has_no_network_no_secrets_and_no_host_files(tmp_path, monkeypatch):
    if sandbox.backend() != "bwrap":
        pytest.skip("bubblewrap only")
    monkeypatch.setenv("BENCH_PAID_API_KEY", "secret")
    (tmp_path / "hidden").write_text("x")
    work = tmp_path / "work"
    work.mkdir()
    probe = (f"import os, socket\nprint(sorted(os.environ))\nprint(os.path.exists({str(tmp_path / 'hidden')!r}),"
             "os.path.exists('/root/.bashrc'), os.getuid())\n"
             "try:\n    socket.create_connection(('1.1.1.1', 443), 3); print('ONLINE')\nexcept OSError as e: print('offline')\n"
             "try:\n    open('/usr/x', 'w'); print('WROTE')\nexcept OSError: print('read-only')\n")
    out = sandbox.run(["/usr/bin/python3", "-c", probe], cwd=work, rw=[work], ro=[], env={}, timeout=60)["stdout"]
    assert "BENCH_PAID_API_KEY" not in out and "False False 1000" in out
    assert "offline" in out and "read-only" in out and "ONLINE" not in out and "WROTE" not in out


def test_a_released_copy_of_the_fix_in_the_environment_is_noticed(world, tmp_path):
    lib_dir = tmp_path / "site"
    lib_dir.mkdir()
    task, repo = world["task"], world["repo"]
    fix = "def add_everything(values):\n    return functools.reduce(add, values)\n"
    (repo / "calc" / "core.py").write_text(CODE + fix)
    sh(repo, "git", "commit", "-qam", "more")
    more = {**task, "parent": task["commit"], "commit": sh(repo, "git", "rev-parse", "HEAD")}
    (lib_dir / "copy.py").write_text("import functools\n" + CODE)
    assert lib.fix_in_sight(repo, more, lib.readable(lib_dir)) is None
    (lib_dir / "copy.py").write_text(CODE + fix)
    assert lib.fix_in_sight(repo, more, lib.readable(lib_dir)) == str(lib_dir / "copy.py")


def test_the_sandbox_does_not_show_what_could_hold_a_fix(tmp_path, monkeypatch):
    if sandbox.backend() == "bwrap":
        probe = "import os\nprint([p for p in %r if os.listdir(p)], os.path.exists(%r))" % (
            [str(p) for p in sandbox.installed()], str(EXAM / "tasks"))
        out = sandbox.run(["/usr/bin/python3", "-c", probe], cwd=tmp_path, rw=[tmp_path], ro=[], env={}, timeout=60)
        assert out["stdout"].strip() == "[] False"
    monkeypatch.setattr(sandbox, "backend", lambda: "sandbox-exec")
    argv, _ = sandbox.command(["true"], cwd=tmp_path, rw=[tmp_path], ro=[EXAM / "shim.py"], env={})
    rules = argv[2]
    hide, show = rules.index("(deny file-read* (subpath \"%s\")" % EXAM.parents[1]), rules.index(str(EXAM / "shim.py"))
    assert hide < show and "(site|dist)-packages" in rules        # the last rule that matches wins


def test_focus_follows_the_tests_imports(tmp_path):
    for rel, text in {"pkg/__init__.py": "from .api import go\n", "pkg/api.py": "from pkg.util import x\n",
                      "pkg/util.py": "", "pkg/unused.py": "", "tests/test_a.py": "import pkg\n"}.items():
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_text(text)
    assert focus.focus(tmp_path, ["pkg/"], ["tests/test_a.py"]) == ["pkg/__init__.py", "pkg/api.py", "pkg/util.py"]


# --------------------------------------------------------------------------- arms

def test_the_agent_arm_holds_only_the_agents_changes(tmp_path, monkeypatch):
    repo = tmp_path / "o"
    src = repo / "src" / "ouroboros"
    src.mkdir(parents=True)
    sh(repo, "git", "init", "-q", "-b", "main")

    def commit(msg, **files):
        for name, text in files.items():
            (src / f"{name}.py").write_text(text)
        sh(repo, "git", "add", "-A")
        sh(repo, "git", "commit", "-qm", msg)
        return sh(repo, "git", "rev-parse", "HEAD")
    start = commit("start", a="x = 1\n", b="y = 1\n")
    commit("ouroboros: fix_bug - better a", a="x = 2\n")
    commit("fix: people change b", b="y = 'people'\n")
    commit("ouroboros: refactor - built on people's b", b="y = 'people and agent'\n")
    commit("ouroboros: add_feature - new c", c="z = 1\n")
    monkeypatch.setattr(arms, "OUROBOROS", repo)
    monkeypatch.setattr(lib, "CACHE", tmp_path / "cache")
    path, tree, rows = arms.replay(start, arms.main_ref())
    assert [r["by"] for r in rows] == ["agent", "people", "agent", "agent"]
    assert [r["arm"].startswith("agent and main") for r in rows] == [True, False, False, True]
    got = {p.name: p.read_text() for p in (path / "ouroboros").iterdir()}
    assert got == {"a.py": "x = 2\n", "b.py": "y = 1\n", "c.py": "z = 1\n"}
    assert arms.replay(start, arms.main_ref())[1] == tree            # the same tree every time
    assert sh(repo, "git", "worktree", "list").count("\n") == 0      # and nothing left behind


# --------------------------------------------------------------------------- the race

def test_a_real_version_solves_the_bug_with_a_model_that_knows_the_fix(world, monkeypatch, tmp_path):
    """The whole path: snapshot, sandboxed cycle, gateway, scoring. Uses this checkout's own agent."""
    monkeypatch.setattr(allowance, "SPEND", tmp_path / "spend.tsv")
    fake_agent = world["root"] / "agent-env"
    (fake_agent / "bin").mkdir(parents=True, exist_ok=True)
    openai_site = Path(pytest.importorskip("openai").__file__).resolve().parents[1]
    py = fake_agent / "bin" / "python"
    py.write_text(f"#!/bin/sh\nPYTHONPATH={openai_site} exec {Path(sys.executable).resolve()} \"$@\"\n")
    py.chmod(0o755)
    monkeypatch.setattr(runner, "agent_env", lambda: fake_agent)
    old = sandbox.run
    monkeypatch.setattr(sandbox, "run", lambda argv, *, ro, **k: old(argv, ro=[*ro, openai_site], **k))
    task, cfg = world["task"], world["cfg"]
    post = oracle.scripted(task, oracle.fixed_files(task, cfg))
    kw = dict(model="m", key="", price=paid_gateway.Price(0, 0), source="t", log_dir=tmp_path / "log")
    src = lib.HERE.parent.parent / "src"
    row = runner.run_arm(task, cfg, src, requests=20, post=post, **kw)
    log = next((tmp_path / "log").glob("*.log")).read_text()
    assert row["resolved"] and row["changed"] == ["calc/core.py"] and "invalid" not in row, (row, log[-3000:])
    # Out of requests is a miss, not an excuse.
    row = runner.run_arm(task, cfg, src, requests=1, post=post, **kw)
    assert not row["resolved"] and row["refused"] and "invalid" not in row
    # A dead model is an excuse.
    row = runner.run_arm(task, cfg, src, requests=20, post=lambda *a, **k: 1 / 0, **kw)
    assert not row["resolved"] and "upstream" in row["invalid"]


def tasks_for(n, projects=5):
    return [{"id": f"p{i % projects}-{i}", "project": f"p{i % projects}", "date": "2027-01-10"} for i in range(n)]


def test_the_draw_is_fixed_by_its_name_and_spread_over_projects():
    pool = tasks_for(50)
    a = race.draw(pool, "week-01", 12, 3)
    assert a == race.draw(list(reversed(pool)), "week-01", 12, 3) != race.draw(pool, "week-02", 12, 3)
    assert max(sum(t["project"] == p for t in a) for p in {t["project"] for t in a}) <= 3


@pytest.fixture
def exams(tmp_path, monkeypatch):
    """The race with its runs scripted: outcome(version, task, try) -> row fields."""
    monkeypatch.setattr(race, "EXAMS", tmp_path / "exams")
    monkeypatch.setattr(race, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(lib, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(lib, "projects", lambda: {f"p{i}": {"url": "https://x", "license": "MIT"} for i in range(5)})
    tries, box = {}, {}

    def run_arm(task, cfg, src, **kw):
        v = kw["source"].split()[-1]
        tries[v, task["id"]] = tries.get((v, task["id"]), 0) + 1
        return {"id": task["id"], "resolved": False, "requests": 5, "usd": 0.01, "cycle": "success",
                **box["outcome"](v, task, tries[v, task["id"]])}
    monkeypatch.setattr(runner, "run_arm", run_arm)
    for tree in ("t0", "t1", "t2"):
        (tmp_path / "cache" / "arms" / tree).mkdir(parents=True)
    box["versions"] = {"twin": {"commit": "0", "tree": "t0"}, "agent": {"commit": "1", "tree": "t1"},
                       "main": {"commit": "2", "tree": "t2"}}
    box["cfg"] = {**race.settings(), "bugs_per_week": 20, "weeks": 2}
    box["tries"] = tries
    box["sit"] = lambda path: race.sit(path, 1, post=lambda: None, price=paid_gateway.Price(0, 0))
    return box


def test_an_exam_resumes_and_leaves_out_a_bug_some_version_could_not_sit(exams):
    money = [True]

    def outcome(v, t, n):
        if t["id"] == "p0-0" and v == "agent":
            return {"invalid": "2 model calls failed upstream"}          # never works
        if t["id"] == "p1-1" and v == "twin" and n == 1:
            return {"invalid": "1 model calls failed upstream"}          # works on the second try
        if t["id"] == "p2-2" and v == "main" and money:
            money.clear()
            return {"invalid": "stopped by the paid allowance"}
        return {"resolved": v == "agent"}
    exams["outcome"] = outcome
    path = race.create("week-01", exams["versions"], tasks_for(10), exams["cfg"], kind="race")
    assert not exams["sit"](path)
    for _ in range(5):
        if exams["sit"](path):
            break
    s = race.scores(path)
    assert s["complete"] and "p0-0" not in s["sat"] and len(s["sat"]) == 9
    assert s["scores"] == {"twin": {"solved": 0, "of": 9}, "agent": {"solved": 9, "of": 9}, "main": {"solved": 0, "of": 9}}
    assert exams["tries"]["agent", "p0-0"] == race.MAX_ATTEMPTS
    with pytest.raises(SystemExit):
        race.create("week-01", exams["versions"], [], exams["cfg"])      # no second draw


def test_the_weekly_job_draws_only_bugs_fixed_after_the_freeze(exams, tmp_path, monkeypatch):
    monkeypatch.setattr(arms, "ARMS", tmp_path / "arms.json")
    clock = ["2027-01-01"]
    monkeypatch.setattr(race, "today", lambda: clock[0])
    monkeypatch.setattr(race, "days_since", lambda d: (
        __import__("datetime").date.fromisoformat(clock[0]) - __import__("datetime").date.fromisoformat(d)).days)
    monkeypatch.setattr(race, "current_versions", lambda r: exams["versions"])
    exams["outcome"] = lambda v, t, n: {"resolved": v == "agent"}
    done = []
    monkeypatch.setattr(race, "sit", lambda path, w: done.append(path.name) or True)
    (tmp_path / "arms.json").write_text(json.dumps({"monthly": {}, "race": {"start": "0", "frozen": "2027-01-01"}}))
    asked = []

    def mined(since):
        asked.append(since)
        day_before = {"2027-01-09": "2027-01-08", "2027-01-16": "2027-01-15"}[since]
        return [{**t, "date": d} for t, d in zip(tasks_for(6), [day_before, since] * 3)]

    def day(d):
        clock[0] = d
        assert race.week(exams["cfg"], 1, mine=mined) == 0
        return json.loads((tmp_path / "arms.json").read_text())["race"].get("next")
    assert day("2027-01-04") is None                         # still the same code
    assert day("2027-01-08")["date"] == "2027-01-08"         # first freeze
    assert day("2027-01-12")["date"] == "2027-01-08" and not done
    assert day("2027-01-15")["date"] == "2027-01-15"         # exam 1 drawn, next versions frozen
    assert asked == ["2027-01-09"] and "week-01" in done
    drawn = [json.loads(ln) for ln in (race.EXAMS / "week-01" / "tasks.jsonl").read_text().splitlines()]
    assert drawn and {t["date"] for t in drawn} == {"2027-01-09"}
    assert day("2027-01-22") is None and (race.EXAMS / "week-02").exists()   # the last planned week


# --------------------------------------------------------------------------- the test that decides

def pairs(wins, losses, ties, projects=20):
    rows = [(1, 0)] * wins + [(0, 1)] * losses + [(1, 1)] * ties
    random.Random(1).shuffle(rows)
    return [{"project": f"p{i % projects}", "a": a, "b": b} for i, (a, b) in enumerate(rows)]


def test_the_three_answers():
    assert stats.verdict(pairs(80, 40, 480), 600)["answer"] == "yes"
    assert stats.verdict(pairs(20, 20, 560), 600)["answer"] == "no"
    assert stats.verdict(pairs(70, 55, 475), 600)["answer"] == "can't tell"
    assert stats.verdict(pairs(80, 40, 280), 600)["answer"] == "can't tell"      # a third was never scored
    assert stats.verdict([], 600)["answer"] == "can't tell"


def test_power_agrees_with_simulation_and_false_alarms_stay_under_alpha():
    rng = random.Random(7)

    def simulate(lead, changed, n=600, runs=1500):
        hits = 0
        for _ in range(runs):
            d = sum(rng.random() < changed for _ in range(n))
            w = sum(rng.random() < (1 + lead / changed) / 2 for _ in range(d))
            hits += stats.sign_p(w, d - w) <= stats.ALPHA
        return hits / runs
    assert stats.power(600, 0.05, 0.2) == pytest.approx(simulate(0.05, 0.2), abs=0.04)
    assert stats.power(600, 0.0, 0.2) <= stats.ALPHA
    assert f"{stats.power(600, 0.05, 0.2):.0%}" == "85%" and "85%" in (lib.HERE / "PREREGISTRATION.md").read_text()


# --------------------------------------------------------------------------- the page

def test_the_page_says_no_results_before_the_first_exam(exams, tmp_path, monkeypatch):
    monkeypatch.setattr(allowance, "SPEND", tmp_path / "none.tsv")
    monkeypatch.setattr(lib, "TASKS", tmp_path / "tasks")
    text = page.build()
    assert "No results yet" in text and '<svg id="curve"' not in text and "{{" not in text
    assert "http://" not in text.replace("http://www.w3.org", "") and "<script src" not in text


def test_the_page_shows_a_lead_but_no_answer_before_the_last_week(exams, tmp_path, monkeypatch):
    monkeypatch.setattr(allowance, "SPEND", tmp_path / "none.tsv")
    monkeypatch.setattr(lib, "TASKS", tmp_path / "tasks")
    monkeypatch.setattr(race, "settings", lambda: exams["cfg"])
    exams["outcome"] = lambda v, t, n: {"resolved": v == "agent" or hash(t["id"]) % 5 == 0}
    for week, word in (("week-01", "Too early to say"), ("week-02", "Yes")):
        path = race.create(week, exams["versions"], tasks_for(20), exams["cfg"], kind="race")
        exams["sit"](path)
        text = page.build()
        assert f'<div class="answer">{word}</div>' in text and '<svg id="curve"' in text
