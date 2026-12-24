from ouroboros.moltbook import _shorten

def test_moltbook_shorten_exceeds_limit():
    # Text longer than limit is shortened to at most limit characters
    assert len(_shorten("1234567890123", 10)) == 10

    # Text with spaces, cut on word boundary to fill the limit
    assert _shorten("A B C D E F", 10) == "A B C D..."

    # Text shorter than limit is unchanged
    assert _shorten("Short", 10) == "Short"

    # Exact limit text is unchanged
    assert _shorten("1234567890", 10) == "1234567890"
