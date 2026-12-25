import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402
import compare  # noqa: E402

ALL = ["old", "plain", "new"]
TASKS = [f"t{i}" for i in range(7)]


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RESULTS_DIR", tmp_path)
    return compare.State("x")


def attempt(version, task, resolved=False, invalid=False, requests=4, round_=1):
    return {"version": version, "round": round_, "id": task, "resolved": resolved, "invalid": invalid,
            "requests": requests, "seconds": 60}


def test_every_batch_goes_through_all_versions_and_nobody_always_starts(state):
    todo = compare.plan(state, ALL, 1, TASKS)
    assert [(v, len(t)) for _, v, t in todo] == [
        ("old", 5), ("plain", 5), ("new", 5), ("plain", 2), ("new", 2), ("old", 2)]


def test_it_goes_on_where_it_stopped_and_redoes_what_quota_cut_short(state):
    state.add([attempt("old", t) for t in TASKS[:4]] + [attempt("old", "t4", invalid=True)])
    state.save()
    todo = compare.plan(compare.State("x"), ["old"], 1, TASKS)
    assert todo == [(1, "old", ["t4"]), (1, "old", ["t5", "t6"])]


def test_a_task_that_never_scores_is_given_up_after_three_tries(state):
    state.add([attempt("old", "t0", invalid=True)] * 3)
    assert compare.plan(state, ["old"], 1, ["t0"]) == []


def test_measured_costs_replace_the_guess(state):
    assert state.per_task("new") == compare.FIRST_GUESS["new"]
    state.add([attempt("new", t, requests=8) for t in TASKS])
    assert state.per_task("new") == 8


def test_the_report_counts_only_what_all_versions_did(state):
    state.add([attempt("old", "t0"), attempt("old", "t1", resolved=True), attempt("old", "t2", resolved=True),
               attempt("new", "t0", resolved=True), attempt("new", "t1", resolved=True)])
    text = compare.report(state, ["old", "new"])
    assert text.startswith("2 task runs done by all of")
    assert "new solved 1 that old did not, and missed 0 that old solved" in text


def test_the_key_never_reaches_the_results_file(state, monkeypatch):
    monkeypatch.setenv("BENCH_LLM_API_KEY", "sk-secret")
    state.add([{**attempt("old", "t0"), "log_tail": "used sk-secret here"}])
    state.save()
    assert "sk-secret" not in state.path.read_text()


def test_heldout_tasks_are_refused():
    heldout = next(p.parent.name for p in common.TASKS_DIR.glob("*/task.json")
                   if json.loads(p.read_text())["split"] == "heldout")
    proc = subprocess.run([sys.executable, str(common.BENCH / "compare.py"), "--task", heldout],
                          capture_output=True, text=True)
    assert proc.returncode == 2 and "held-out" in proc.stderr


def test_one_command_reads_the_key_from_bitwarden_and_never_shows_it(tmp_path):
    """first-comparison.sh with stand-ins for bw, its session script, the venv's
    python and caffeinate: what it runs, in which order, and with which key."""
    home, bin_, repo = tmp_path / "home", tmp_path / "bin", tmp_path / "repo"
    session = home / ".agents/skills/custom/bitwarden-cli/scripts/bw-session.sh"
    calls = tmp_path / "calls"

    def script(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/bash\n" + body)
        path.chmod(0o755)

    script(session, "echo session-1\n")
    script(bin_ / "bw", '[ "$BW_SESSION" = session-1 ] && [ "$*" = "get item OmniRoute / openrouter" ] || exit 1\n'
                        'printf \'{"notes": "URL=x\\\\nAPI_KEY=sk-from-vault\\\\nOTHER=1"}\\n\'\n')
    script(repo / ".venv-compare/bin/python",
           f'echo "${{BENCH_LLM_API_KEY:-nokey}} $*" >> {calls}\n')
    script(repo / "bench/first-comparison.sh", (common.BENCH / "first-comparison.sh").read_text())
    git = "git -c user.name=t -c user.email=t@t"
    subprocess.run(f"git init -q . && {git} commit -q --allow-empty -m x", shell=True, cwd=repo, check=True)
    env = {"PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(home)}
    cmd = ["bash", str(repo / "bench/first-comparison.sh"), "--runs", "2"]

    said_no = subprocess.run(cmd, input="n\n", capture_output=True, text=True, env=env)
    assert said_no.returncode == 0 and "Nothing was sent" in said_no.stdout
    assert "bench/run.py" not in calls.read_text()

    calls.unlink()
    proc = subprocess.run([*cmd, "--yes"], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
    ran = [line for line in calls.read_text().splitlines() if "bench/" in line]
    assert ran == ["nokey bench/compare.py --runs 2",
                   "nokey bench/run.py --mode gold --split smoke --no-row",
                   "sk-from-vault bench/compare.py --runs 2 --go"]
    kept = [p for p in repo.rglob("*") if p.is_file() and "sk-from-vault" in p.read_text(errors="replace")]
    assert "sk-from-vault" not in proc.stdout + proc.stderr and not kept
