"""Deterministic, offline unit tests for ``_pieces`` in ouroboros.bluesky.

``_pieces`` splits post text into parts that each respect the character
limit. These tests exercise it as a pure function: fixed inputs, fixed
limits, no network, no credentials, identical output on every run.
"""

from ouroboros.bluesky import _pieces

def _assert_all_parts_within_limit(parts, limit):
    """Every returned part must be a string of at most ``limit`` characters."""
    for part in parts:
        assert isinstance(part, str), f"non-string part: {part!r}"
        assert len(part) <= limit, (
            f"part exceeds limit: len={len(part)} > {limit}: {part!r}"
        )

def test_pieces_spaceless_sentence_over_limit_is_split_without_loss():
    # No spaces -> no word boundary to break on, so it must be split by
    # characters, losing nothing.
    limit = 10
    text = "z" * 25  # 25 chars, no spaces, over the limit

    parts = list(_pieces(text, limit))

    _assert_all_parts_within_limit(parts, limit)
    assert len(parts) >= 2
    assert "".join(parts) == text  # every character preserved, in order

def test_pieces_sentence_with_spaces_breaks_at_word_boundaries():
    # Spaces available -> split between words, never through them.
    limit = 12  # forces several parts; every word fits on its own
    words = ("the", "quick", "brown", "fox", "jumps", "over", "lazy", "dogs")
    text = " ".join(words)

    parts = list(_pieces(text, limit))

    _assert_all_parts_within_limit(parts, limit)
    assert len(parts) >= 2
    # Re-joining with a single space rebuilds the original sentence:
    # whole words only, nothing dropped or duplicated.
    assert " ".join(parts) == text

def test_pieces_short_sentence_fits_in_one_part():
    # Text within the limit comes back as a single unchanged part.
    limit = 300
    text = "A short sentence that fits in a single post."

    parts = list(_pieces(text, limit))

    _assert_all_parts_within_limit(parts, limit)
    assert parts == [text]

def test_pieces_empty_input_returns_no_parts():
    # Empty input yields no parts.
    limit = 300

    parts = list(_pieces("", limit))

    _assert_all_parts_within_limit(parts, limit)
    assert parts == []
