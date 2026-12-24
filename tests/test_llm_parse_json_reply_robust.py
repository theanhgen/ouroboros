"""Regression tests for ouroboros.llm.parse_json_reply."""

import pytest

from ouroboros.llm import parse_json_reply

def test_plain_json_object_parses():
    assert parse_json_reply('{"key": "value"}') == {"key": "value"}

def test_json_wrapped_in_markdown_fences_parses():
    reply = "```json\n{\"key\": \"value\"}\n```"
    assert parse_json_reply(reply) == {"key": "value"}

def test_json_preceded_by_brace_containing_prose_parses_real_object():
    # The first '{' belongs to prose ('{pending}'); the real JSON follows.
    reply = 'Status: {pending}\nResult: {"key": "value"}'
    assert parse_json_reply(reply) == {"key": "value"}

def test_json_followed_by_trailing_prose_parses():
    reply = '{"key": "value"} all done.'
    assert parse_json_reply(reply) == {"key": "value"}

def test_input_with_no_json_raises_value_error():
    with pytest.raises(ValueError):
        parse_json_reply("Just prose, no JSON here.")
    with pytest.raises(ValueError):
        parse_json_reply(None)
