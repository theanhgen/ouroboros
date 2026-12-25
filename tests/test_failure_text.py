"""The model is told why a test failed, not only that it did.

Every failure in the 29 dev bench tasks (115 of 115, 2026-12-24) reached the
identify prompt with a message that was blank or cut to "...", because pytest
fits its summary lines to 80 columns, and the traceback was left out.
"""

from types import SimpleNamespace

import pytest

from ouroboros import community_improvement, improvement, test_runner
from ouroboros.config import SafetyConfig
from ouroboros.test_runner import FailureDetail, RunnerOutcome

FAILING = '''
import pytest

def clamp(v):
    return v

def test_a_value_above_the_limit_is_clamped_to_the_limit_and_not_returned_as_is():
    print("noise " * 200)
    assert clamp(130) == 100, "clamp let 130 through"

@pytest.mark.parametrize("v", ["a value long enough to push the header past eighty columns of terminal"])
def test_param(v):
    raise ValueError(f"cannot read {v!r}")

def test_chained():
    try:
        {}["inner"]
    except KeyError as exc:
        raise RuntimeError("outer failure explained in full, well past the width of one terminal line") from exc
'''


@pytest.fixture(scope="module")
def failures(tmp_path_factory):
    root = tmp_path_factory.mktemp("failing")
    (root / "tests").mkdir()
    (root / "tests" / "test_clamp.py").write_text(FAILING, encoding="utf-8")
    out = test_runner._run_pytest(root, 60, with_cov=False, parallel=False)
    assert out.failed == 3
    return {f.test_name.split("[")[0]: f for f in out.failure_details}


def test_messages_are_complete_whatever_the_terminal_width(failures):
    clamped = failures["test_a_value_above_the_limit_is_clamped_to_the_limit_and_not_returned_as_is"]
    assert clamped.message == "AssertionError: clamp let 130 through"
    assert failures["test_param"].message.startswith("ValueError: cannot read 'a value long enough")
    assert failures["test_param"].message.endswith("terminal'")
    assert failures["test_chained"].message == (
        "RuntimeError: outer failure explained in full, well past the width of one terminal line")


def test_the_description_carries_message_and_traceback_without_captured_output(failures):
    text = test_runner.describe_failures(list(failures.values()))
    assert "clamp let 130 through" in text
    assert "assert 130 == 100" in text
    assert "noise" not in text


def _fail(name, message, tb):
    return FailureDetail(test_name=name, file="tests/test_x.py", line=None, message=message, traceback=tb)


def _deep(error):
    frames = "".join(f"src/ouroboros/a.py:{i}: in step_{i}\n    step_{i + 1}()\n" for i in range(200))
    return f"{frames}E   {error}\nE    +  where 1 = f()"


def test_a_long_traceback_keeps_the_innermost_frame_and_the_error():
    text = test_runner.describe_failures([_fail("test_deep", "AssertionError: assert 1 == 2", _deep("assert 1 == 2"))])
    assert "in step_199" in text and "E   assert 1 == 2" in text
    assert "in step_100\n" not in text
    assert len(text) < 1500


def test_the_description_is_bounded_and_says_what_it_left_out():
    many = [_fail(f"test_{i}", f"ValueError: bad {i}", _deep(f"ValueError: bad {i}")) for i in range(300)]
    text = test_runner.describe_failures(many)
    assert len(text) < 9000
    assert "test_0: ValueError: bad 0" in text and "more failing test(s)" in text


def test_one_cause_is_explained_once():
    same = [_fail(f"test_{i}", "ValueError: bad", _deep("ValueError: bad")) for i in range(5)]
    text = test_runner.describe_failures(same)
    assert text.count("in step_199") == 1
    assert all(f"test_{i}: ValueError: bad" in text for i in range(5))


# ------------------------------------------------- everywhere the model reads it

RED = RunnerOutcome(passed=9, failed=1, returncode=1, failure_details=[
    _fail("test_deep", "AssertionError: assert 1 == 2", _deep("assert 1 == 2"))])


def _explained(text):
    return "in step_199" in text and "E   assert 1 == 2" in text


def test_the_retry_after_a_regression_is_told(monkeypatch):
    assert _explained(improvement._format_failure_details(RED))


def test_the_run_tests_tool_tells(monkeypatch, tmp_path):
    monkeypatch.setattr(test_runner, "run_tests", lambda *_a, **_k: RED)
    assert _explained(improvement.ToolRunner(tmp_path).execute("run_tests", {}))


@pytest.mark.parametrize("ask", ["issue scouting", "community"])
def test_the_other_identify_prompts_tell(monkeypatch, tmp_path, ask):
    seen = []
    monkeypatch.setattr(improvement.llm, "identify_improvements",
                        lambda _c, _s, tests, *_a, **_k: seen.append(tests) or (None, "stop"))
    if ask == "issue scouting":
        improvement.identify_improvements(None, "summary", RED, [])
    else:
        monkeypatch.setattr(community_improvement, "get_repo_root", lambda: tmp_path)
        monkeypatch.setattr(community_improvement, "get_codebase_summary", lambda _r: "summary")
        monkeypatch.setattr(community_improvement, "run_tests", lambda _r: RED)
        monkeypatch.setattr(community_improvement, "load_history", lambda _r: [])
        community_improvement._step_identify(None, {}, SimpleNamespace(), SafetyConfig())
    assert _explained(seen[0])
