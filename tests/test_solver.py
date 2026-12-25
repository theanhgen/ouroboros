"""The solver loop against a scripted model: every way a weak one goes wrong.

The runs here are not jailed (CI has no bubblewrap): the loop is told it is
inside one. bench/tests covers the jail and the same loop over real HTTP.
"""

import json
import subprocess
from types import SimpleNamespace as NS

import pytest

from ouroboros import improvement, jail, solver, solver_tools
from ouroboros.config import SafetyConfig
from ouroboros.improvement import ImprovementTask
from ouroboros.solver_protocol import make_action, parse_text, render

CALC = '''"""Sums."""


def total(items):
    """The sum of items; 0 for none."""
    result = 0
    for item in items[1:]:
        result += item
    return result


def mean(items):
    """The average of items; 0.0 for none."""
    return total(items) / len(items)
'''
TEST = '''from ouroboros.calc import total


def test_total():
    assert total([1, 2, 3]) == 6


def test_total_of_nothing():
    assert total([]) == 0
'''
FIXED = CALC.replace("items[1:]", "items")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv(jail.IN_JAIL_ENV, "1")
    monkeypatch.setattr(jail, "available", lambda: False)
    monkeypatch.setattr(solver_tools, "_test_workers", lambda: 0)
    monkeypatch.setattr(solver, "_LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(solver.time, "sleep", lambda s: None)
    monkeypatch.setattr(solver.Solver, "_wait", lambda self, s: self.events.append(f"waited {s:.0f}"))
    root = tmp_path / "repo"
    (root / "src" / "ouroboros").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "bench").mkdir()
    (root / "src/ouroboros/__init__.py").write_text("")
    (root / "src/ouroboros/config.py").write_text("LIMIT = 3\n")
    (root / "src/ouroboros/calc.py").write_text(CALC)
    (root / "tests/test_calc.py").write_text(TEST)
    (root / "bench/gold.patch").write_text("the answer\n")
    subprocess.run("git init -q && git add -A && git -c user.name=t -c user.email=t@t commit -qm x",
                   shell=True, cwd=root, check=True)
    return root


def text(content, finish="stop"):
    return NS(choices=[NS(finish_reason=finish, message=NS(content=content, tool_calls=None))],
              usage=NS(prompt_tokens=100, completion_tokens=10))


def calls(*items, say=None, finish="tool_calls"):
    made = [NS(id=f"x{i}", function=NS(name=n, arguments=a if isinstance(a, str) else json.dumps(a)))
            for i, (n, a) in enumerate(items)]
    return NS(choices=[NS(finish_reason=finish, message=NS(content=say, tool_calls=made))],
              usage=NS(prompt_tokens=100, completion_tokens=10))


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status_code = status


class Client:
    """Answers from a script; the last turn repeats."""

    def __init__(self, *turns):
        self.turns, self.seen = list(turns), []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kwargs):
        self.seen.append(kwargs)
        turn = self.turns[min(len(self.seen), len(self.turns)) - 1]
        if isinstance(turn, Exception):
            raise turn
        return turn


FIX_CALL = ("edit", {"path": "src/ouroboros/calc.py", "old": "items[1:]", "new": "items"})
FIX_TEXT = """EDIT src/ouroboros/calc.py
<<<<<<< SEARCH
    for item in items[1:]:
=======
    for item in items:
>>>>>>> REPLACE
"""


def make(repo, client, task_type="fix_bug", red=True, model="m", files=(), **config):
    task = ImprovementTask("t1", task_type, "Fix the failing tests", list(files), "")
    cfg = SafetyConfig(enable_solver=True, **config)
    return improvement._make_solver(client, task, repo, cfg, model, red)


def run(repo, *turns, **kwargs):
    client = Client(*turns)
    engine = make(repo, client, **kwargs)
    try:
        return engine.run(), client, engine
    finally:
        engine.ws.close()


# -- the straight way ---------------------------------------------------------

def test_an_edit_that_makes_the_tests_pass_ends_the_job_without_being_asked(repo):
    report, client, _ = run(repo, calls(FIX_CALL))
    assert report.solved, report.reason
    assert report.stats["requests"] == 1
    assert [c.file_path for c in report.changes] == ["src/ouroboros/calc.py"]
    assert report.changes[0].new_content == FIXED
    assert (repo / "src/ouroboros/calc.py").read_text() == CALC  # only the copy changed


def test_the_first_prompt_holds_the_failure_the_test_and_the_outline(repo):
    _, client, _ = run(repo, calls(FIX_CALL))
    prompt = client.seen[0]["messages"][1]["content"]
    assert "assert 5 == 6" in prompt
    assert "4| def test_total():" in prompt
    assert "src/ouroboros/calc.py" in prompt


def test_text_commands_work_and_several_run_in_one_reply(repo):
    reply = f"The loop skips one.\nREAD src/ouroboros/calc.py 1-9\nGREP def total IN src\n{FIX_TEXT}TEST tests/test_calc.py\n"
    report, client, engine = run(repo, text(reply), solver_tool_mode="text")
    assert report.solved
    assert "tools" not in client.seen[0]
    results = engine.steps[0].results
    assert "7|     for item in items[1:]:" in results[0]
    assert "src/ouroboros/calc.py:4: def total(items):" in results[1]
    assert results[3].startswith("2 passed")


def test_a_native_model_that_answers_in_text_commands_is_understood(repo):
    report, client, _ = run(repo, text(FIX_TEXT))
    assert report.solved and "tools" in client.seen[0]


def test_a_failed_attempt_is_shown_in_full_and_the_next_one_counts(repo):
    wrong = ("edit", {"path": "src/ouroboros/calc.py", "old": "items[1:]", "new": "items[2:]"})
    right = ("edit", {"path": "src/ouroboros/calc.py", "old": "items[2:]", "new": "items"})
    report, client, _ = run(repo, calls(wrong), calls(right))
    assert report.solved and report.stats["requests"] == 2
    assert "assert 3 == 6" in client.seen[1]["messages"][-1]["content"]


# -- broken replies -----------------------------------------------------------

def test_broken_json_arguments_are_reported_and_not_run(repo):
    report, client, _ = run(repo, calls(("edit", '{"path": "src/ouroboros/calc.py", "old": "items[1')), calls(FIX_CALL))
    assert report.solved
    assert "not valid JSON" in client.seen[1]["messages"][-1]["content"]


def test_unknown_tool_and_missing_argument_are_answered(repo):
    report, client, _ = run(repo, calls(("bash", {"cmd": "ls"}), ("read", {})), calls(FIX_CALL))
    said = " ".join(m["content"] for m in client.seen[1]["messages"] if m["role"] == "tool")
    assert report.solved and "there is no tool 'bash'" in said and "it needs path" in said


def test_two_replies_without_an_action_switch_to_text_commands(repo):
    report, client, _ = run(repo, text("I would fix the loop."), text(""), text(FIX_TEXT))
    assert report.solved
    assert "tools" in client.seen[1] and "tools" not in client.seen[2]
    assert "READ src/ouroboros/llm.py" in client.seen[2]["messages"][0]["content"]
    assert any("switched to text" in e for e in report.stats["events"])


def test_only_empty_replies_stop_early(repo):
    report, client, _ = run(repo, text(""))
    assert not report.solved and "nothing usable 5 times" in report.reason
    assert len(client.seen) == 5


def test_a_reply_cut_off_before_any_action_is_told_to_be_short(repo):
    report, client, _ = run(repo, text("<think>let me see", finish="length"), calls(FIX_CALL))
    assert report.solved
    assert "cut off by the length limit" in client.seen[1]["messages"][-1]["content"]


def test_a_native_call_cut_in_half_is_not_run_even_if_its_json_was_closed(repo):
    half = calls(("create", {"path": "tests/test_new.py", "content": "def test_x():\n    ass"}), finish="length")
    report, client, engine = run(repo, half, calls(FIX_CALL))
    assert report.solved and "cut off inside it" in engine.steps[0].results[0]
    assert len(report.changes) == 1


def test_an_unclosed_text_edit_is_not_applied_but_the_ones_before_it_are(repo):
    cut = text("READ src/ouroboros/calc.py\n" + FIX_TEXT.replace(">>>>>>> REPLACE\n", ""), finish="length")
    report, client, engine = run(repo, cut, text(FIX_TEXT), solver_tool_mode="text")
    assert report.solved and len(engine.steps[0].results) == 1
    assert "never closed" in client.seen[1]["messages"][-1]["content"]


def test_no_choices_and_null_message_are_empty_replies(repo):
    report, _, _ = run(repo, NS(choices=None, usage=None), NS(choices=[NS(finish_reason=None, message=None)], usage=None),
                       text(FIX_TEXT))
    assert report.solved


def test_repeating_the_same_action_stops(repo):
    report, client, engine = run(repo, calls(("read", {"path": "src/ouroboros/calc.py"})))
    assert not report.solved and "repeating" in report.reason
    assert len(client.seen) == 4
    assert engine.steps[1].results[0].startswith("(the same as before")


def test_the_same_insertion_is_not_made_twice(repo):
    insert = ("edit", {"path": "src/ouroboros/calc.py", "old": "    result = 0\n", "new": "    result = 0\n    result += 0\n"})
    report, client, engine = run(repo, calls(insert))
    assert "repeating" in report.reason and len(client.seen) == 5
    assert engine.ws.text("src/ouroboros/calc.py").count("result += 0") == 1


def test_history_folds_when_it_outgrows_the_context(repo, monkeypatch):
    monkeypatch.setattr(solver, "CONTEXT_TOKENS", 4_000)
    looks = [calls(("python", {"code": f"print('line {i} ' * 200)"})) for i in range(8)]
    report, client, engine = run(repo, *looks, calls(FIX_CALL))
    assert report.solved
    assert any(s.folded for s in engine.steps)
    from ouroboros import llm
    assert all(llm._messages_tokens(c["messages"]) < 5_000 for c in client.seen)
    last = client.seen[-1]["messages"]
    # Every call still has its answer, or the gateway refuses the request.
    made = [c["id"] for m in last for c in m.get("tool_calls", [])]
    assert made == [m["tool_call_id"] for m in last if m["role"] == "tool"]


# -- broken gateways ----------------------------------------------------------

def test_a_rate_limit_is_waited_out_and_counted(repo):
    report, client, _ = run(repo, ApiError(429, "rate limited, try later"), calls(FIX_CALL))
    assert report.solved and report.stats["requests"] == 2
    assert "waited 5" in report.stats["events"]


def test_the_daily_quota_stops_at_once(repo):
    report, client, _ = run(repo, ApiError(429, "Rate limit exceeded: free-models-per-day"))
    assert not report.solved and "daily quota" in report.reason and len(client.seen) == 1


def test_a_withdrawn_model_is_replaced(repo):
    gone = ApiError(404, "No endpoints found for m:free.")
    report, client, _ = run(repo, gone, calls(FIX_CALL), model="m:free", solver_fallback_models=("n:free",))
    assert report.solved and [c["model"] for c in client.seen] == ["m:free", "n:free"]


def test_a_withdrawn_free_model_is_never_replaced_by_a_paid_one(repo):
    gone = ApiError(404, "404 This model moved, use this slug instead: vendor/m")
    report, client, _ = run(repo, gone, calls(FIX_CALL), model="vendor/m:free")
    assert not report.solved and "gone" in report.reason and len(client.seen) == 1


def test_a_model_without_tools_gets_text_commands(repo):
    report, client, _ = run(repo, ApiError(404, "No endpoints found that support tool use."), text(FIX_TEXT))
    assert report.solved and "tools" not in client.seen[1] and client.seen[1]["model"] == "m"


def test_a_context_error_shrinks_the_history(repo):
    report, client, engine = run(repo, ApiError(400, "maximum context length is 32768 tokens"), calls(FIX_CALL))
    assert report.solved and engine.context == solver.CONTEXT_TOKENS // 2 or engine.context == 24_000


def test_a_gateway_that_stays_down_ends_the_job(repo):
    report, client, _ = run(repo, ApiError(503, "upstream down"))
    assert not report.solved and "6 requests in a row" in report.reason and len(client.seen) == 6


def test_a_busy_model_gives_way_to_the_next(repo):
    busy = ApiError(429, "temporarily rate-limited upstream")
    report, client, _ = run(repo, busy, busy, busy, calls(FIX_CALL), solver_fallback_models=("n",))
    assert report.solved and client.seen[3]["model"] == "n"


def test_a_bad_key_is_not_retried(repo):
    report, client, _ = run(repo, ApiError(401, "no auth"))
    assert not report.solved and len(client.seen) == 1


# -- budgets ------------------------------------------------------------------

def test_the_request_budget_ends_the_job(repo):
    looks = [calls(("grep", {"pattern": f"x{i}"})) for i in range(10)]
    report, client, _ = run(repo, *looks, solver_max_requests=4)
    assert not report.solved and "out of requests" in report.reason and len(client.seen) == 4


def test_the_token_budget_ends_the_job(repo):
    looks = [calls(("grep", {"pattern": f"x{i}"})) for i in range(10)]
    report, client, _ = run(repo, *looks, solver_max_tokens=250)
    assert "out of tokens" in report.reason and len(client.seen) == 3


def test_what_is_left_of_the_day_caps_a_job(repo):
    solver.add_requests(98)
    looks = [calls(("grep", {"pattern": f"x{i}"})) for i in range(10)]
    report, client, _ = run(repo, *looks, solver_daily_requests=100)
    assert len(client.seen) == 2


def test_the_ledger_forgets_other_days(repo):
    solver._LEDGER.write_text(json.dumps({"2020-01-01": 900}))
    assert solver.requests_today() == 0
    solver.add_requests(3)
    assert solver.requests_today() == 3


# -- what it may not do -------------------------------------------------------

def test_forbidden_outside_and_unparseable_edits_are_refused(repo):
    tries = calls(("edit", {"path": "src/ouroboros/config.py", "old": "3", "new": "9"}),
                  ("create", {"path": "../evil.py", "content": "x = 1"}),
                  ("create", {"path": "/etc/cron.d/x", "content": "x"}),
                  ("create", {"path": "src/ouroboros/new.py", "content": "import socket\n"}),
                  ("edit", {"path": "src/ouroboros/calc.py", "old": "result = 0", "new": "result = ("}))
    report, _, engine = run(repo, tries, calls(FIX_CALL))
    assert all(r.startswith("error:") for r in engine.steps[0].results), engine.steps[0].results
    assert report.solved and len(report.changes) == 1


def test_existing_tests_may_not_be_changed_to_pass(repo):
    cheat = calls(("edit", {"path": "tests/test_calc.py", "old": "== 6", "new": "== 5"}),
                  ("create", {"path": "tests/conftest.py", "content": "x = 1\n"}))
    report, _, engine = run(repo, cheat, calls(FIX_CALL))
    assert "may not be changed" in engine.steps[0].results[0]
    assert "conftest" in engine.steps[0].results[1]
    assert report.solved and len(report.changes) == 1


def test_a_fix_that_breaks_another_test_is_sent_back(repo):
    (repo / "tests/test_mean.py").write_text(
        "from ouroboros.calc import total\n\ndef test_tail():\n    assert total([0, 5]) == 5\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    hack = ("edit", {"path": "src/ouroboros/calc.py", "old": "    result = 0\n",
                     "new": "    result = items[0] if items and items[0] == 1 else 0\n    if items == [0, 5]:\n        return 4\n"})
    undo = ("undo", {"path": "all"})
    report, client, _ = run(repo, calls(hack), calls(undo, FIX_CALL))
    assert "fail now: tests/test_mean.py::test_tail" in client.seen[1]["messages"][-1]["content"]
    assert report.solved


def test_one_bug_fixed_beside_an_unrelated_one_is_kept(repo):
    """Dev task b53517f3: a second test fails there for a reason no allowed file can mend."""
    (repo / "tests/test_other.py").write_text("def test_other():\n    assert False, 'not in this repository'\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    report, client, _ = run(repo, calls(FIX_CALL), calls(("give_up", {"reason": "the other is outside"})))
    assert report.solved and len(client.seen) == 2
    assert "say you are done" in client.seen[1]["messages"][-1]["content"]


def test_a_half_fixed_file_is_not_kept(repo):
    half = ("edit", {"path": "src/ouroboros/calc.py", "old": "items[1:]", "new": "items[:-1] + [3]"})
    (repo / "tests/test_calc.py").write_text(TEST + "\n\ndef test_one():\n    assert total([7]) == 7\n")
    report, _, _ = run(repo, calls(half), calls(("give_up", {"reason": "tired"})))
    assert not report.solved


def test_too_large_a_change_is_sent_back(repo):
    big = ("edit", {"path": "src/ouroboros/calc.py", "old": "items[1:]:\n", "new": "items:\n" + "        # filler\n" * 250})
    report, client, _ = run(repo, calls(big), calls(("undo", {"path": "all"}), FIX_CALL))
    assert "Too many lines" in client.seen[1]["messages"][-1]["content"]
    assert report.solved


def test_the_answers_in_bench_are_not_in_the_copy(repo):
    report, _, engine = run(repo, calls(("read", {"path": "bench/gold.patch"}), ("grep", {"pattern": "the answer", "path": "."}),
                                        ("python", {"code": "import os; print(os.listdir('.'))"})), calls(FIX_CALL))
    read, grep, py = engine.steps[0].results
    assert "no such file" in read and "no match" in grep and "bench" not in py


def test_no_jail_no_solver(repo, monkeypatch):
    monkeypatch.delenv(jail.IN_JAIL_ENV)
    with pytest.raises(solver_tools.NoJail):
        make(repo, Client())


def test_the_children_get_no_keys(repo, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-secret")
    _, _, engine = run(repo, calls(("python", {"code": "import os; print(dict(os.environ))"})), calls(FIX_CALL))
    assert "sk-secret" not in engine.steps[0].results[0]


# -- the live case: green suite, a claimed bug --------------------------------

NEW_TEST = '''from ouroboros.calc import mean


def test_mean_of_nothing():
    """mean's docstring: "0.0 for none"."""
    assert mean([]) == 0.0
'''
MEAN_FIX = ("edit", {"path": "src/ouroboros/calc.py", "old": "    return total(items) / len(items)",
                     "new": "    return total(items) / len(items) if items else 0.0"})


@pytest.fixture
def green(repo):
    (repo / "src/ouroboros/calc.py").write_text(FIXED)
    return repo


def hunt(repo, *turns, **kwargs):
    return run(repo, *turns, red=False, files=["src/ouroboros/calc.py"], **kwargs)


def test_hunt_locks_the_source_until_a_new_test_has_failed(green):
    report, client, engine = hunt(green, calls(MEAN_FIX),
                                  calls(("create", {"path": "tests/test_mean.py", "content": NEW_TEST})),
                                  calls(MEAN_FIX))
    assert "source is locked" in engine.steps[0].results[0]
    # The test ran by itself, and its failure is what unlocked the source.
    assert "ZeroDivisionError" in client.seen[2]["messages"][-1]["content"]
    assert report.solved and report.stats["proved"] == ["tests/test_mean.py::test_mean_of_nothing"]
    assert {c.file_path for c in report.changes} == {"src/ouroboros/calc.py", "tests/test_mean.py"}


def test_hunt_does_not_take_a_passing_or_broken_test_for_a_bug(green):
    passing = NEW_TEST.replace("mean([])", "mean([0])")
    broken = "from ouroboros.calc import nothing_like_it\n\ndef test_x():\n    assert nothing_like_it()\n"
    report, client, engine = hunt(green, calls(("create", {"path": "tests/test_a.py", "content": passing})),
                                  calls(("undo", {"path": "all"}), ("create", {"path": "tests/test_a.py", "content": broken})),
                                  calls(MEAN_FIX), calls(("give_up", {"reason": "mean([]) is never called"})))
    assert "shows no bug" in client.seen[1]["messages"][-1]["content"]
    assert "does not load" in client.seen[2]["messages"][-1]["content"]
    assert "source is locked" in engine.steps[2].results[0]
    assert not report.solved and report.reason == "gave up: mean([]) is never called"


def test_hunt_cannot_turn_an_existing_test_into_the_proof(green):
    twist = ("edit", {"path": "tests/test_calc.py", "old": "== 6", "new": "== 7"})
    _, _, engine = hunt(green, calls(twist), calls(("give_up", {"reason": "no"})))
    assert "may not be changed" in engine.steps[0].results[0]


def test_hunt_done_without_a_change_is_not_done(green):
    report, client, _ = hunt(green, calls(("done", {"summary": "all good"})), calls(("give_up", {"reason": "no bug"})))
    assert "changed nothing" in client.seen[1]["messages"][-1]["content"] and not report.solved


def test_add_test_needs_done_and_a_real_gain(green):
    new = ("create", {"path": "tests/test_mean.py", "content": NEW_TEST.replace("[]", "[2, 4]").replace("0.0\n", "3.0\n")})
    report, client, _ = hunt(green, calls(new), calls(("done", {"summary": "covers mean"})), task_type="add_test")
    assert report.solved and report.summary == "covers mean" and len(client.seen) == 2


def test_resume_needs_a_new_edit_before_it_can_pass(repo):
    client = Client(calls(FIX_CALL), calls(("done", {"summary": "it is fine"})),
                    calls(("edit", {"path": "src/ouroboros/calc.py", "old": '"""Sums."""', "new": '"""Sums of items."""'})))
    engine = make(repo, client)
    assert engine.run().solved
    report = engine.resume("The docstring is wrong.")
    engine.ws.close()
    assert "The docstring is wrong." in client.seen[1]["messages"][-1]["content"]
    assert report.solved and report.stats["requests"] == 3


# -- in the cycle -------------------------------------------------------------

@pytest.fixture
def cycle(repo, monkeypatch):
    """run_improvement_cycle on the small repo, with git, history and prompts stubbed."""
    monkeypatch.setenv("PYTHONPATH", str(repo / "src"))
    done = NS(recorded=[], prs=[], planned=[], repo=repo)
    git = improvement.git_ops
    for name, value in (("has_open_improvement_prs", False), ("create_branch", None), ("commit_changes", None),
                        ("push_branch", None), ("checkout_branch", None), ("auto_merge_pr", False),
                        ("pull_latest", False)):
        monkeypatch.setattr(git, name, lambda *a, _v=value, **k: _v)
    monkeypatch.setattr(git, "create_pr", lambda *a, **k: done.prs.append(a) or "https://pr/1")
    monkeypatch.setattr(improvement, "get_repo_root", lambda: repo)
    monkeypatch.setattr(improvement, "improvements_today", lambda *a, **k: 0)
    monkeypatch.setattr(improvement, "load_history", lambda *a, **k: [])
    monkeypatch.setattr(improvement, "record_improvement", lambda r, *a, **k: done.recorded.append(r))
    monkeypatch.setattr(improvement, "_append_learning", lambda *a, **k: None)
    monkeypatch.setattr(improvement, "_assemble_feed_context", lambda *a, **k: "")

    def go(client, reviewer=None, **config):
        verdicts = iter(reviewer or [])
        if reviewer:
            monkeypatch.setattr(improvement.llm, "review_code_changes", lambda *a, **k: next(verdicts))
            monkeypatch.setattr(improvement.backends, "make_backend_client", lambda *a, **k: None)
        cfg = SafetyConfig(**{"enable_solver": True, "reviewer_model": "r" if reviewer else None, **config})
        real_plan = improvement.plan_improvement
        monkeypatch.setattr(improvement, "plan_improvement",
                            lambda *a, **k: done.planned.append(1) or (None, None))
        try:
            return improvement.run_improvement_cycle(client=client, state={}, config=cfg, model="m")
        finally:
            monkeypatch.setattr(improvement, "plan_improvement", real_plan)

    done.go = go
    return done


def test_the_switch_is_off_by_default():
    assert SafetyConfig().enable_solver is False


def test_with_the_switch_off_the_cycle_plans_as_before(cycle, monkeypatch):
    monkeypatch.setattr(improvement, "_make_solver", lambda *a, **k: pytest.fail("solver used"))
    task = text(json.dumps({"task_type": "fix_bug", "description": "Fix total()", "priority": 9,
                            "target_files": ["src/ouroboros/calc.py"], "evidence": "test_total fails"}))
    result = cycle.go(Client(task), enable_solver=False)
    assert cycle.planned and "implementation plan" in result.details and result.solver is None


def test_a_red_suite_goes_straight_to_the_solver_and_to_a_pr(cycle):
    client = Client(calls(FIX_CALL))
    result = cycle.go(client)
    assert result.status == "success", result.details
    assert len(client.seen) == 1 and not cycle.planned  # no identify, no plan, no generate
    assert (cycle.repo / "src/ouroboros/calc.py").read_text() == FIXED
    assert len(cycle.prs) == 1 and result.solver["requests"] == 1
    assert solver.requests_today() == 1


def test_a_rejection_goes_back_into_the_same_job(cycle):
    better = ("edit", {"path": "src/ouroboros/calc.py", "old": '"""Sums."""', "new": '"""Sums of items."""'})
    client = Client(calls(FIX_CALL), calls(better))
    result = cycle.go(client, reviewer=[(False, "say what it sums", None), (True, "", None)])
    assert result.status == "success", result.details
    assert "say what it sums" in client.seen[1]["messages"][-1]["content"]
    assert solver.requests_today() == 2


def test_a_reviewer_that_keeps_saying_no_ends_it_without_a_pr(cycle):
    better = ("edit", {"path": "src/ouroboros/calc.py", "old": '"""Sums."""', "new": '"""Sums of items."""'})
    result = cycle.go(Client(calls(FIX_CALL), calls(better)), reviewer=[(False, "wrong", None), (False, "still wrong", None)])
    assert result.status == "failed" and not cycle.prs
    assert "after one revision: still wrong" in result.details
    assert (cycle.repo / "src/ouroboros/calc.py").read_text() == CALC


def test_a_solver_that_stops_is_recorded_as_machinery_not_as_a_bad_idea(cycle):
    from ouroboros import lessons
    result = cycle.go(Client(text("")))
    assert result.status == "failed" and result.details.startswith("Solver stopped:")
    assert lessons.classify_failure(result.details)[1] == "mechanical" and not cycle.prs


def test_without_a_jail_the_old_steps_run(cycle, monkeypatch):
    monkeypatch.delenv(jail.IN_JAIL_ENV)
    monkeypatch.setattr(improvement, "_make_solver", lambda *a, **k: pytest.fail("solver used"))
    task = text(json.dumps({"task_type": "fix_bug", "description": "Fix total()", "priority": 9,
                            "target_files": ["src/ouroboros/calc.py"], "evidence": "test_total fails"}))
    cycle.go(Client(task))
    assert cycle.planned


def test_a_day_that_is_used_up_sends_nothing(cycle):
    solver.add_requests(445)
    client = Client(calls(FIX_CALL))
    assert cycle.go(client) is None and not client.seen


# -- reading replies ----------------------------------------------------------

@pytest.mark.parametrize("reply", [
    '<tool_call>\n{"name": "read", "arguments": {"path": "a.py", "start": 3}}\n</tool_call>',
    "<tool_call>read\n<arg_key>path</arg_key>\n<arg_value>a.py</arg_value>\n<arg_key>start</arg_key>\n<arg_value>3</arg_value>\n</tool_call>",
    "<function=read_file>\n<parameter=file_path>\na.py\n</parameter>\n<parameter=start_line>3</parameter>\n</function>",
    '<invoke name="read"><parameter name="path">a.py</parameter><parameter name="start">3</parameter></invoke>',
    'Let me look.\n```json\n{"tool": "read", "args": {"path": "a.py", "start": "3"}}\n```',
    '{"action": "open", "path": "a.py", "start_line": 3}',
    "<think>READ b.py</think>READ `a.py` 3-80",
    "1. READ a.py:3-80",
    "**READ** a.py lines 3 to 80",
])
def test_every_shape_of_a_read_is_a_read(reply):
    actions = parse_text(reply).actions
    assert [a.name for a in actions] == ["read"] and not actions[0].problem
    assert actions[0].args["path"] == "a.py" and actions[0].args["start"] == 3


def test_edit_blocks_without_a_command_and_code_that_looks_like_one():
    bare = "src/a.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n"
    assert parse_text(bare).actions[0].args == {"path": "src/a.py", "old": "x = 1\n", "new": "x = 2\n"}
    inside = "CREATE docs/wiki/a.md\n````\nREAD me\n```\nTEST all\n```\n````\nTEST all\n"
    actions = parse_text(inside).actions
    assert [a.name for a in actions] == ["create", "test"]
    assert actions[0].args["content"] == "READ me\n```\nTEST all\n```\n"


def test_prose_is_not_a_command():
    assert parse_text("I will read the file, then TEST it. Done soon.").actions == []


def test_raw_newlines_in_json_strings_are_accepted():
    action = make_action("functions.edit", '{"path": "a.py", "old_string": "a\nb", "new_string": "c"}')
    assert action.name == "edit" and action.args == {"path": "a.py", "old": "a\nb", "new": "c"} and not action.problem


def test_line_numbers_copied_from_read_are_removed(repo):
    numbered = ("edit", {"path": "src/ouroboros/calc.py", "old": "7|     for item in items[1:]:\n8|         result += item",
                         "new": "7|     for item in items:\n8|         result += item"})
    assert run(repo, calls(numbered))[0].solved


def test_render_drops_the_oldest_when_folding_is_not_enough():
    from ouroboros.solver_protocol import Reply, Step
    steps = [Step(Reply(say="w" * 3000), [], "go on") for _ in range(20)]
    messages = render([{"role": "system", "content": "s"}], steps, budget=6_000)
    assert messages[0]["content"] == "s" and len(messages) < 20
    assert messages[1]["role"] == "assistant" and messages[-1]["role"] == "user"
