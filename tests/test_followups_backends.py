"""Behaviours the auto-filed "add tests" backlog asked for that nothing asserted."""

import time
from types import SimpleNamespace
from unittest import mock

import pytest

from ouroboros import attention, backends, community_improvement, moltbook
from ouroboros.config import SafetyConfig
from ouroboros.improvement import CodeChange, ImprovementResult, ImprovementTask

QUOTA = "RESOURCE_EXHAUSTED (code 429): Individual quota reached.{reset}), retrying in 4s\n"


# -- backends --


def test_agy_quota_error_reads_the_last_hit(tmp_path):
    log = tmp_path / "agy.log"
    log.write_text(
        QUOTA.format(reset=" Resets in 9s.") + QUOTA.format(reset=" Resets in 1h4m22s.") + "unrelated\n"
    )
    message, seconds = backends._agy_quota_error(str(log))
    assert message == "Individual quota reached. Resets in 1h4m22s."
    assert seconds == 3600 + 4 * 60 + 22


def test_agy_quota_error_without_a_usable_hit(tmp_path):
    log = tmp_path / "agy.log"
    log.write_text(QUOTA.format(reset=""))
    assert backends._agy_quota_error(str(log)) == ("Individual quota reached.", None)
    log.write_text("Print mode: starting\n")
    assert backends._agy_quota_error(str(log)) is None
    assert backends._agy_quota_error(str(tmp_path / "missing.log")) is None


def test_resolve_binary_skips_a_file_that_is_not_executable(tmp_path, monkeypatch):
    plain, runnable = tmp_path / "a", tmp_path / "b"
    for directory, mode in ((plain, 0o644), (runnable, 0o755)):
        directory.mkdir()
        (directory / "claude").write_text("#!/bin/sh\n")
        (directory / "claude").chmod(mode)
    monkeypatch.setattr(backends.shutil, "which", lambda name: None)
    monkeypatch.setattr(backends, "_EXTRA_BIN_DIRS", (str(plain), str(runnable)))
    assert backends.resolve_binary("claude") == str(runnable / "claude")


def test_agent_prompt_carries_the_task_the_plan_and_the_limits():
    config = SimpleNamespace(
        forbidden_modification_paths=("secrets/",),
        allowed_modification_paths=("src/", "tests/"),
        max_changed_files_per_pr=7,
        max_lines_changed_per_pr=432,
    )
    task = SimpleNamespace(task_type="fix_bug", description="Stop the leak")
    prompt = backends._build_agent_prompt(task, "1. Close the handle", config)
    assert "## Task (fix_bug)\nStop the leak" in prompt
    assert "## Plan\n1. Close the handle" in prompt
    assert "at most 7 files" in prompt
    assert "at most 432 lines" in prompt
    assert "Only edit files under: src/, tests/\n" in prompt
    assert "NEVER edit any of: secrets/," in prompt


# -- attention --


def test_clip_normalises_whitespace_and_stays_within_the_limit():
    assert attention._clip(None, 5) == ""
    assert attention._clip(" a\n b ", 5) == "a b"
    assert attention._clip("abcde", 5) == "abcde"
    assert attention._clip("abcdef", 5) == "abcd\u2026"


def test_reason_names_missing_feedback():
    assert attention._reason(None) == attention._reason("  ") == "no reason recorded"
    assert attention._reason("Out of  scope: a: b") == "Out of scope"


# -- moltbook --


def test_shorten_cuts_to_the_limit_including_the_ellipsis():
    assert moltbook._shorten("abcdefgh", 8) == "abcdefgh"
    assert moltbook._shorten("abcdefghi", 8) == "abcde..."


def test_post_and_comment_urls_need_their_ids():
    assert moltbook._post_url("p1") == "https://www.moltbook.com/post/p1"
    assert moltbook._comment_url("p1", "c1") == "https://www.moltbook.com/post/p1#comment-c1"
    assert moltbook._post_url(None) is None
    assert moltbook._comment_url("p1", None) is None
    assert moltbook._comment_url(None, "c1") is None


# -- community_improvement --


@pytest.mark.parametrize("hours_ago, identifies", [(71, False), (73, True)])
def test_community_step_waits_out_the_interval(hours_ago, identifies):
    state = {"last_community_improvement_start": int(time.time()) - hours_ago * 3600}
    cfg = moltbook.RunnerConfig(community_improvement_interval_hours=72)
    with mock.patch.object(community_improvement, "get_repo_root"), \
            mock.patch.object(community_improvement.git_ops, "has_open_improvement_prs", return_value=False), \
            mock.patch.object(community_improvement, "_step_identify", return_value="identified") as identify:
        result = community_improvement.step_community_improvement(None, state, None, cfg, SafetyConfig())
    assert result == ("identified" if identifies else None)
    assert identify.called is identifies


def test_community_pr_body_credits_the_commenter_or_admits_the_fallback():
    task = ImprovementTask("t1", "fix_bug", "Stop the leak", ["a.py"], "it leaks")
    changes = [CodeChange(file_path="a.py", original_content="", new_content="x", description="close it")]
    result = ImprovementResult(task=task, status="success")
    comment = {"author": "alice", "content": "close the handle"}

    credited = community_improvement._build_community_pr_body(
        task, changes, result, {"post_id": "p1", "selected_comment": comment}
    )
    assert "**alice**" in credited and "> close the handle" in credited
    assert "https://www.moltbook.com/post/p1" in credited
    assert "- `a.py`: close it" in credited
    assert "LLM-only fallback" not in credited

    fallback = community_improvement._build_community_pr_body(
        task, changes, result, {"fallback_used": True, "selected_comment": comment}
    )
    assert "LLM-only fallback" in fallback
    assert "alice" not in fallback and "Moltbook Post" not in fallback
