"""Failure location parsing and root-cause clustering in test_runner."""

import pytest

from ouroboros.test_runner import (
    FailureDetail,
    RunnerOutcome,
    _extract_error_type,
    _normalize_file_path,
    _parse_location_from_string,
    extract_failure_location,
)


def _failure(name="test_x", file="src/ouroboros/llm.py", line=10, message="ValueError: bad", traceback=""):
    return FailureDetail(test_name=name, file=file, line=line, message=message, traceback=traceback)


@pytest.mark.parametrize("text, expected", [
    ("src/foo.py:42: AssertionError", ("src/foo.py", 42)),
    ('  File "/repo/my dir/foo.py", line 7, in run', ("/repo/my dir/foo.py", 7)),
    ("Makefile:3 broke", ("Makefile", 3)),
    ("error in foo.py line 9", ("foo.py", 9)),
    ("nothing to see here", (None, None)),
    ("", (None, None)),
    (None, (None, None)),
])
def test_parse_location_formats(text, expected):
    assert _parse_location_from_string(text) == expected


def test_parse_location_skips_special_references():
    special = 'File "<frozen importlib._bootstrap>", line 1'
    assert _parse_location_from_string(special) == (None, None)
    assert _parse_location_from_string(special + '\nFile "/repo/foo.py", line 7') == ("/repo/foo.py", 7)


def test_extract_failure_location_prefers_message_then_traceback():
    tb = 'Traceback:\n  File "/repo/from_tb.py", line 7, in run'
    in_message = _failure(message="src/from_msg.py:5: ValueError", traceback=tb)
    in_traceback = _failure(message="ValueError: bad", traceback=tb)

    assert extract_failure_location(in_message) == ("src/from_msg.py", 5, tb)
    assert extract_failure_location(in_traceback) == ("/repo/from_tb.py", 7, tb)


@pytest.mark.parametrize("message, expected", [
    ("TypeError: expected str, got int", "TypeError"),  # the named type beats the "expected" hint
    ("KeyError: 'a'", "KeyError"),
    ("TypeError: benchmark() failed", "TypeError"),  # "mark" is no pytest mark here
    ("KeyError: 'skip'", "KeyError"),
    ("E   DeprecationWarning: old call", "DeprecationWarning"),
    ("assert 1 == 2", "AssertionError"),
    ("No module named 'x'", "ImportError"),
    ("Kaboom happened", "Kaboom"),  # unrecognized: first meaningful word, not "Unknown"
    ("error", "Unknown"),
    ("", "Unknown"),
    (None, "Unknown"),
])
def test_extract_error_type(message, expected):
    assert _extract_error_type(message) == expected


def test_normalize_file_path(tmp_path):
    assert _normalize_file_path("/repo/src/ouroboros/sub/mod.py") == "sub.mod"
    assert _normalize_file_path(str(tmp_path / "pkg" / "mod.py")).endswith(".pkg.mod")
    assert _normalize_file_path("") == "unknown"
    assert _normalize_file_path(None) == "unknown"


def test_failure_triage_groups_by_file_type_and_line_most_frequent_first():
    triage = RunnerOutcome(failure_details=[
        _failure("test_other_type", message="KeyError: 'k'"),
        _failure("test_a", file="/one/src/ouroboros/llm.py", message="ValueError: first"),
        _failure("test_other_line", line=None),
        _failure("test_other_file", file="/one/src/ouroboros/wiki.py"),
        _failure("test_b", file="/two/src/ouroboros/llm.py", message="ValueError: second"),
    ]).test_failure_triage()

    assert list(triage)[0] == "llm:ValueError:10"
    assert set(triage) == {
        "llm:ValueError:10", "llm:KeyError:10", "llm:ValueError:unknown", "wiki:ValueError:10",
    }
    top = triage["llm:ValueError:10"]
    assert top["count"] == 2
    assert [f["test_name"] for f in top["failures"]] == ["test_a", "test_b"]


def test_failure_triage_without_failures_is_empty():
    assert RunnerOutcome().test_failure_triage() == {}
