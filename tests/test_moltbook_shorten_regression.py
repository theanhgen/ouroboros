from ouroboros.moltbook import _shorten

def test_shorten_500_chars_limit_400_respects_word_boundary():
    # 100 × "word" (4 chars) + 99 spaces = 499 chars, plus one trailing "x" = 500.
    # Index 397 sits inside word #80, so a naive slice at 397 splits a word.
    text = " ".join(["word"] * 100) + "x"
    assert len(text) == 500

    result = _shorten(text, limit=400)
    assert len(result) <= 400
    assert result.endswith("...")

    cut_index = len(result) - 3
    # The character right after the kept body must be a space, meaning we
    # stopped at a word boundary and did not cut mid-word.
    assert text[cut_index] == " "

def test_shorten_at_or_under_limit_returns_unchanged():
    assert _shorten("short", limit=10) == "short"
    assert _shorten("a" * 400, limit=400) == "a" * 400

def test_shorten_empty_string_returns_empty():
    assert _shorten("", limit=400) == ""
