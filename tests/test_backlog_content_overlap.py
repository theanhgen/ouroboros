"""Tests for content_overlap function in backlog module."""

import pytest
from src.ouroboros.backlog import content_overlap, _normalize_content_words


class TestContentOverlap:
    """Test cases for content_overlap function."""

    def test_both_empty_strings(self):
        """Test two empty strings return 0.0."""
        assert content_overlap("", "") == 0.0

    def test_both_whitespace_strings(self):
        """Test two whitespace-only strings return 0.0."""
        assert content_overlap("   ", "   ") == 0.0

    def test_both_normalize_to_empty(self):
        """Test strings that normalize to empty sets (filler words only)."""
        # "a an the" and "it is" both normalize to empty sets after filtering
        assert content_overlap("a an the", "it is") == 0.0

    def test_one_empty_one_content(self):
        """Test one empty string and one with content returns 0.0."""
        assert content_overlap("hello", "") == 0.0
        assert content_overlap("", "hello") == 0.0

    def test_partial_overlap(self):
        """Test partial word overlap returns correct Jaccard similarity."""
        # "hello world" vs "hello" -> intersection={"hello"}, union={"hello", "world"} -> 1/2 = 0.5
        assert content_overlap("hello world", "hello") == 0.5

    def test_exact_match(self):
        """Test identical strings return 1.0."""
        assert content_overlap("fix bug", "fix bug") == 1.0

    def test_no_overlap(self):
        """Test completely different content returns 0.0."""
        assert content_overlap("add new feature", "completely different task") == 0.0

    def test_case_insensitive(self):
        """Test that comparison is case insensitive."""
        assert content_overlap("Fix Bug", "fix bug") == 1.0

    def test_punctuation_handling(self):
        """Test that punctuation is stripped correctly."""
        assert content_overlap("fix bug!", "fix bug") == 1.0
        assert content_overlap("fix, bug", "fix bug") == 1.0

    def test_filler_words_filtered(self):
        """Test that filler words are filtered out."""
        # "the" and "a" are filler words, so only "fix" and "bug" remain
        assert content_overlap("fix the bug", "fix a bug") == 1.0

    def test_short_words_filtered(self):
        """Test that words with length <= 2 are filtered out."""
        # "it" and "is" are length 2, filtered out
        assert content_overlap("it is broken", "broken") == 1.0

    def test_one_filler_only_one_content(self):
        """Test one string with filler words only and one with content returns 0.0."""
        # Filler words only vs content
        assert content_overlap("a an the", "hello world") == 0.0
        assert content_overlap("hello world", "a an the") == 0.0
        # Short words only vs content
        assert content_overlap("it is", "hello world") == 0.0
        assert content_overlap("hello world", "it is") == 0.0
        # Mixed filler and short words vs content
        assert content_overlap("a an the it is", "hello world") == 0.0
        assert content_overlap("hello world", "a an the it is") == 0.0

    def test_none_input(self):
        """Test that None input is handled gracefully."""
        assert content_overlap(None, "hello") == 0.0
        assert content_overlap("hello", None) == 0.0
        assert content_overlap(None, None) == 0.0

class TestNormalizeContentWords:
    """Direct unit tests for _normalize_content_words."""

    def test_normalize_empty_string(self):
        """Empty string should produce an empty set."""
        assert _normalize_content_words("") == set()

    def test_normalize_whitespace_only(self):
        """Whitespace-only input should produce an empty set."""
        assert _normalize_content_words("   ") == set()
        assert _normalize_content_words("\t\n  ") == set()

    def test_normalize_filler_words_filtered(self):
        """Common filler words (a, an, the, it, is, etc.) should be removed."""
        assert _normalize_content_words("a an the") == set()
        assert _normalize_content_words("it is") == set()
        assert _normalize_content_words("fix the bug") == {"fix", "bug"}

    def test_normalize_short_words_filtered(self):
        """Words with length <= 2 should be removed."""
        assert _normalize_content_words("it is at in on") == set()
        assert _normalize_content_words("hello it world") == {"hello", "world"}

    def test_normalize_case_insensitive(self):
        """Normalization should be case insensitive."""
        assert _normalize_content_words("Fix BUG fix") == {"fix", "bug"}

    def test_normalize_punctuation_stripped(self):
        """Punctuation should be stripped from words."""
        assert _normalize_content_words("fix, bug! hello?") == {"fix", "bug", "hello"}
        assert _normalize_content_words("...word...") == {"word"}
