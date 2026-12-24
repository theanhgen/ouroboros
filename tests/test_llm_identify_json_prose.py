"""Regression test for identify_improvements JSON extraction.

A model reply can carry prose that contains braces before the real JSON
object, e.g. ``Status: {pending}\nResult: {"task_type": "fix_bug"}``.
identify_improvements must use parse_json_reply (hunt each '{') rather than
naively slicing from the first '{' to the last '}', which yields invalid JSON
and burns a fallback call.
"""

from unittest.mock import MagicMock, patch

try:
    from ouroboros.llm import identify_improvements
    MODULE = "ouroboros.llm"
except ImportError:  # src-layout without an installed package
    from src.ouroboros.llm import identify_improvements  # type: ignore[no-redef]
    MODULE = "src.ouroboros.llm"

def _make_completion_response(content: str) -> MagicMock:
    """Build a create_completion double whose message carries the given text."""
    message = MagicMock()
    message.tool_calls = None
    message.content = content
    choice = MagicMock()
    choice.message = message
    response = MagicMock()
    response.choices = [choice]
    response.usage = None
    return response

def test_identify_improvements_parses_json_amid_prose():
    prose_reply = 'Status: {pending}\nResult: {"task_type": "fix_bug"}'
    fake_response = _make_completion_response(prose_reply)

    with patch(f"{MODULE}.create_completion", return_value=fake_response):
        result, error = identify_improvements(
            MagicMock(), "summary", "test results", "history"
        )

    assert error is None, f"expected no error, got {error!r}"
    assert result == {"task_type": "fix_bug"}, result
