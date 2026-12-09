"""Tests for content_overlap and item_coverage edge cases."""

import pytest
from src.ouroboros.backlog import content_overlap, item_coverage


class TestContentOverlapEdgeCases:
    """Test content_overlap handles empty/whitespace/filler-only strings."""

    def test_empty_string(self):
        """Empty string should return 0.0."""
        assert content_overlap("", "anything") == 0.0
        assert content_overlap("anything", "") == 0.0
        assert content_overlap("", "") == 0.0

    def test_whitespace_only(self):
        """Whitespace-only strings should return 0.0."""
        assert content_overlap("   ", "anything") == 0.0
        assert content_overlap("anything", "   ") == 0.0
        assert content_overlap("   ", "   ") == 0.0
        assert content_overlap("\t\n", "anything") == 0.0

    def test_filler_words_only(self):
        """Strings with only filler words should return 0.0."""
        assert content_overlap("a an the", "anything") == 0.0
        assert content_overlap("anything", "a an the") == 0.0
        assert content_overlap("it is", "anything") == 0.0
        assert content_overlap("anything", "it is") == 0.0
        assert content_overlap("a an the", "it is") == 0.0

    def test_normal_case(self):
        """Normal cases should work as expected."""
        assert content_overlap("add user authentication", "implement user login") > 0.0
        assert content_overlap("fix memory leak", "fix memory leak") == 1.0
        assert content_overlap("add new feature", "completely different") == 0.0


class TestItemCoverageEdgeCases:
    """Test item_coverage handles empty/whitespace/filler-only strings."""

    def test_empty_string(self):
        """Empty string should return 0.0."""
        assert item_coverage("", "anything") == 0.0
        assert item_coverage("anything", "") == 0.0
        assert item_coverage("", "") == 0.0

    def test_whitespace_only(self):
        """Whitespace-only strings should return 0.0."""
        assert item_coverage("   ", "anything") == 0.0
        assert item_coverage("anything", "   ") == 0.0
        assert item_coverage("   ", "   ") == 0.0
        assert item_coverage("\t\n", "anything") == 0.0

    def test_filler_words_only(self):
        """Strings with only filler words should return 0.0."""
        assert item_coverage("a an the", "anything") == 0.0
        assert item_coverage("anything", "a an the") == 0.0
        assert item_coverage("it is", "anything") == 0.0
        assert item_coverage("anything", "it is") == 0.0
        assert item_coverage("a an the", "it is") == 0.0

    def test_normal_case(self):
        """Normal cases should work as expected."""
        # Perfect restatement
        assert item_coverage("add user authentication", "add user authentication") == 1.0
        
        # Partial coverage
        result = item_coverage(
            "implement code-aware indexing in MemoryStore using AST",
            "implement code-aware indexing in MemoryStore"
        )
        assert 0.0 < result < 1.0
        
        # No coverage
        assert item_coverage("refactor authentication logic", "add new admin panel") == 0.0


class TestZeroDivisionProtection:
    """Explicit tests to ensure no ZeroDivisionError occurs."""

    def test_content_overlap_no_zero_division(self):
        """content_overlap should never raise ZeroDivisionError."""
        test_cases = [
            ("", ""),
            ("", "a"),
            ("a", ""),
            ("   ", ""),
            ("a an the", ""),
            ("it is", "a an the"),
        ]
        for a, b in test_cases:
            # Should not raise
            result = content_overlap(a, b)
            assert isinstance(result, float)
            assert 0.0 <= result <= 1.0

    def test_item_coverage_no_zero_division(self):
        """item_coverage should never raise ZeroDivisionError."""
        test_cases = [
            ("", ""),
            ("", "a"),
            ("a", ""),
            ("   ", ""),
            ("a an the", ""),
            ("it is", "a an the"),
        ]
        for source, target in test_cases:
            # Should not raise
            result = item_coverage(source, target)
            assert isinstance(result, float)
            assert 0.0 <= result <= 1.0
