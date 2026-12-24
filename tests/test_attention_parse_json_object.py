from src.ouroboros.attention import _parse_json_object

def test_parse_json_object_none_input():
    assert _parse_json_object(None) is None

def test_parse_json_object_empty_string():
    assert _parse_json_object('') is None

def test_parse_json_object_valid_json_object():
    assert _parse_json_object('{"key": "value"}') == {'key': 'value'}

def test_parse_json_object_non_json_text():
    assert _parse_json_object('hello world') is None

def test_parse_json_object_malformed_json():
    assert _parse_json_object('{"key": "value"') is None

def test_parse_json_object_skips_leading_prose_brace():
    reply = 'Status: {pending}\nResult: {"title": "Example", "content": "Body text"}'
    assert _parse_json_object(reply) == {"title": "Example", "content": "Body text"}
