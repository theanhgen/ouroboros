from ouroboros.moltbook import _shorten

def test_shorten_never_exceeds_limit():
    # Normal case (already works)
    assert _shorten("ABCDEFG", 5) == "AB..."

    # Bug: limit < 3 makes text[:limit-3] slice from the end,
    # so the result is far longer than `limit`.
    result = _shorten("ABCDEFG", 2)
    assert len(result) <= 2, f"Expected <= 2 chars, got {len(result)!r}: {result!r}"

    result = _shorten("ABCDEFG", 1)
    assert len(result) <= 1

    result = _shorten("ABCDEFG", 0)
    assert result == ""
