"""Deterministic tests for generate_code's edit-mismatch corrective round under truncation.

Covers the bug where a truncated corrective reply (empty content from
chat_completion after hitting max_tokens) made generate_code return None with
EditMismatch instead of retrying once with a shorter prompt.
"""

from unittest.mock import patch

from src.ouroboros.llm import generate_code

FILES = {"example.py": "print('hello')\n"}

# SEARCH block that cannot match anything in FILES -> apply_edit_blocks errors.
MISMATCH_REPLY = (
    "example.py\n"
    "<<<<<<< SEARCH\n"
    "print('goodbye')\n"
    "=======\n"
    "print('hello world')\n"
    ">>>>>>> REPLACE\n"
)

# SEARCH block that matches exactly -> applies cleanly.
VALID_REPLY = (
    "example.py\n"
    "<<<<<<< SEARCH\n"
    "print('hello')\n"
    "=======\n"
    "print('hello world')\n"
    ">>>>>>> REPLACE\n"
)

TRUNCATED_MSG = "TruncatedResponse: hit max_tokens=32000 (finish_reason=length)"

def _scripted_chat_completion(sequence):
    """Return a chat_completion stand-in consuming (content, usage, truncated) tuples."""
    iterator = iter(sequence)

    def _chat_completion(
        client,
        system_prompt,
        user_prompt,
        model=None,
        response_format=None,
        max_tokens=None,
        on_error=None,
        **kwargs,
    ):
        content, usage, truncated = next(iterator)
        if truncated and on_error is not None:
            on_error(TRUNCATED_MSG)
        return content, usage

    return _chat_completion

def test_edit_mismatch_then_truncated_corrective_then_valid_blocks():
    # Initial reply mismatches; corrective call is truncated; shorter retry
    # returns valid blocks -> generate_code returns the applied edits.
    sequence = [
        (MISMATCH_REPLY, {"prompt_tokens": 10, "completion_tokens": 5}, False),
        ("", {"prompt_tokens": 1, "completion_tokens": 0}, True),
        (VALID_REPLY, {"prompt_tokens": 8, "completion_tokens": 4}, False),
    ]
    with patch(
        "src.ouroboros.llm.chat_completion",
        side_effect=_scripted_chat_completion(sequence),
    ) as mock_cc:
        result, usage = generate_code(
            object(), "add a greeting", FILES, "keep it minimal", model="gpt-4o",
        )

    assert result is not None
    assert len(result) == 1
    assert result[0]["file_path"] == "example.py"
    assert result[0]["new_content"] == "print('hello world')\n"
    assert usage == {"prompt_tokens": 19, "completion_tokens": 9}
    # Initial call, corrective call, shorter-prompt retry.
    assert mock_cc.call_count == 3

def test_truncated_corrective_round_exhausts_retries_returns_none():
    # Initial reply mismatches; corrective call truncated; shorter retry also
    # truncated -> generate_code returns (None, usage) gracefully.
    sequence = [
        (MISMATCH_REPLY, {"prompt_tokens": 10, "completion_tokens": 5}, False),
        ("", {"prompt_tokens": 1, "completion_tokens": 0}, True),
        ("", {"prompt_tokens": 1, "completion_tokens": 0}, True),
    ]
    with patch(
        "src.ouroboros.llm.chat_completion",
        side_effect=_scripted_chat_completion(sequence),
    ) as mock_cc:
        result, usage = generate_code(
            object(), "add a greeting", FILES, "keep it minimal", model="gpt-4o",
        )

    assert result is None
    assert usage == {"prompt_tokens": 12, "completion_tokens": 5}
    # Initial call, corrective call, shorter-prompt retry.
    assert mock_cc.call_count == 3
