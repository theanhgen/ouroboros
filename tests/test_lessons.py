"""The lessons the cycle was taught on 2026-12-10, pinned against the cases that
taught them. Descriptions below are the agent's own, from PRs #490..#503 and
config/learnings.md.
"""

import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ouroboros import improvement, lessons
from ouroboros.config import SafetyConfig
from ouroboros.evaluation import EvaluationRecord
from ouroboros.improvement import CodeChange, ImprovementResult
from ouroboros.test_runner import RunnerOutcome

NOW = 1_800_000_000.0
BT = chr(96)


def _q(name):
    return f"{BT}{name}{BT}"


def _rec(description, outcome, age_days=0.1, feedback="", task_type="fix_bug"):
    return EvaluationRecord(task_id=f"t{abs(hash(description + outcome + str(age_days))) % 10**8}",
                            task_type=task_type, description=description, outcome=outcome,
                            feedback=feedback, timestamp=NOW - age_days * 86400)


# What the repo fixture holds. A change's original_content has to match it:
# apply_changes refuses an empty original over a file with content.
BACKLOG = "def content_overlap(a, b):\n    return 0.0\n\n\ndef item_coverage(a, b):\n    return 0.0\n"
HOLOGRAPHIC = "def encode_text(t):\n    return t\n\n\ndef snr_estimate(d, n):\n    return 1.0\n"
HOLOGRAPHIC_TEST = "def test_x():\n    pass\n"


@pytest.fixture
def repo(tmp_path):
    src = tmp_path / "src" / "ouroboros"
    src.mkdir(parents=True)
    (src / "backlog.py").write_text(BACKLOG, encoding="utf-8")
    (src / "holographic.py").write_text(HOLOGRAPHIC, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_holographic.py").write_text(HOLOGRAPHIC_TEST, encoding="utf-8")
    return tmp_path


# ------------------------------------------------------------ lesson 4: taxonomy

@pytest.mark.parametrize("details,label,kind", [
    ("generation failed: EditMismatch: src/ouroboros/knowledge_base.py: SEARCH block not found", "edit-mismatch", "mechanical"),
    ("Generation failed: TruncatedResponse: hit max_tokens=32000 (finish_reason=length)", "truncated", "mechanical"),
    ("Generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks", "empty-reply", "mechanical"),
    ("PR creation failed", "pr-creation", "mechanical"),
    ("PR creation failed: nothing to commit, working tree clean", "pr-creation", "mechanical"),
    ("Too many lines changed: 413 > 200", "too-big", "mechanical"),
    ("Planning call failed: 429 Too Many Requests", "llm-error", "mechanical"),
    ("Reviewer rejection: the change breaks X", "reviewer", "merit"),
    ("Reviewer rejection: Reviewer output was not valid JSON (not a rejection): approved: true", "review-unread", "mechanical"),
    ("Reviewer rejection: Review call failed (not a rejection): 429", "llm-error", "mechanical"),
    ("Test regression detected: 0 failures before, 6 after", "regression", "merit"),
    ("Unproven fix: the new tests already pass without the fix", "unproven", "merit"),
    ("Hollow add_test: the change adds no passing test (1494 -> 1494 passed)", "hollow", "merit"),
    ("No-op: the generated edit leaves every file exactly as it was", "no-op", "merit"),
    ("Partial fix: 1 failing test(s) in scope still fail: test_b", "partial", "mechanical"),
    ("Moved the goalposts: the change deleted failing test(s) test_a instead of making them pass", "moved-goalposts", "merit"),
    ("Deleted tests: the change removes 10 existing test(s): test_a, test_b, test_c and 7 more", "deleted-tests", "merit"),
    ("something nobody has seen", "other", "unknown"),
    ("", "other", "unknown"),
    (None, "other", "unknown"),
])
def test_failures_are_classified(details, label, kind):
    assert lessons.classify_failure(details) == (label, kind)


def test_hints_say_retry_smaller_for_mechanical_and_stop_for_merit():
    assert "smaller" in lessons.failure_hint("generation failed: EditMismatch: x")
    assert "do not retry" in lessons.failure_hint("Test regression detected: 0 failures before, 1 after")
    assert lessons.failure_hint("mystery") == ""


def test_failed_attempts_context_carries_the_hint():
    ctx = improvement._build_failed_attempts_context([
        _rec("Refactor knowledge_base.py", "failed", feedback="generation failed: EditMismatch: x"),
    ])
    assert "mechanical failure (edit-mismatch)" in ctx


# --------------------------------------------------------- lesson 2: done is done

def test_targets_are_file_and_defined_symbol(repo):
    d = f"Fix {_q('content_overlap')} in {_q('src/ouroboros/backlog.py')} to handle the case where both inputs are empty"
    assert lessons.task_targets(d, ["src/ouroboros/backlog.py"], repo) == {
        ("src/ouroboros/backlog.py", "content_overlap")}


def test_prose_words_never_become_targets(repo):
    d = "Improve handling of the case in src/ouroboros/backlog.py"
    assert lessons.task_targets(d, [], repo) == set()


def test_a_test_file_task_is_keyed_on_the_file(repo):
    d = "Create tests/test_holographic.py with focused unit tests covering encode_atom, bind, unbind"
    assert lessons.task_targets(d, ["tests/test_holographic.py"], repo) == {
        ("tests/test_holographic.py", None)}


def test_a_fix_that_lists_its_test_file_is_keyed_on_the_function(repo):
    """2026-12-14..21: 225 proposals rejected because a fix listed the test file
    it had to change, and any change to that file in the week cooled it."""
    history = [_rec(f"Add tests for {_q('snr_estimate')} in tests/test_holographic.py", "merged")]
    d = f"Fix {_q('encode_text')} in {_q('src/ouroboros/holographic.py')} and add a regression test"
    targets = lessons.task_targets(d, ["src/ouroboros/holographic.py", "tests/test_holographic.py"], repo)
    assert targets == {("src/ouroboros/holographic.py", "encode_text")}
    assert lessons.target_cooldown(targets, history, NOW) is None


def test_a_reworded_task_on_a_done_target_is_cooling(repo):
    """#490..#501: content_overlap "fixed" five times, each time reworded."""
    history = [_rec(f"Fix {_q('content_overlap')} in {_q('src/ouroboros/backlog.py')} to handle the case "
                    "where both input strings are empty/whitespace-only after normalization", "merged", 0.5)]
    reworded = (f"Fix {_q('content_overlap')} in {_q('src/ouroboros/backlog.py')} to also handle the case where "
                "one string is empty/whitespace-only after normalization but the other is not")
    targets = lessons.task_targets(reworded, ["src/ouroboros/backlog.py"], repo)
    reason = lessons.target_cooldown(targets, history, NOW)
    assert reason and "content_overlap" in reason and "already changed" in reason


def test_another_function_in_the_same_file_is_not_cooling(repo):
    history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged")]
    other = f"Fix {_q('item_coverage')} in src/ouroboros/backlog.py to guard empty source"
    assert lessons.target_cooldown(lessons.task_targets(other, [], repo), history, NOW) is None


def test_three_failures_cool_a_target_and_two_do_not(repo):
    """encode_text: five reverts in a row on 2026-12-10."""
    d = f"Fix {_q('encode_text')} in {_q('src/ouroboros/holographic.py')} to return the empty marker"
    targets = lessons.task_targets(d, [], repo)
    two = [_rec(d + f" v{i}", "reverted") for i in range(2)]
    assert lessons.target_cooldown(targets, two, NOW) is None
    three = two + [_rec(d + " v3", "failed")]
    assert "failed 3 times" in lessons.target_cooldown(targets, three, NOW)


def test_cooldown_expires_after_a_week(repo):
    d = f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py"
    history = [_rec(d, "merged", age_days=8)]
    assert lessons.target_cooldown(lessons.task_targets(d, [], repo), history, NOW) is None


def test_cooling_context_lists_the_targets(repo):
    history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged")]
    ctx = lessons.cooling_targets_context(history, repo, NOW)
    assert "Cooling down" in ctx and "src/ouroboros/backlog.py::content_overlap" in ctx
    assert lessons.cooling_targets_context([], repo, NOW) == ""


# ------------------------------------------------------ lesson 3: real gains only

def test_noop_changes_are_dropped(repo):
    same = (repo / "src/ouroboros/backlog.py").read_text(encoding="utf-8")
    noop = CodeChange("src/ouroboros/backlog.py", same, same, "d")
    real = CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "x = 1\n", "d")
    new = CodeChange("tests/test_new.py", "", "def test_a(): pass\n", "d")
    assert lessons.drop_noop_changes([noop, real, new], repo) == [real, new]
    assert lessons.drop_noop_changes([noop], repo) == []


def _outcome(passed, failed=0, errors=0):
    return RunnerOutcome(passed=passed, failed=failed, errors=errors, returncode=0 if not failed else 1)


def test_add_test_that_adds_no_test_is_hollow():
    """#499: "Create tests/test_holographic.py ..." merged as one import line."""
    reason = lessons.hollow_reason("add_test", _outcome(1511), _outcome(1511))
    assert reason.startswith("Hollow add_test") and "1511 -> 1511" in reason
    assert lessons.hollow_reason("add_test", _outcome(1511), _outcome(1523)) is None


def test_add_feature_needs_a_test():
    assert lessons.hollow_reason("add_feature", _outcome(10), _outcome(10))
    assert lessons.hollow_reason("add_feature", _outcome(10), _outcome(11)) is None


def test_fix_test_must_reduce_failures():
    assert "no test was failing" in lessons.hollow_reason("fix_test", _outcome(10), _outcome(10))
    assert lessons.hollow_reason("fix_test", _outcome(8, failed=2), _outcome(8, failed=2))
    assert lessons.hollow_reason("fix_test", _outcome(8, failed=2), _outcome(10)) is None


@pytest.mark.parametrize("task_type", ["refactor", "improve_docs", "fix_bug"])
def test_types_without_a_countable_gain_are_not_judged_by_count(task_type):
    assert lessons.hollow_reason(task_type, _outcome(10), _outcome(10)) is None


# ---------------------------------------------------------- lesson 1: prove the bug

BUGGY = "def div(a, b):\n    return a / b\n"
FIXED = "def div(a, b):\n    if b == 0:\n        return 0.0\n    return a / b\n"
PROVING_TEST = (
    "import sys, pathlib\n"
    "sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src' / 'ouroboros'))\n"
    "from calc import div\n\n"
    "def test_div_by_zero():\n    assert div(1, 0) == 0.0\n"
)
NON_PROVING_TEST = (
    "import sys, pathlib\n"
    "sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src' / 'ouroboros'))\n"
    "from calc import div\n\n"
    "def test_div():\n    assert div(4, 2) == 2\n"
)


def _applied(repo, test_body, source_new=FIXED, source_old=BUGGY):
    src = repo / "src/ouroboros/calc.py"
    src.write_text(source_new, encoding="utf-8")
    test = repo / "tests/test_calc.py"
    test.write_text(test_body, encoding="utf-8")
    s = CodeChange("src/ouroboros/calc.py", source_old, source_new, "fix")
    s.existed_before = True
    t = CodeChange("tests/test_calc.py", "", test_body, "test")
    t.existed_before = False
    return [s, t]


def test_a_fix_whose_test_fails_without_it_is_proven(repo):
    changes = _applied(repo, PROVING_TEST)
    assert lessons.reproduction_failure(changes, repo) is None
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == FIXED, "fix must be restored"


def test_a_fix_whose_test_already_passes_is_unproven(repo):
    """#497: a ZeroDivisionError fix for a function that already guarded it."""
    changes = _applied(repo, NON_PROVING_TEST)
    reason = lessons.reproduction_failure(changes, repo)
    assert reason.startswith("Unproven fix: the new tests already pass")
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == FIXED


def test_a_fix_without_a_test_is_unproven(repo):
    change = CodeChange("src/ouroboros/backlog.py", "a", "b", "fix")
    assert "did neither" in lessons.reproduction_failure([change], repo)


def _named_outcome(failing):
    from types import SimpleNamespace
    return SimpleNamespace(failed=len(failing), errors=0, failure_details=[
        SimpleNamespace(file=t.split("::")[0], test_name=t.split("::")[1]) for t in failing])


def _source_only(repo, test_body):
    """The fix applied, and a test file it did not touch already on disk."""
    (repo / "src/ouroboros/calc.py").write_text(FIXED, encoding="utf-8")
    (repo / "tests/test_calc.py").write_text(test_body, encoding="utf-8")
    s = CodeChange("src/ouroboros/calc.py", BUGGY, FIXED, "fix")
    s.existed_before = True
    return [s]


def test_a_source_only_fix_that_makes_a_failing_test_pass_is_proven(repo):
    """Bench 2026-12-20: fixes for tests that were already failing were
    reverted for adding no test of their own."""
    changes = _source_only(repo, PROVING_TEST)
    before, after = _named_outcome(["tests/test_calc.py::test_div_by_zero"]), _named_outcome([])
    assert lessons.reproduction_failure(changes, repo, before=before, after=after) is None
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == FIXED


def test_a_source_only_change_is_unproven_if_the_old_code_passes_that_test_too(repo):
    """A test that failed before by chance (a flake) proves nothing."""
    changes = _source_only(repo, NON_PROVING_TEST)
    before, after = _named_outcome(["tests/test_calc.py::test_div"]), _named_outcome([])
    reason = lessons.reproduction_failure(changes, repo, before=before, after=after)
    assert reason.startswith("Unproven fix: the new tests already pass")
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == FIXED


def test_a_source_only_change_that_fixes_no_failing_test_is_unproven(repo):
    changes = _source_only(repo, PROVING_TEST)
    same = _named_outcome(["tests/test_calc.py::test_div_by_zero"])
    assert "did neither" in lessons.reproduction_failure(changes, repo, before=same, after=same)
    assert "did neither" in lessons.reproduction_failure(
        changes, repo, before=_named_outcome([]), after=_named_outcome([]))


def test_a_fix_that_only_touches_tests_is_unproven(repo):
    change = CodeChange("tests/test_x.py", "", "def test_a(): pass\n", "t")
    assert "touched only tests" in lessons.reproduction_failure([change], repo)


def test_a_new_source_file_is_removed_for_the_check_and_put_back(repo):
    changes = _applied(repo, PROVING_TEST, source_old="")
    changes[0].existed_before = False
    seen = {}

    def run(root, paths):
        seen["exists_during"] = (root / "src/ouroboros/calc.py").exists()
        return 2, 0, 1, "1 error"

    reason = lessons.reproduction_failure(changes, repo, run=run)
    assert seen["exists_during"] is False
    assert "cannot even load" in reason, "a collection error is not a reproduced bug"
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == FIXED


def test_a_test_of_a_new_helper_is_not_a_reproduction(repo):
    """Errors on the old code because calc.safe_div does not exist there."""
    test = PROVING_TEST.replace("from calc import div", "from calc import safe_div as div")
    changes = _applied(repo, test, source_new=FIXED + "\n\ndef safe_div(a, b):\n    return div(a, b)\n")
    reason = lessons.reproduction_failure(changes, repo)
    assert reason and "cannot even load" in reason


def test_the_fix_is_restored_even_if_the_check_crashes(repo):
    changes = _applied(repo, PROVING_TEST)

    def run(root, paths):
        raise RuntimeError("pytest exploded")

    with pytest.raises(RuntimeError):
        lessons.reproduction_failure(changes, repo, run=run)
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == FIXED


# --------------------------------------------------------- lesson 6: scoreboard

def test_scoreboard_reports_rates_and_flags_a_broken_pipeline():
    history = [
        _rec("a", "merged"),
        _rec("b", "failed", feedback="generation failed: EditMismatch: x"),
        _rec("c", "failed", feedback="Generation failed: TruncatedResponse: hit max_tokens"),
        _rec("d", "reverted", feedback="Test regression detected: 0 failures before, 1 after"),
        _rec("old", "merged", age_days=30),
    ]
    state = {"my_posts": [{"title": "A", "up": 4}, {"title": "B", "up": 10}], "verification_failures": 2}
    ctx = lessons.scoreboard_context(history, state, NOW)
    assert "cycles that shipped: 1/4 (25%)" in ctx
    assert "pipeline's fault, not the idea's: 2/3" in ctx
    assert "Your own pipeline is a bottleneck" in ctx
    assert "average 7.0 upvotes" in ctx and "best 10" in ctx
    assert "failed in a row: 2" in ctx


def test_scoreboard_is_empty_with_nothing_to_report():
    assert lessons.scoreboard_context([], {}, NOW) == ""


# ------------------------------------------------------ lesson 5: follow-ups

MARK = "<!-- ouroboros:auto-issue:abc -->"


def test_only_real_problems_get_a_followup():
    assert lessons.worth_a_followup("Test regression detected: 0 failures before, 1 after")
    assert lessons.worth_a_followup("Reviewer rejection: breaks X")
    for details in ("generation failed: EditMismatch: x", "PR creation failed",
                    "Unproven fix: ...", "Hollow add_test: ...", "No-op: ...", "Out of scope: x"):
        assert not lessons.worth_a_followup(details), details


def test_a_merged_fix_closes_followups_on_the_same_symbol_only(repo):
    issues = [
        {"url": "u1", "title": f"[ouroboros] follow-up: fix_bug - Fix {_q('content_overlap')} in src/ouroboros/backlog.py",
         "body": "### Candidate files\n- " + _q("src/ouroboros/backlog.py") + "\n" + MARK},
        {"url": "u2", "title": "[ouroboros] follow-up: add_test - tests for item_coverage in src/ouroboros/backlog.py",
         "body": "item_coverage\n" + MARK},
        {"url": "u3", "title": f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py",
         "body": "written by a human, no marker"},
    ]
    merged = f"Fix {_q('content_overlap')} in {_q('src/ouroboros/backlog.py')} to handle empty inputs"
    assert lessons.followups_to_close(issues, merged, (), repo) == [
        ("u1", "src/ouroboros/backlog.py::content_overlap")]


def test_a_merged_test_task_does_not_close_a_bug_followup(repo, monkeypatch):
    """#670 only added tests, and closed the bug report #528 on the same file."""
    from ouroboros import improvement_runner

    def issue(url, kind):
        return {"url": url, "title": f"[ouroboros] follow-up: {kind} - content_overlap",
                "body": f"**Task type**: {kind}\n**Description**: {_q('content_overlap')} in "
                        f"{_q('src/ouroboros/backlog.py')}\n{MARK}"}

    git = MagicMock()
    git.list_open_issues.return_value = [issue("bug", "fix_bug"), issue("test", "add_test")]
    git.close_issue.return_value = True
    monkeypatch.setattr(improvement_runner, "git_ops", git)

    def merged(kind):
        return SimpleNamespace(task_type=kind, pr_url="pr",
                               description=f"{_q('content_overlap')} in {_q('src/ouroboros/backlog.py')}")

    assert improvement_runner._close_settled_followups(repo, [merged("add_test")]) == ["test"]
    assert improvement_runner._close_settled_followups(repo, [merged("fix_bug")]) == ["bug", "test"]


def test_open_followups_are_offered_as_work():
    own = {"author": {"login": "TheAnhgen"}}
    issues = [{"title": "[ouroboros] follow-up: add_test - Add tests for X", "body": MARK, "url": "u", **own},
              {"title": "human issue", "body": "", "url": "h", **own}]
    ctx = lessons.open_followups_context(issues, ("theanhgen",))
    assert "add_test - Add tests for X" in ctx and "human issue" not in ctx
    assert lessons.open_followups_context(None, ("theanhgen",)) == ""


@pytest.mark.parametrize("author", [{"login": "stranger"}, "stranger", None, {}, {"login": None}])
def test_followups_are_offered_only_from_allowlisted_authors(author):
    issue = {"title": "[ouroboros] follow-up: do this", "body": MARK, "url": "u", "author": author}
    assert lessons.open_followups_context([issue], ("theanhgen",)) == ""


# ------------------------------------------------ wired into the cycle itself

def test_lessons_module_is_out_of_the_agents_reach():
    assert "lessons.py" in SafetyConfig().forbidden_modification_paths
    assert improvement._is_path_allowed("src/ouroboros/lessons.py", SafetyConfig()) is False


@pytest.fixture
def cycle(monkeypatch, repo):
    """_run_improvement_cycle with every model call and git call faked."""
    (repo / "src/ouroboros/calc.py").write_text(BUGGY, encoding="utf-8")
    git = MagicMock()
    git.has_open_improvement_prs.return_value = False
    git.create_pr.return_value = "https://github.com/x/y/pull/1"
    git.auto_merge_pr.return_value = True
    recorded = []
    env = SimpleNamespace(git=git, recorded=recorded, history=[], task={}, changes=[],
                          before=_outcome(10), after=_outcome(11))
    monkeypatch.setattr(improvement, "get_repo_root", lambda: repo)
    monkeypatch.setattr(improvement, "improvements_today", lambda _r: 0)
    monkeypatch.setattr(improvement, "git_ops", git)
    monkeypatch.setattr(improvement, "load_history", lambda _r: env.history)
    monkeypatch.setattr(improvement, "get_codebase_summary", lambda _r: "summary")
    monkeypatch.setattr(improvement, "run_tests", lambda _r: env.before)
    monkeypatch.setattr(improvement, "_assemble_feed_context", lambda *a, **k: "")
    monkeypatch.setattr(improvement.backends, "make_backend_client", lambda *a, **k: MagicMock())
    monkeypatch.setattr(improvement.llm, "identify_improvements", lambda *a, **k: (dict(env.task), None))
    monkeypatch.setattr(improvement, "plan_improvement", lambda *a, **k: ("the plan", None))
    monkeypatch.setattr(improvement, "generate_changes", lambda *a, **k: (env.changes, None))
    monkeypatch.setattr(improvement.llm, "review_code_changes", lambda *a, **k: (True, "ok", None))
    monkeypatch.setattr(improvement, "record_improvement", lambda r, *a, **k: recorded.append(r))

    import ouroboros.memory as memory_mod

    class _Mem:
        def __init__(self, *a, **k):
            pass

        def retrieve_relevant_context(self, *_a, **_k):
            return ""

    monkeypatch.setattr(memory_mod, "IndexManager", _Mem)

    def validate(task, changes, root, **_k):
        improvement.apply_changes(changes, root, SafetyConfig())
        return ImprovementResult(task=task, changes=changes, status="success",
                                 test_before=env.before, test_after=env.after)

    monkeypatch.setattr(improvement, "validate_improvement", validate)
    return env


def _task(task_type, description, files):
    return {"task_type": task_type, "description": description, "target_files": files,
            "evidence": "e", "priority": 5}


def _run(repo):
    return improvement._run_improvement_cycle({}, MagicMock(), {}, config=SafetyConfig(reviewer_model="r"))


_FEED_STATE = {
    "feed_improvement_suggestions": [
        {"post_id": "fa0b70aa", "post_title": "community post", "insight": "outside idea"},
        {"post_id": "sq-1780259832", "post_title": "own question", "insight": "own answer"},
    ],
    "engagement_scores": [{"post_title": "popular post", "topic_signal": "outside signal"}],
    "open_issues": [
        {"title": "stranger work", "body": MARK, "url": "a", "number": 1, "author": {"login": "stranger"}},
        {"title": "own work", "body": MARK, "url": "b", "number": 2, "author": {"login": "theanhgen"}},
    ],
}
_real_feed_context = improvement._assemble_feed_context


@pytest.mark.parametrize("auto_merge", [True, False])
def test_untrusted_text_does_not_reach_identify_with_auto_merge(cycle, monkeypatch, auto_merge):
    import ouroboros.knowledge_base as kb
    seen = []
    monkeypatch.setattr(improvement, "_assemble_feed_context", _real_feed_context)
    monkeypatch.setattr(kb, "load_kb", lambda *a, **k: {"entries": [{"insight": "x"}]})
    monkeypatch.setattr(kb, "get_summary", lambda *a, **k: "kb summary")
    monkeypatch.setattr(improvement.llm, "identify_improvements",
                        lambda *a, **k: seen.append(repr((a, k))) or (None, "stop here"))
    improvement._run_improvement_cycle({}, MagicMock(), dict(_FEED_STATE), config=SafetyConfig(
        reviewer_model="r", enable_auto_merge=auto_merge))
    assert seen
    assert "own answer" in seen[0] and "own work" in seen[0]
    assert "stranger work" not in seen[0]
    for text in ("outside idea", "outside signal", "kb summary"):
        assert (text in seen[0]) is (not auto_merge), text


def test_cycle_reverts_an_unproven_fix_and_opens_no_pr(cycle, repo):
    cycle.task = _task("fix_bug", f"Fix {_q('div')} in src/ouroboros/calc.py", ["src/ouroboros/calc.py", "tests/test_calc.py"])
    cycle.changes = [CodeChange("src/ouroboros/calc.py", BUGGY, FIXED, "fix"),
                     CodeChange("tests/test_calc.py", "", NON_PROVING_TEST, "t")]
    result = _run(repo)
    assert result.status == "reverted" and result.details.startswith("Unproven")
    cycle.git.commit_changes.assert_not_called()
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == BUGGY
    assert not (repo / "tests/test_calc.py").exists()


def test_cycle_ships_a_proven_fix(cycle, repo):
    cycle.task = _task("fix_bug", f"Fix {_q('div')} in src/ouroboros/calc.py", ["src/ouroboros/calc.py", "tests/test_calc.py"])
    cycle.changes = [CodeChange("src/ouroboros/calc.py", BUGGY, FIXED, "fix"),
                     CodeChange("tests/test_calc.py", "", PROVING_TEST, "t")]
    result = _run(repo)
    assert result.status == "success", result.details
    cycle.git.commit_changes.assert_called_once()


def test_cycle_stops_a_noop_before_review(cycle, repo, monkeypatch):
    reviewed = []
    monkeypatch.setattr(improvement.llm, "review_code_changes", lambda *a, **k: reviewed.append(1) or (True, "", None))
    cycle.task = _task("add_test", "Create tests/test_holographic.py with unit tests", ["tests/test_holographic.py"])
    same = (repo / "tests/test_holographic.py").read_text(encoding="utf-8")
    cycle.changes = [CodeChange("tests/test_holographic.py", same, same, "t")]
    result = _run(repo)
    assert result.status == "failed" and result.details.startswith("No-op")
    assert reviewed == []
    cycle.git.commit_changes.assert_not_called()


def test_cycle_reverts_a_hollow_add_test(cycle, repo):
    cycle.after = _outcome(10)
    cycle.task = _task("add_test", "Add tests to tests/test_holographic.py", ["tests/test_holographic.py"])
    cycle.changes = [CodeChange("tests/test_holographic.py", HOLOGRAPHIC_TEST, "import logging\ndef test_x():\n    pass\n", "t")]
    result = _run(repo)
    assert result.status == "reverted" and result.details.startswith("Hollow add_test")
    cycle.git.commit_changes.assert_not_called()


def test_cycle_skips_a_target_that_is_cooling_down(cycle, repo):
    cycle.history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged", age_days=0)]
    for r in cycle.history:
        r.timestamp = time.time()
    cycle.task = _task("fix_bug", f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py to also handle one empty side",
                       ["src/ouroboros/backlog.py"])
    cycle.changes = [CodeChange("src/ouroboros/backlog.py", BACKLOG, "x", "d")]
    assert _run(repo) is None
    assert cycle.recorded == []
    learnings = (repo / "config/learnings.md").read_text(encoding="utf-8")
    assert "cooldown: src/ouroboros/backlog.py::content_overlap" in learnings


def test_a_red_suite_or_a_fix_test_ignores_the_cooldown(cycle, repo, monkeypatch):
    """A function changed this week that broke the suite must be fixable this week."""
    cycle.history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged")]
    for r in cycle.history:
        r.timestamp = time.time()
    cycle.before = RunnerOutcome(passed=9, failed=1, errors=0, returncode=1)
    cycle.after = RunnerOutcome(passed=10, failed=0, errors=0, returncode=0)
    cycle.task = _task("fix_test", f"Fix the failing test for {_q('content_overlap')} in src/ouroboros/backlog.py",
                       ["src/ouroboros/backlog.py"])
    cycle.changes = [CodeChange("src/ouroboros/backlog.py", BACKLOG, "def content_overlap(a, b):\n    return 1.0\n", "d")]
    result = _run(repo)
    assert result is not None and result.status == "success", result and result.details


def test_a_failed_commit_keeps_gits_reason(cycle, repo):
    import subprocess
    cycle.git.commit_changes.side_effect = subprocess.CalledProcessError(
        1, ["git", "commit"], output="", stderr="On branch x\nnothing to commit, working tree clean\n")
    cycle.task = _task("refactor", "Tidy src/ouroboros/backlog.py", ["src/ouroboros/backlog.py"])
    cycle.changes = [CodeChange("src/ouroboros/backlog.py", BACKLOG, "def content_overlap(a, b):\n    return 1.0\n", "d")]
    result = _run(repo)
    assert result.details == "PR creation failed: nothing to commit, working tree clean"



# ------------------------------------------- lessons 8-11 (same day, second round)

def _seq(monkeypatch, target, name, values):
    it = iter(values)
    calls = []

    def fake(*a, **k):
        calls.append((a, k))
        return next(it)

    monkeypatch.setattr(target, name, fake)
    return calls


def test_a_rejected_proposal_is_followed_by_another_ask(cycle, repo, monkeypatch):
    """Lesson 9: the first two supervised cycles under the cooldown idled."""
    cycle.history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged")]
    for r in cycle.history:
        r.timestamp = time.time()
    cooled = _task("fix_bug", f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py again", ["src/ouroboros/backlog.py"])
    fresh = _task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"])
    calls = _seq(monkeypatch, improvement.llm, "identify_improvements", [(cooled, None), (fresh, None)])
    cycle.changes = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "def encode_text(t):\n    return t.strip()\n", "d")]
    result = _run(repo)
    assert result is not None and result.task.description == "Tidy src/ouroboros/holographic.py"
    second_ctx = calls[1][1]["additional_context"]
    assert "Rejected earlier in this cycle" in second_ctx and "content_overlap" in second_ctx and "-- rejected:" in second_ctx


def test_identify_gives_up_after_three_rejections(cycle, repo, monkeypatch):
    calls = _seq(monkeypatch, improvement.llm, "identify_improvements", [({}, None)] * 3)
    fired = []
    assert improvement._run_improvement_cycle({}, MagicMock(), {}, config=SafetyConfig(reviewer_model="r"),
                                              on_event=lambda t, m, d: fired.append(m)) is None
    assert len(calls) == 3
    assert any("3 proposals rejected" in m for m in fired)


def test_an_identify_call_error_is_a_failed_cycle_not_an_idle_one(cycle, repo, monkeypatch):
    """43 cycles from 2026-12-14 to 2026-12-21 logged as idle were identify-call
    errors: the gateway or model failed, not the search for work."""
    _seq(monkeypatch, improvement.llm, "identify_improvements", [(None, "APIConnectionError: gateway unreachable")])
    result = improvement._run_improvement_cycle({}, MagicMock(), {}, config=SafetyConfig(reviewer_model="r"))
    assert result is not None and result.status == "failed"
    assert "APIConnectionError" in result.details
    assert lessons.classify_failure(result.details) == ("llm-error", "mechanical")
    assert cycle.recorded == []


def test_an_identify_call_error_in_a_dry_run_still_names_no_task(cycle, repo, monkeypatch):
    _seq(monkeypatch, improvement.llm, "identify_improvements", [(None, "APIConnectionError")])
    assert improvement._run_improvement_cycle({}, MagicMock(), {}, config=SafetyConfig(reviewer_model="r"),
                                              dry_run=True) is None


def test_an_empty_react_answer_gets_one_more_ask_in_the_same_conversation(cycle, repo, monkeypatch):
    """Lesson 8: 57 cycles in a week ended on "{}" right after a tool round."""
    import json as _json
    tc = SimpleNamespace(id="1", function=SimpleNamespace(name="read_file", arguments='{"path": "x"}'))
    asked = []
    monkeypatch.setattr(improvement.llm, "identify_improvements",
                        lambda *a, **k: asked.append(1) or ({"_tool_calls": [tc], "_messages": [{"role": "system", "content": "s"}]}, None))
    monkeypatch.setattr(improvement.ToolRunner, "execute", lambda self, name, args: "file text")
    good = _json.dumps(_task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"]))

    def reply(content):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=None, content=content))],
                               usage=None)

    calls = _seq(monkeypatch, improvement.llm, "create_completion", [reply("{}"), reply(good)])
    cycle.changes = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "def encode_text(t):\n    return t.strip()\n", "d")]
    result = _run(repo)
    assert result is not None and result.task.task_type == "refactor"
    assert len(calls) == 2
    assert asked == [1], "recovered inside the conversation, not by starting identify over"
    nudge = calls[1][1]["messages"][-1]
    assert nudge["role"] == "user" and "JSON" in nudge["content"]


def test_a_reviewer_rejection_gets_one_revision(cycle, repo, monkeypatch):
    """Lesson 10: the revision is reviewed again under the same bar."""
    cycle.task = _task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"])
    first = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "def encode_text(t):\n    return t[0]\n", "d")]
    second = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "def encode_text(t):\n    return t.strip()\n", "d")]
    gens = _seq(monkeypatch, improvement, "generate_changes", [(first, None), (second, None)])
    _seq(monkeypatch, improvement.llm, "review_code_changes",
         [(False, "t[0] raises IndexError on empty input", None), (True, "ok", None)])
    result = _run(repo)
    assert result.status == "success", result.details
    assert "IndexError on empty input" in gens[1][0][2], "the revision must see the feedback"
    assert result.changes[0].new_content.endswith("t.strip()\n")


def test_a_revision_that_is_rejected_again_fails_with_both_reasons(cycle, repo, monkeypatch):
    cycle.task = _task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"])
    ch = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "x = 1\n", "d")]
    _seq(monkeypatch, improvement, "generate_changes", [(ch, None), ([CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "x = 2\n", "d")], None)])
    _seq(monkeypatch, improvement.llm, "review_code_changes", [(False, "first", None), (False, "second", None)])
    result = _run(repo)
    assert result.status == "failed"
    assert "first" in result.details and "after one revision: second" in result.details
    cycle.git.commit_changes.assert_not_called()


def test_a_review_that_failed_to_run_is_not_revised(cycle, repo, monkeypatch):
    cycle.task = _task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"])
    cycle.changes = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "x = 1\n", "d")]
    gens = []
    monkeypatch.setattr(improvement, "generate_changes", lambda *a, **k: gens.append(1) or (cycle.changes, None))
    _seq(monkeypatch, improvement.llm, "review_code_changes",
         [(False, "Reviewer returned no output (not a rejection).", None)])
    result = _run(repo)
    assert result.status == "failed" and len(gens) == 1


def _review_client(replies, seen):
    it = iter(replies)

    def create(**kw):
        seen.append(kw)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(it)),
                                                        finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_a_prose_verdict_is_asked_for_again_as_json():
    """Lesson 12: the first supervised cycle to reach review died on "approved: true"."""
    from ouroboros import llm as _llm
    seen = []
    ok, feedback, _ = _llm.review_code_changes(
        _review_client(["approved: true", '{"approved": true, "feedback": "fine", "concerns": []}'], seen),
        {"description": "d"}, [{"file_path": "a.py", "new_content": "x", "description": "d"}], model="m:free")
    assert ok is True and feedback == "fine" and len(seen) == 2


def test_a_second_prose_verdict_still_fails_closed():
    from ouroboros import llm as _llm
    seen = []
    ok, feedback, _ = _llm.review_code_changes(
        _review_client(["approved: true", "approved: true"], seen),
        {"description": "d"}, [{"file_path": "a.py", "new_content": "x", "description": "d"}], model="m:free")
    assert ok is False and "not a rejection" in feedback
    assert not lessons.worth_a_followup("Reviewer rejection: " + feedback)


def test_generate_code_asks_again_when_the_reply_has_no_blocks():
    """Lesson 11: 13 cycles in a week died on EmptyChanges."""
    from ouroboros import llm as _llm
    replies = iter([
        "I would change f to return 2.",
        "a.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n",
    ])
    seen = []

    def create(**kw):
        seen.append(kw)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies)),
                                                        finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    changes, _ = _llm.generate_code(client, "plan", {"a.py": "x = 1\n"}, "", model="m:free")
    assert changes == [{"file_path": "a.py", "new_content": "x = 2\n", "description": "edit a.py"}]
    assert len(seen) == 2 and "contained no SEARCH/REPLACE blocks" in seen[1]["messages"][-1]["content"]



# -- lesson 13: one baseline run per cycle -----------------------------------

def test_validation_reuses_the_cycles_baseline_run(repo, monkeypatch):
    calls = []
    after = _outcome(11)
    monkeypatch.setattr(improvement, "run_tests", lambda _r: calls.append(1) or after)
    task = improvement.ImprovementTask("t", "add_test", "Add a test", ["tests/test_calc.py"], "e")
    change = CodeChange("tests/test_calc.py", "", "def test_x():\n    assert True\n", "t")
    baseline = _outcome(10)
    result = improvement.validate_improvement(task, [change], repo, config=SafetyConfig(), baseline=baseline)
    assert result.test_before is baseline
    assert calls == [1], "only the after-run; the before-run is the cycle's baseline"


def test_the_cycle_hands_its_baseline_to_validation(cycle, repo, monkeypatch):
    seen = {}

    def validate(task, changes, root, **k):
        seen.update(k)
        return ImprovementResult(task=task, changes=changes, status="failed", details="x")

    monkeypatch.setattr(improvement, "validate_improvement", validate)
    cycle.task = _task("refactor", f"Refactor {_q('div')} in src/ouroboros/calc.py", ["src/ouroboros/calc.py"])
    cycle.changes = [CodeChange("src/ouroboros/calc.py", BUGGY, FIXED, "r")]
    _run(repo)
    assert seen.get("baseline") is cycle.before


# -- lesson 14: a failing new test is a bug candidate ------------------------

def _failing(name, file="tests/test_calc.py"):
    from ouroboros.test_runner import FailureDetail
    out = _outcome(10, failed=1)
    out.failure_details = [FailureDetail(name, file, 3, "assert 1 == 0", "")]
    return out


def _reverted(after, files=("tests/test_calc.py",)):
    return ImprovementResult(task=None, status="reverted", test_before=_outcome(10), test_after=after,
                             changes=[CodeChange(f, "", "x", "t") for f in files])


def test_a_new_test_that_fails_becomes_a_bug_candidate(repo, monkeypatch):
    import ouroboros.backlog as backlog
    added = []
    monkeypatch.setattr(backlog, "add_item", lambda *a, **k: added.append((a, k)))
    improvement._offer_failing_test_as_bug(repo, _reverted(_failing("test_div_by_zero")))
    assert len(added) == 1
    (_root, task_type, description), kw = added[0]
    assert task_type == "fix_bug" and "test_div_by_zero" in description
    assert kw["source"] == "failing-new-test"


def test_a_failure_outside_the_new_tests_is_not_a_bug_candidate(repo, monkeypatch):
    import ouroboros.backlog as backlog
    added = []
    monkeypatch.setattr(backlog, "add_item", lambda *a, **k: added.append(a))
    improvement._offer_failing_test_as_bug(repo, _reverted(_failing("test_other", "tests/test_other.py")))
    assert added == []


# -- lesson 15: owner requests -----------------------------------------------

def _issue(number, labels=("ouroboros-task",), author="theanhgen", body="Do the thing"):
    return {"number": number, "title": f"Task {number}", "body": body, "url": f"https://gh/i/{number}",
            "labels": [{"name": l} for l in labels], "author": {"login": author}}


def test_only_labelled_issues_by_an_allowlisted_author_are_owner_requests():
    issues = [_issue(3), _issue(1), _issue(2, labels=()), _issue(4, author="stranger")]
    asked = lessons.owner_requests(issues, ("theanhgen",))
    assert [i["number"] for i in asked] == [1, 3]


def test_owner_requests_lead_the_context_and_ask_for_the_number():
    ctx = lessons.owner_requests_context([_issue(7, body="Add retries to the fetcher")], ("theanhgen",))
    assert "#7" in ctx and "Add retries" in ctx and "(#12)" in ctx


def test_a_merged_task_naming_the_issue_closes_it_and_no_other():
    issues = [_issue(7), _issue(17), _issue(70)]
    done = lessons.owner_requests_done(issues, ("theanhgen",), "Add retries to fetch (#7)")
    assert [i["number"] for i in done] == [7]


# ------------------------------------------- lesson 16: judge tests by name, not count

def _named(passed, *failing):
    from ouroboros.test_runner import FailureDetail
    details = [FailureDetail(test_name=t.split("::")[1], file=t.split("::")[0], line=None,
                             message="", traceback="") for t in failing]
    return RunnerOutcome(passed=passed, failed=len(failing), failure_details=details,
                         returncode=1 if failing else 0)


A = "tests/test_backends.py::test_collect_changes_decodes_quoted_porcelain_paths"
B = "tests/test_backends.py::test_commit_auto_state_decodes_quoted_porcelain_paths"
C = "tests/test_memory.py::test_index_code_repeated_parse_failure_refreshes_fallback"


def test_partial_fix_is_not_a_fix():
    """Bench 2026-12-10: 4 of 5 false merges fixed one of two failing tests in a file."""
    reason = lessons.partial_fix_reason("fix_test", _named(215, A, B), _named(216, B))
    assert reason.startswith("Partial fix") and "test_commit_auto_state" in reason
    assert lessons.partial_fix_reason("fix_bug", _named(215, A, B), _named(216, B))
    assert lessons.partial_fix_reason("fix_test", _named(215, A, B), _named(217)) is None
    # an unrelated failure in another file is not this task's to fix
    assert lessons.partial_fix_reason("fix_test", _named(215, A, C), _named(216, C)) is None
    assert lessons.partial_fix_reason("refactor", _named(215, A, B), _named(216, B)) is None
    # ...unless the task names it (bench 5e61e164: the test_memory half was named, and left)
    named = "Fix it; test_index_code_repeated_parse_failure_refreshes_fallback expects ValueError"
    assert lessons.partial_fix_reason("fix_test", _named(215, A, C), _named(216, C), named)


OLD_TESTS = '''import pytest

def test_a():
    assert f() == 1

@pytest.mark.parametrize("d", [0, -1])
def test_b(d):
    with pytest.raises(ValueError):
        g(d)
'''
TA, TB = "tests/test_x.py::test_a", "tests/test_x.py::test_b[0]"


def test_deleting_a_failing_test_is_not_a_fix():
    """Bench 0463a730: a fix_bug rewrote the test file without the two failing tests."""
    gone = CodeChange("tests/test_x.py", OLD_TESTS, "def test_other():\n    pass\n", "d")
    reason = lessons.moved_goalposts("fix_bug", _named(5, TA, TB), _named(6), [gone])
    assert reason.startswith("Moved the goalposts") and "test_a" in reason and "test_b" in reason
    assert lessons.moved_goalposts("fix_test", _named(5, TA, TB), _named(6), [gone])


def test_editing_a_failing_test_is_a_fix_only_for_fix_test():
    edited = CodeChange("tests/test_x.py", OLD_TESTS, OLD_TESTS.replace("== 1", "== 2"), "d")
    assert "edited" in lessons.moved_goalposts("fix_bug", _named(5, TA), _named(6), [edited])
    assert lessons.moved_goalposts("fix_test", _named(5, TA), _named(6), [edited]) is None
    # reformatting or adding a test next to it is not an edit
    added = CodeChange("tests/test_x.py", OLD_TESTS, "# c\n" + OLD_TESTS + "\ndef test_c():\n    pass\n", "d")
    assert lessons.moved_goalposts("fix_bug", _named(5, TA), _named(6), [added]) is None
    # a change that leaves the test file alone moved nothing
    src = CodeChange("src/ouroboros/x.py", "a", "b", "d")
    assert lessons.moved_goalposts("fix_bug", _named(5, TA), _named(6), [src]) is None


def test_newly_failing_sees_a_swap_the_count_hides():
    """Bench 2026-12-10: 2 failed -> 1 failed, but the 1 was a test that used to pass."""
    assert lessons.newly_failing(_named(1316, A, B), _named(1317, C)) == [C]
    assert lessons.newly_failing(_named(1316, A, B), _named(1317, B)) == []
    # no names to compare (unparsed output): leave it to the count check
    assert lessons.newly_failing(_named(10), RunnerOutcome(passed=9, failed=1, returncode=1)) == []


def test_validate_reverts_a_swap(monkeypatch):
    from ouroboros import improvement
    from ouroboros.improvement import ImprovementTask, validate_improvement

    monkeypatch.setattr(improvement, "run_tests", lambda root: _named(1317, C))
    monkeypatch.setattr(improvement, "apply_changes", lambda *a, **k: None)
    monkeypatch.setattr(improvement, "revert_changes", lambda *a, **k: [])
    task = ImprovementTask("t", "fix_test", "fix", ["src/ouroboros/memory.py"], "r")
    change = CodeChange("src/ouroboros/memory.py", "a", "b", "d")
    result = validate_improvement(task, [change], Path("/tmp/repo"), baseline=_named(1316, A, B))
    assert result.status == "reverted"
    assert "test_index_code_repeated_parse_failure_refreshes_fallback" in result.details


def test_cycle_reverts_a_partial_fix_and_opens_no_pr(cycle, repo):
    cycle.task = _task("fix_test", f"Fix {_q('div')} in src/ouroboros/calc.py", ["src/ouroboros/calc.py"])
    cycle.changes = [CodeChange("src/ouroboros/calc.py", BUGGY, FIXED, "fix")]
    cycle.before, cycle.after = _named(215, A, B), _named(216, B)
    result = _run(repo)
    assert result.status == "reverted" and result.details.startswith("Partial fix"), result.details
    cycle.git.commit_changes.assert_not_called()
    assert (repo / "src/ouroboros/calc.py").read_text(encoding="utf-8") == BUGGY


# ------------------------------------------- lesson 17: never delete a test

RUNNER_TESTS = '''import pytest

def test_reuses_open_followup():
    assert True

class TestScheduled:
    def test_skips_until_due(self):
        assert True

def helper():
    pass
'''


def test_a_change_that_deletes_tests_is_refused():
    """#527: a fix_bug rewrote the test file without 10 of its tests and merged."""
    gutted = CodeChange("tests/test_improvement_runner.py", RUNNER_TESTS, "def test_new():\n    pass\n", "d")
    reason = lessons.deleted_tests([CodeChange("src/ouroboros/x.py", "a", "b", "d"), gutted])
    assert reason.startswith("Deleted tests") and "test_reuses_open_followup" in reason
    assert "test_skips_until_due" in reason


def test_adding_moving_or_editing_tests_is_not_deleting():
    added = CodeChange("tests/test_a.py", RUNNER_TESTS, RUNNER_TESTS + "\ndef test_more():\n    pass\n", "d")
    new_file = CodeChange("tests/test_new.py", "", "def test_x():\n    pass\n", "d")
    assert lessons.deleted_tests([added, new_file]) is None
    # moved from one file to another in the same change
    moved_from = CodeChange("tests/test_a.py", RUNNER_TESTS, "", "d")
    moved_to = CodeChange("tests/test_b.py", "", RUNNER_TESTS, "d")
    assert lessons.deleted_tests([moved_from, moved_to]) is None
    # a non-test helper going away is not a deleted test
    no_helper = CodeChange("tests/test_a.py", RUNNER_TESTS, RUNNER_TESTS.replace("def helper():\n    pass\n", ""), "d")
    assert lessons.deleted_tests([no_helper]) is None


def test_cycle_reverts_a_change_that_deletes_tests(cycle, repo):
    (repo / "tests/test_runner_x.py").write_text(RUNNER_TESTS, encoding="utf-8")
    cycle.task = _task("fix_bug", f"Fix {_q('div')} in src/ouroboros/calc.py", ["src/ouroboros/calc.py", "tests/test_runner_x.py"])
    cycle.changes = [CodeChange("src/ouroboros/calc.py", BUGGY, FIXED, "fix"),
                     CodeChange("tests/test_runner_x.py", RUNNER_TESTS, PROVING_TEST, "t")]
    result = _run(repo)
    assert result.status == "reverted" and result.details.startswith("Deleted tests"), result.details
    cycle.git.commit_changes.assert_not_called()
    assert (repo / "tests/test_runner_x.py").read_text(encoding="utf-8") == RUNNER_TESTS



# ------------------------------------------------- placeholder identify answers

@pytest.mark.parametrize("description", ["...", "placeholder", " Placeholder. ", "\u2026", "TODO"])
def test_a_placeholder_description_names_no_task(description):
    """20 "..."/"placeholder" tasks in 2026-12-01..21 each spent a plan and a
    generate call before dying as EmptyChanges."""
    assert improvement.names_no_task({"task_type": "fix_bug", "description": description})


def test_a_real_description_still_names_a_task():
    assert not improvement.names_no_task(
        {"task_type": "fix_bug", "description": "Fix encode_text to return the empty marker"})


def test_a_reviewer_rejection_carries_the_baseline_but_records_without_it(cycle, repo, monkeypatch):
    """The follow-up rule needs to know the suite was green; the history must not
    read as a run that went from N passing tests to none."""
    recorded = []
    monkeypatch.setattr(improvement, "record_improvement", lambda r, *a, **k: recorded.append(r.test_before))
    monkeypatch.setattr(improvement.llm, "review_code_changes", lambda *a, **k: (False, "vacuous test", None))
    # Mislabelled, as #727 was. #747 was a fix_test, but on a green suite identify now refuses those.
    cycle.task = _task("fix_bug", "Add tests for div", ["tests/test_new.py"])
    cycle.changes = [CodeChange("tests/test_new.py", "", "def test_x():\n    pass\n", "t")]
    result = _run(repo)
    assert result.details.startswith("Reviewer rejection")
    assert result.test_before is not None and recorded == [None]
    assert lessons.only_adds_tests(result.task.target_files, result.changes, result.test_before)


# ------------------------------------------- what the cycle tells the model (2026-12-24)

def _asked(monkeypatch):
    """Every identify prompt's additional context, in order; the model proposes nothing."""
    seen = []
    monkeypatch.setattr(improvement.llm, "identify_improvements",
                        lambda *a, **k: seen.append(k["additional_context"]) or ({}, None))
    return seen


def test_a_red_suite_tells_identify_why_each_test_fails(cycle, repo, monkeypatch):
    """115 of 115 messages in the dev bench tasks arrived blank or cut."""
    from ouroboros.test_runner import FailureDetail
    cycle.before = RunnerOutcome(passed=9, failed=1, returncode=1, failure_details=[FailureDetail(
        "test_div", "tests/test_calc.py", 5, "assert 0 == 2",
        "tests/test_calc.py:5: in test_div\n    assert div(4, 2) == 2\nE   assert 0 == 2\nE    +  where 0 = div(4, 2)")])
    seen = _asked(monkeypatch)
    _run(repo)
    assert "tests/test_calc.py::test_div: assert 0 == 2" in seen[0]
    assert "where 0 = div(4, 2)" in seen[0]


def _tool_call(name="read_file_content", args='{"file_path": "src/ouroboros/backlog.py"}', id="1"):
    return SimpleNamespace(id=id, function=SimpleNamespace(name=name, arguments=args))


def _completion(content=None, tool_calls=None):
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(
        message=SimpleNamespace(tool_calls=tool_calls, content=content))])


def _investigate(monkeypatch, replies):
    """identify opens with a tool call; `replies` answer the follow-ups. Returns those calls."""
    import json as _json
    monkeypatch.setattr(improvement.llm, "identify_improvements", lambda *a, **k: ({
        "_tool_calls": [_tool_call()], "_messages": [{"role": "system", "content": "s"}]}, None))
    good = _json.dumps(_task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"]))
    calls = []

    def create(_client, **kw):
        calls.append({**kw, "messages": list(kw["messages"])})
        reply = replies[len(calls) - 1] if kw.get("tools") and len(calls) <= len(replies) else good
        return _completion(content=reply) if isinstance(reply, str) else _completion(tool_calls=reply)

    monkeypatch.setattr(improvement.llm, "create_completion", create)
    return calls


def _finish(cycle, repo):
    cycle.changes = [CodeChange("src/ouroboros/holographic.py", HOLOGRAPHIC, "def encode_text(t):\n    return t.strip()\n", "d")]
    return _run(repo)


def test_a_follow_up_call_can_look_again(cycle, repo, monkeypatch):
    """945 investigations in 2026-12-14..21 and none reached a second round:
    the follow-up calls were sent without the tools."""
    calls = _investigate(monkeypatch, [[_tool_call("grep_codebase", '{"pattern": "encode_text"}', "2")]])
    result = _finish(cycle, repo)
    assert result is not None and result.task.task_type == "refactor"
    offered = [[t["function"]["name"] for t in c.get("tools") or []] for c in calls]
    assert len(calls) == 2 and all("grep_codebase" in names for names in offered)
    assert all("response_format" not in c for c in calls), "some gateways refuse JSON mode together with tools"
    assert "encode_text" in calls[1]["messages"][-1]["content"], "the second look's result was sent back"


def test_an_investigation_ends_with_a_plain_ask(cycle, repo, monkeypatch):
    calls = _investigate(monkeypatch, [[_tool_call(id=str(i))] for i in range(5)])
    assert _finish(cycle, repo) is not None
    assert len(calls) == 6
    assert "tools" not in calls[-1] and "JSON" in calls[-1]["messages"][-1]["content"]


def test_tool_results_cannot_flood_the_prompt(cycle, repo, monkeypatch):
    """Every round resends the results before it, so they are bounded together."""
    monkeypatch.setattr(improvement.ToolRunner, "execute", lambda self, name, args: "line of source\n" * 20_000)
    calls = _investigate(monkeypatch, [[_tool_call(id=str(i))] for i in range(5)])
    assert _finish(cycle, repo) is not None
    read = sum(len(m["content"]) for m in calls[-1]["messages"] if m["role"] == "tool")
    assert read <= 130_000
    assert "tools" not in calls[-1]


def test_the_run_tests_tool_reuses_the_cycles_own_run(cycle, repo, monkeypatch):
    from ouroboros import test_runner
    monkeypatch.setattr(test_runner, "run_tests", lambda *_a, **_k: pytest.fail("ran the suite again"))
    calls = _investigate(monkeypatch, [[_tool_call("run_tests", "{}", "2")]])
    _finish(cycle, repo)
    assert "10 passed" in calls[1]["messages"][-1]["content"]


def test_fix_test_on_a_green_suite_is_refused_before_any_work(cycle, repo, monkeypatch):
    """18 attempts in 2026-12-21..24, none merged: the gate at the end always
    reverts them, after a plan, an edit, a review and two test runs."""
    wrong = _task("fix_test", "Fix the tests in tests/test_holographic.py", ["tests/test_holographic.py"])
    right = _task("refactor", "Tidy src/ouroboros/holographic.py", ["src/ouroboros/holographic.py"])
    calls = _seq(monkeypatch, improvement.llm, "identify_improvements", [(wrong, None), (right, None)])
    result = _finish(cycle, repo)
    assert result.task.task_type == "refactor"
    told = calls[1][1]["additional_context"]
    assert "no test is failing" in told and "add_test" in told
    assert lessons.hollow_reason("fix_test", cycle.before, cycle.after), "the end gate stays"


@pytest.mark.parametrize("before", [
    RunnerOutcome(passed=9, failed=1, returncode=1), RunnerOutcome(passed=9, errors=1, returncode=1)])
def test_fix_test_on_a_red_suite_is_still_accepted(cycle, repo, monkeypatch, before):
    cycle.before = before
    cycle.task = _task("fix_test", "Fix the failing test in tests/test_holographic.py", ["src/ouroboros/holographic.py"])
    assert _finish(cycle, repo).task.task_type == "fix_test"


@pytest.mark.parametrize("earlier,task_type", [
    # A name mentioned in passing, on either side.
    (f"Change {_q('item_coverage')} in src/ouroboros/backlog.py to call {_q('content_overlap')} once", "fix_bug"),
    # The function was given tests, not a fix.
    (f"Add tests for {_q('content_overlap')} in src/ouroboros/backlog.py", "add_test"),
])
def test_the_cycle_lets_a_first_fix_through(cycle, repo, earlier, task_type):
    """At least 18 fixes were turned away for these two reasons in 2026-12-18..24."""
    cycle.history = [_rec(earlier, "merged", task_type=task_type)]
    cycle.history[0].timestamp = time.time()
    cycle.task = _task("fix_bug", f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py to score empty input 0",
                       ["src/ouroboros/backlog.py", "tests/test_backlog.py"])
    cycle.changes = [CodeChange("src/ouroboros/backlog.py", BACKLOG, "def content_overlap(a, b):\n    return 1.0\n", "d")]
    result = _run(repo)
    assert result is not None and "content_overlap" in result.task.description


# --------------------------------------------------------- the backlog's head moves on

def _failing_item(repo, test, priority=8):
    from ouroboros import backlog
    return backlog.add_item(
        repo, "fix_bug", f"Decide and act on a failing test the agent wrote: {test} fails with 'assert 1 == 2'. "
        "Read the code under test and its docstring.", priority=priority, source="failing-new-test")


def _offered(ctx):
    return ctx.split("HIGH-PRIORITY BACKLOG ITEM", 1)[1].split("\n", 1)[0] if "HIGH-PRIORITY BACKLOG ITEM" in ctx else None


def test_a_backlog_item_in_a_forbidden_file_is_passed_over(cycle, repo, monkeypatch):
    """The head was a test of github_improvement.py, which the agent may not
    change, from 2026-12-10 to 12-24; 33 other items waited behind it."""
    for name in ("github_improvement", "config"):
        (repo / f"src/ouroboros/{name}.py").write_text("def f():\n    pass\n", encoding="utf-8")
    _failing_item(repo, "tests/test_github_improvement.py::TestX::test_low_confidence")
    _failing_item(repo, "tests/test_config_loading.py::test_defaults")
    _failing_item(repo, "tests/test_backlog_overlap.py::test_empty")
    seen = _asked(monkeypatch)
    _run(repo)
    assert "tests/test_backlog_overlap.py::test_empty" in _offered(seen[0])


def test_a_backlog_item_the_gates_would_refuse_is_passed_over(cycle, repo, monkeypatch):
    from ouroboros import backlog
    backlog.add_item(repo, "fix_bug", f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py for empty input", priority=9)
    _failing_item(repo, "tests/test_holographic_atoms.py::test_encode")
    cycle.history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged")]
    cycle.history[0].timestamp = time.time()
    seen = _asked(monkeypatch)
    _run(repo)
    assert "test_holographic_atoms" in _offered(seen[0])


def test_an_error_that_names_a_forbidden_file_does_not_block_the_item(cycle, repo, monkeypatch):
    from ouroboros import backlog
    for name in ("config", "config_schema"):
        (repo / f"src/ouroboros/{name}.py").write_text("", encoding="utf-8")
    backlog.add_item(repo, "fix_bug", "Decide and act on a failing test the agent wrote: tests/test_config_schema.py:: "
                     "fails with \"ImportError: cannot import name 'C' from 'ouroboros.config' (/x/config.py)\"", priority=8)
    seen = _asked(monkeypatch)
    _run(repo)
    assert "test_config_schema" in _offered(seen[0])


def test_no_offer_when_no_item_can_be_done(cycle, repo, monkeypatch):
    (repo / "src/ouroboros/config.py").write_text("", encoding="utf-8")
    _failing_item(repo, "tests/test_config_loading.py::test_defaults")
    seen = _asked(monkeypatch)
    _run(repo)
    assert _offered(seen[0]) is None


def _whole_cycle(repo):
    return improvement.run_improvement_cycle(MagicMock(), {}, config=SafetyConfig(reviewer_model="r"))


@pytest.mark.parametrize("proposal,counted", [
    # In the model's own words, as every real proposal was; refused by the cooldown.
    ("Add an empty-input guard to `content_overlap` in src/ouroboros/backlog.py for test_empty_is_zero", 1),
    ("Rework `content_overlap` in src/ouroboros/backlog.py", 0),
    (None, 0),
])
def test_a_refused_attempt_at_the_offered_item_counts(cycle, repo, monkeypatch, proposal, counted):
    """Every item stood at 0 attempts: a cycle whose proposals were all refused has no task to count."""
    from ouroboros import backlog
    _failing_item(repo, "tests/test_backlog_overlap.py::test_empty_is_zero")
    cycle.history = [_rec(f"Fix {_q('content_overlap')} in src/ouroboros/backlog.py", "merged")]
    cycle.history[0].timestamp = time.time()
    cycle.task = _task("fix_bug", proposal, ["src/ouroboros/backlog.py"]) if proposal else {}
    assert _whole_cycle(repo) is None
    assert backlog.load_backlog(repo)[0]["attempts"] == counted
