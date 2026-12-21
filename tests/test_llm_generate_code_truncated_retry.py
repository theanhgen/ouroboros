"""Regression tests for generate_code retry on truncated replies."""

from unittest.mock import MagicMock, patch

from src.ouroboros.llm import generate_code

USAGE = {"prompt_tokens": 100, "completion_tokens": 50}

VALID_BLOCKS = (
    "### example.py\n"
    "<<<<<<< SEARCH\n"
    "foo = 1\n"
    "=======\n"
    "bar = 1\n"
    ">>>>>>> REPLACE\n"
)

PLAN = "Rename foo to bar."
FILES = {"example.py": "foo = 1\n"}
CONSTRAINTS = "Keep behavior identical."

def test_truncated_then_valid_returns_edits_and_retries():
    client = MagicMock()
    calls = []

    def fake_chat(client_arg, system_prompt, user_prompt, model="gpt-4o",
                  response_format=None, max_tokens=8000, on_error=None):
        calls.append(user_prompt)
        if len(calls) == 1:
            # First reply is truncated: empty content with a length finish.
            on_error("TruncatedResponse: hit max_tokens=32000 (finish_reason=length)")
            return "", dict(USAGE)
        return VALID_BLOCKS, dict(USAGE)

    with patch("src.ouroboros.llm.chat_completion", side_effect=fake_chat), \
         patch("src.ouroboros.llm.prompts.load_program_section", return_value="edit system"):
        edits, usage = generate_code(client, PLAN, FILES, CONSTRAINTS)

    assert edits is not None
    assert len(edits) == 1
    assert edits[0]["file_path"] == "example.py"
    assert usage is not None
    assert usage["prompt_tokens"] == 200
    assert len(calls) == 2

def test_always_truncated_returns_none_and_retries_once():
    client = MagicMock()
    calls = []

    def fake_chat(client_arg, system_prompt, user_prompt, model="gpt-4o",
                  response_format=None, max_tokens=8000, on_error=None):
        calls.append(user_prompt)
        on_error("TruncatedResponse: hit max_tokens=32000 (finish_reason=length)")
        return "", dict(USAGE)

    with patch("src.ouroboros.llm.chat_completion", side_effect=fake_chat), \
         patch("src.ouroboros.llm.prompts.load_program_section", return_value="edit system"):
        edits, usage = generate_code(client, PLAN, FILES, CONSTRAINTS)

    assert edits is None
    assert usage is not None
    assert usage["prompt_tokens"] == 200
    assert len(calls) == 2
