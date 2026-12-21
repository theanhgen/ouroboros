from ouroboros.llm import estimate_tokens, _cut_at_line_start, _cut_to_line_start

def test_estimate_tokens_empty():
    assert estimate_tokens("") == 0

def test_estimate_tokens_exact_multiple_of_three():
    assert estimate_tokens("abcdef") == 2

def test_estimate_tokens_not_multiple_of_three():
    assert estimate_tokens("abcd") == 2
    assert estimate_tokens("abcde") == 2

def test_cut_at_line_start_with_newlines():
    assert _cut_at_line_start("line1\nline2\nline3") == "line1\nline2\n"

def test_cut_at_line_start_no_newline():
    text = "no newlines here"
    assert _cut_at_line_start(text) == text

def test_cut_to_line_start_with_newline():
    assert _cut_to_line_start("line1\nline2\nline3") == "line2\nline3"

def test_cut_to_line_start_no_newline():
    text = "no newlines here"
    assert _cut_to_line_start(text) == text
