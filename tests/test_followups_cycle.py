"""Behaviours of the improvement cycle that the auto-filed "add tests" issues
asked for and no other test asserts."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ouroboros import evaluation, git_ops, github_improvement, issue_scouting, metrics
from ouroboros.evaluation import EvaluationRecord
from ouroboros.github_improvement import GitHubIssue, IssueResolutionResult
from ouroboros.improvement import ImprovementTask
from ouroboros.improvement_runner import _next_due_ts, _retry_delay_seconds
from ouroboros.moltbook import RunnerConfig
from ouroboros.test_runner import RunnerOutcome


# -- issue_scouting (#484, #569) ---------------------------------------------

@pytest.fixture
def scout(monkeypatch):
    """run_issue_scouting_cycle with everything outside the module replaced."""
    mocks = SimpleNamespace(
        identify=MagicMock(return_value=ImprovementTask("t", "fix_bug", "x" * 100, [], "")),
        create=MagicMock(return_value="https://github.com/o/r/issues/1"),
    )
    monkeypatch.setattr(issue_scouting, "load_history", lambda root: [])
    monkeypatch.setattr(issue_scouting, "get_codebase_summary", lambda root: "summary")
    monkeypatch.setattr(
        issue_scouting, "run_tests",
        lambda root: RunnerOutcome(passed=12, failed=3, errors=0, returncode=1),
    )
    monkeypatch.setattr(issue_scouting, "identify_improvements", mocks.identify)
    monkeypatch.setattr(git_ops, "find_open_issue_by_marker", lambda root, marker: None)
    monkeypatch.setattr(git_ops, "create_issue", mocks.create)
    mocks.run = lambda: issue_scouting.run_issue_scouting_cycle(object(), Path("/repo"))
    return mocks


def test_scout_issue_carries_the_task_and_the_test_state(scout):
    task = ImprovementTask(
        "t", "fix_bug", "Tighten retries", ["src/ouroboros/a.py", "tests/test_a.py"], "It double-submits.",
    )
    scout.identify.return_value = task
    scout.run()

    _root, title, body = scout.create.call_args.args
    assert title == "[ouroboros] scout fix_bug: Tighten retries"
    for expected in ("Tighten retries", "It double-submits.", "- `src/ouroboros/a.py`",
                     "- `tests/test_a.py`", "12 passed", "3 failed"):
        assert expected in body
    # The marker is what the next cycle finds the issue by.
    assert git_ops.make_auto_issue_marker("fix_bug", "Tighten retries", task.target_files) in body


def test_scout_issue_for_a_sparse_task(scout):
    scout.run()
    _root, title, body = scout.create.call_args.args
    assert title == "[ouroboros] scout fix_bug: " + "x" * 72
    assert "No extra evidence provided." in body
    assert "No specific files suggested" in body

    scout.identify.return_value = ImprovementTask("t", "fix_bug", "  ", [], "")
    scout.run()
    assert scout.create.call_args.args[1].endswith(": unspecified improvement")


def test_scout_is_idle_without_a_task_and_failed_when_filing_fails(scout):
    scout.create.side_effect = RuntimeError("gh down")
    result = scout.run()
    assert result.status == "failed" and "gh down" in result.message
    assert result.issue_url is None

    scout.create.reset_mock()
    scout.identify.return_value = None
    assert scout.run().status == "idle"
    scout.create.assert_not_called()


# -- github_improvement (#487) -----------------------------------------------

@pytest.fixture
def github_cycle(monkeypatch):
    issue = GitHubIssue(7, "t", "b", "owner", "u")
    mocks = SimpleNamespace(
        open_prs=MagicMock(return_value=False),
        analyze=MagicMock(return_value={"confidence": 0.6}),
        fix=MagicMock(return_value=IssueResolutionResult(7, "success", pr_url="http://pr/1")),
        merge=MagicMock(),
    )
    monkeypatch.setattr(github_improvement, "get_open_issues", lambda root: [issue])
    monkeypatch.setattr(github_improvement, "analyze_issue", mocks.analyze)
    monkeypatch.setattr(github_improvement, "apply_github_fix", mocks.fix)
    monkeypatch.setattr(git_ops, "has_open_improvement_prs", mocks.open_prs)
    monkeypatch.setattr(git_ops, "auto_merge_pr", mocks.merge)
    mocks.run = lambda **kw: github_improvement.run_github_improvement_cycle(object(), Path("/repo"), **kw)
    return mocks


@pytest.mark.parametrize("open_prs", [True, None])
def test_github_cycle_opens_no_second_pr(github_cycle, open_prs):
    """None means the lookup failed, which is not permission to go ahead."""
    github_cycle.open_prs.return_value = open_prs
    assert [r.status for r in github_cycle.run()] == ["skipped"]
    github_cycle.analyze.assert_not_called()
    github_cycle.fix.assert_not_called()


@pytest.mark.parametrize("analysis", [{}, {"plan": ["x"]}, {"confidence": 0.59}])
def test_github_cycle_skips_a_weak_analysis(github_cycle, analysis):
    github_cycle.analyze.return_value = analysis
    assert [r.status for r in github_cycle.run()] == ["skipped"]
    github_cycle.fix.assert_not_called()


def test_github_cycle_auto_merges_only_when_asked_and_only_a_real_pr(github_cycle):
    assert [r.pr_url for r in github_cycle.run()] == ["http://pr/1"]
    github_cycle.merge.assert_not_called()

    github_cycle.run(enable_auto_merge=True)
    github_cycle.merge.assert_called_once_with(Path("/repo"), "http://pr/1")

    github_cycle.merge.reset_mock()
    github_cycle.fix.return_value = IssueResolutionResult(7, "failed", error="Tests failed")
    assert [r.status for r in github_cycle.run(enable_auto_merge=True)] == ["failed"]
    github_cycle.merge.assert_not_called()


@pytest.mark.parametrize("tests", [
    MagicMock(return_value=RunnerOutcome(passed=1, failed=1, errors=0, returncode=1)),
    MagicMock(side_effect=RuntimeError("runner died")),
], ids=["tests-fail", "runner-raises"])
def test_a_rejected_github_fix_leaves_no_edits_behind(monkeypatch, tmp_path, tests):
    """Checkout carried them back to main, which blocks every later cycle."""
    git = _repo(tmp_path, "main")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_old.py").write_text("OLD = 1\n")
    git("add", ".")
    git("commit", "-qm", "tests")
    fix = {"explanation": "e", "changes": [
        {"file_path": "tests/test_old.py", "new_content": "OLD = 2\n"},
        {"file_path": "tests/test_new.py", "new_content": "NEW = 1\n"},
    ]}
    monkeypatch.setattr(github_improvement.llm, "chat_completion", lambda *a, **k: (json.dumps(fix), None))
    monkeypatch.setattr(github_improvement.test_runner, "run_tests", tests)

    result = github_improvement.apply_github_fix(object(), GitHubIssue(7, "t", "b", "owner", "u"), {}, tmp_path)

    assert result.status == "failed"
    assert tests.called
    assert git("branch", "--show-current") == "main"
    assert git("status", "--porcelain") == ""


# -- evaluation (#492) -------------------------------------------------------

@pytest.mark.parametrize(("age_hours", "close_works", "outcome"), [
    (80.0, True, "closed"),
    (80.0, False, "success"),   # still open on GitHub, so keep polling it
    (30.0, True, "success"),    # old enough to warn about, not to close
    (None, True, "success"),    # age unknown: never close someone's work on a guess
])
def test_only_an_abandoned_open_pr_is_closed(monkeypatch, tmp_path, age_hours, close_works, outcome):
    url = "https://github.com/o/r/pull/1"
    record = EvaluationRecord("t", "fix_bug", "d", pr_url=url, outcome="success", timestamp=1000.0)
    evaluation._history_storage(tmp_path).append_improvement(record.to_dict())
    close = MagicMock(return_value=close_works)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: MagicMock(stdout="OPEN\n"))
    monkeypatch.setattr(git_ops, "get_pr_age_hours", lambda root, pr: age_hours)
    monkeypatch.setattr(git_ops, "close_pr", close)
    monkeypatch.setattr(git_ops, "get_pr_feedback", lambda root, pr: "")

    evaluation.check_pr_outcomes(tmp_path)

    assert close.called is (age_hours == 80.0)
    assert [r.outcome for r in evaluation.load_history(tmp_path)] == [outcome]


# -- improvement_runner (#525) -----------------------------------------------

def test_retry_delay_doubles_up_to_the_normal_interval():
    cfg = RunnerConfig(self_improvement_retry_minutes=60, improvement_interval_hours=6)
    hours = [_retry_delay_seconds(cfg, n) / 3600 for n in (0, 1, 2, 3, 4, 50)]
    assert hours == [1, 1, 2, 4, 6, 6]
    # A zero retry interval must not become a busy loop.
    assert _retry_delay_seconds(RunnerConfig(self_improvement_retry_minutes=0), 1) == 60


def test_next_due_prefers_the_stored_time_over_the_last_attempt():
    cfg = RunnerConfig(improvement_interval_hours=6)
    assert _next_due_ts({"next_due_ts": 5000, "last_attempt": 1000}, cfg) == 5000
    assert _next_due_ts({"next_due_ts": None, "last_attempt": 1000}, cfg) == 1000 + 6 * 3600
    assert _next_due_ts({}, cfg) is None


# -- git_ops (#539) ----------------------------------------------------------

def _repo(tmp_path, branch):
    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True,
        ).stdout.strip()

    git("init", "-q", "-b", branch)
    for key, value in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
        git("config", key, value)
    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / "b.txt").write_text("b\n")
    git("add", ".")
    git("commit", "-qm", "init")
    return git


def test_commit_changes_commits_only_the_named_files(tmp_path):
    git = _repo(tmp_path, "main")
    (tmp_path / "a.txt").write_text("changed\n")
    (tmp_path / "b.txt").write_text("someone else's edit\n")

    commit = git_ops.commit_changes(tmp_path, "msg", ["a.txt"])

    assert commit == git("rev-parse", "HEAD")
    assert git("show", "--name-only", "--format=%s", "HEAD").split() == ["msg", "a.txt"]
    assert git("status", "--porcelain") == "M b.txt"
    with pytest.raises(ValueError):
        git_ops.commit_changes(tmp_path, "msg", [])


@pytest.mark.parametrize("trunk", ["main", "master"])
def test_branch_round_trip_ends_on_the_trunk(tmp_path, trunk):
    git = _repo(tmp_path, trunk)
    git_ops.create_branch(tmp_path, "work")
    (tmp_path / "a.txt").write_text("work\n")
    git_ops.commit_changes(tmp_path, "work", ["a.txt"])

    git_ops.checkout_main(tmp_path)
    assert git_ops.current_branch(tmp_path) == trunk
    assert (tmp_path / "a.txt").read_text() == "a\n"
    git_ops.checkout_branch(tmp_path, "work")
    assert (tmp_path / "a.txt").read_text() == "work\n"

    git_ops.checkout_branch(tmp_path, trunk)
    git_ops.delete_branch(tmp_path, "work")  # unmerged, so this has to be a forced delete
    assert git("branch", "--format=%(refname:short)") == trunk


def test_push_and_pr_name_the_branch_explicitly(monkeypatch):
    run = MagicMock(return_value=MagicMock(stdout="https://github.com/o/r/pull/1\n"))
    monkeypatch.setattr(subprocess, "run", run)

    git_ops.push_branch(Path("/repo"), "work")
    assert run.call_args.args[0][-2:] == ["origin", "work"]

    assert git_ops.create_pr(Path("/repo"), "T", "B", head="work") == "https://github.com/o/r/pull/1"
    cmd = run.call_args.args[0]
    assert cmd[:3] == ["gh", "pr", "create"]
    options = dict(zip(cmd[3::2], cmd[4::2]))
    assert options == {"--title": "T", "--body": "B", "--base": "main", "--head": "work"}


# -- metrics (#642) ----------------------------------------------------------

def test_policy_violations_from_partial_snapshots():
    """Older snapshots lack some policy keys, or hold something else there."""
    messages = metrics._policy_violation_messages
    assert messages({}) == []
    assert messages({"policy_scope": None, "policy_import": "n/a", "policy_size": {"is_valid": True}}) == []
    assert messages({
        "policy_size": {"violations": ["too big"]},
        "policy_scope": {"violations": ["out of scope", "forbidden"]},
    }) == ["out of scope", "forbidden", "too big"]


def test_policy_results_need_changes_to_judge():
    assert metrics._derive_policy_results(SimpleNamespace()) == {}
    clean = SimpleNamespace(
        file_path="src/ouroboros/x.py", original_content="", new_content="A = 1\n",
    )
    derived = metrics._derive_policy_results(SimpleNamespace(changes=[clean]))
    assert [list(derived[k]) for k in ("policy_scope", "policy_import", "policy_size")] == [[], [], []]
