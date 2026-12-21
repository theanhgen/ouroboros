"""Test that generate_code retries once with a shorter prompt when the
no-SEARCH/REPLACE-blocks corrective reply is truncated by max_tokens."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from ouroboros.llm import generate_code

def _make_response(content: str, finish_reason: str = "stop"):
    choice = SimpleNamespace(
        message=SimpleNamespace(content=content),
        finish_reason=finish_reason,
    )
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=50)
    return SimpleNamespace(choices=[choice], usage=usage)

def test_no_blocks_truncated_retry_retries_with_shorter_prompt():
    client = MagicMock()
    calls = {"n": 0}
    errors = []

    def create_side_effect(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            # First reply: prose, no SEARCH/REPLACE blocks.
            return _make_response("I would refactor the function to be clearer.", "stop")
        if calls["n"] == 2:
            # Corrective "no blocks" reply: truncated by max_tokens.
            return _make_response("", "length")
        # Shorter retry: valid SEARCH/REPLACE blocks.
        return _make_response(
            "### foo.py\n<<<<<<< SEARCH\nold\n=======\nnew\n>>>>>>> REPLACE\n",
            "stop",
        )

    client.chat.completions.create.side_effect = create_side_effect

    result, usage = generate_code(
        client,
        plan="refactor foo",
        files={"foo.py": "old\n"},
        constraints="",
        on_error=errors.append,
    )

    # The corrective reply was truncated, so a shorter prompt must be tried.
    assert calls["n"] == 3, calls
    assert result is not None
    assert len(result) == 1
    assert result[0]["file_path"] == "foo.py"
    assert result[0]["new_content"] == "new\n"
    # EmptyChanges must not be reported after the shorter retry succeeds.
    assert not any("EmptyChanges" in e for e in errors), errors
