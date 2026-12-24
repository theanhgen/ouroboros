"""What counts as repeating finished work: the function a task is about.

At least 18 bug fixes were turned away in 2026-12-18..24 because their
description named, in passing, something changed that week (CLIBackendError 12
times), or because the function had just been given tests.
"""

import pytest

from ouroboros import lessons
from ouroboros.evaluation import EvaluationRecord

NOW = 1_800_000_000.0
BACKENDS = '''class CLIBackendError(RuntimeError):
    pass


def parse_claude_output(text):
    return text


def _run_agy(binary):
    return binary


def _run_claude(binary):
    return binary
'''
SRC, TEST = "src/ouroboros/backends.py", "tests/test_backends.py"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "src/ouroboros").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / SRC).write_text(BACKENDS, encoding="utf-8")
    (tmp_path / TEST).write_text("def test_old():\n    pass\n", encoding="utf-8")
    return tmp_path


def _did(description, task_type="fix_bug", outcome="merged"):
    return EvaluationRecord(task_id="t", task_type=task_type, description=description, outcome=outcome,
                            timestamp=NOW - 3600)


def _blocked(repo, history, description, task_type="fix_bug", files=(SRC, TEST)):
    return lessons.task_cooldown(task_type, description, files, history, repo, NOW)


RAISES = f"Change `parse_claude_output` in {SRC} to raise `CLIBackendError` instead of RuntimeError"
FIX_AGY = f"Fix `_run_agy` in {SRC} so its log is deleted when `CLIBackendError` is raised"


def test_a_name_mentioned_in_passing_does_not_block_a_fix(repo):
    assert _blocked(repo, [_did(RAISES)], FIX_AGY) is None


@pytest.mark.parametrize("described", [
    f"Fix {SRC}::_run_agy so the log is deleted when `CLIBackendError` is raised",
    f"Fix _run_agy in {SRC} so that `parse_claude_output` gets its text",
    f"In {SRC}, `_run_agy` leaks its log. When `CLIBackendError` is raised it is never deleted",
])
def test_the_function_is_recognised_however_it_is_written(repo, described):
    assert _blocked(repo, [_did(RAISES)], described) is None
    assert "_run_agy" in _blocked(repo, [_did(RAISES), _did(FIX_AGY)], described)


def test_a_fix_is_not_blocked_by_its_test_file(repo):
    """"Fix modify_runner_config in src/..." has no backticks, so it was keyed on
    the test file it lists, and any change to that file that week blocked it."""
    history = [_did(f"Add tests for `_run_claude` in {TEST}", "add_test")]
    assert _blocked(repo, history, f"Fix parse_claude_output in {SRC} to accept an empty reply") is None


@pytest.mark.parametrize("earlier", ["add_test", "refactor", "improve_docs"])
@pytest.mark.parametrize("outcomes", [["merged"], ["reverted"] * 3])
def test_other_work_on_a_function_does_not_block_a_fix_to_it(repo, earlier, outcomes):
    history = [_did(f"Work on `_run_agy` in {SRC}", earlier, o) for o in outcomes]
    assert _blocked(repo, history, FIX_AGY) is None
    assert _blocked(repo, history, f"Work on `_run_agy` in {SRC} again", earlier), "the same work again is"


def test_a_test_task_labelled_fix_bug_gets_no_exemption(repo):
    """#727: the label is the model's own."""
    history = [_did(f"Add tests for `_run_agy` in {SRC}", "add_test")]
    assert _blocked(repo, history, f"Add more tests for `_run_agy` in {SRC}", "fix_bug", files=(TEST,))


@pytest.mark.parametrize("task_type", ["fix_bug", "refactor", "add_test"])
def test_a_repeated_fix_is_still_blocked(repo, task_type):
    again = f"Fix `_run_agy` in {SRC} to also delete its log after `parse_claude_output` fails"
    assert "already changed" in _blocked(repo, [_did(FIX_AGY)], again, task_type)
    assert "failed 3 times" in _blocked(repo, [_did(FIX_AGY, outcome="failed")] * 3, again, task_type)
    assert _blocked(repo, [_did(FIX_AGY, outcome="failed")] * 2, again, task_type) is None


def test_every_function_a_task_lists_counts(repo):
    history = [_did(f"Add tests for `_run_claude` in {SRC}", "add_test")]
    listed = f"Add tests for `parse_claude_output`, `_run_agy` and `_run_claude` in {SRC}"
    assert "_run_claude" in _blocked(repo, history, listed, "add_test", files=("tests/test_new.py",))


def test_a_test_task_that_names_no_function_is_still_keyed_on_its_file(repo):
    history = [_did(f"Add tests to {TEST}", "add_test")]
    assert TEST in _blocked(repo, history, f"Extend {TEST} with more cases", "add_test", files=(TEST,))


def test_nothing_is_blocked_that_was_not_blocked_before(repo):
    """The gate got more exact, not stricter."""
    history = [_did(FIX_AGY)]
    free = f"Fix {SRC}::_run_agy so the log goes away"
    assert lessons.target_cooldown(lessons.task_targets(free, [SRC, TEST], repo), history, NOW) is None
    assert _blocked(repo, history, free) is None
