from ouroboros.llm import parse_json_reply

def test_parse_json_reply_tolerates_markdown_code_fences():
    backtick = chr(96)
    fence = backtick * 3
    content = (
        fence + 'json\n{\"ok\": true}\n' + fence + '\nall done }'
    )
    result = parse_json_reply(content)
    assert result == {"ok": True}

def test_parse_json_reply_tolerates_leading_trailing_whitespace():
    content = "   \n\t  {\"a\": 1}  \n\t   "
    result = parse_json_reply(content)
    assert result == {"a": 1}
