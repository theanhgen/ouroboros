import json

import pytest

from ouroboros.llm import parse_json_reply

def test_parse_json_reply_none_raises_json_decode_error():
    with pytest.raises(json.JSONDecodeError):
        parse_json_reply(None)

def test_parse_json_reply_empty_string_raises_json_decode_error():
    with pytest.raises(json.JSONDecodeError):
        parse_json_reply("")

def test_parse_json_reply_valid_json_object_returns_dict():
    result = parse_json_reply('{"name": "Ouroboros", "version": 1}')
    assert isinstance(result, dict)
    assert result == {"name": "Ouroboros", "version": 1}

def test_parse_json_reply_markdown_fences_extracted():
    reply = "```json\n{\"status\": \"ok\"}\n```"
    result = parse_json_reply(reply)
    assert isinstance(result, dict)
    assert result == {"status": "ok"}

def test_parse_json_reply_prose_extraction_first_last_brace():
    reply = 'Here is the result: {"success": true} end of message.'
    result = parse_json_reply(reply)
    assert isinstance(result, dict)
    assert result == {"success": True}

def test_parse_json_reply_non_dict_raises_value_error():
    with pytest.raises(ValueError):
        parse_json_reply("[1, 2, 3]")

def test_parse_json_reply_malformed_raises_json_decode_error():
    with pytest.raises(json.JSONDecodeError):
        parse_json_reply("{invalid json")
