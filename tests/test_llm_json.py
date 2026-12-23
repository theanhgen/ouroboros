from ouroboros.llm import _extract_json_object

def test_extract_json_from_mixed_text():
    # Plain text surrounding a JSON object
    text = 'The analysis is complete: {"status": "ok", "count": 42} end.'
    assert _extract_json_object(text) == {"status": "ok", "count": 42}

    # JSON inside a Markdown code fence
    fenced = "```json\n{\"name\": \"test\", \"value\": 1}\n```"
    assert _extract_json_object(fenced) == {"name": "test", "value": 1}

def test_extract_nested_json_object():
    text = 'Result: {"outer": {"inner": {"deep": true}, "list": [1, 2, 3]}}'
    assert _extract_json_object(text) == {
        "outer": {"inner": {"deep": True}, "list": [1, 2, 3]}
    }

    fenced = "```\n{\"config\": {\"setting\": {\"enabled\": false}}}\n```"
    assert _extract_json_object(fenced) == {"config": {"setting": {"enabled": False}}}

def test_malformed_json_returns_none():
    assert _extract_json_object("{invalid json") is None
    assert _extract_json_object("```json\n{\"key\": }\n```") is None
    assert _extract_json_object("no json here at all") is None

def test_empty_or_null_input_returns_none():
    assert _extract_json_object("") is None
    assert _extract_json_object("   ") is None
    assert _extract_json_object(None) is None  # type: ignore[arg-type]
