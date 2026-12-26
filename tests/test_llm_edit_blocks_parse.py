"""Deterministic unit tests for the pure edit-block helpers in ``src/ouroboros/llm.py``.

These tests exercise the parsing logic at the heart of the edit-mismatch
failure mode.  They are pure logic tests: no source change is required,
every test below should pass against the current implementation.
"""

from __future__ import annotations

from ouroboros.llm import _count_overlapping, parse_edit_blocks

class TestParseEditBlocks:
    """Tests for :func:`ouroboros.llm.parse_edit_blocks`."""

    def test_single_block_yields_path_search_replace(self) -> None:
        reply = (
            "Here is the edit you asked for.\n\n"
            "### src/foo.py\n"
            "<<<<<<< SEARCH\n"
            "def old_function():\n"
            "    return 1\n"
            "=======\n"
            "def new_function():\n"
            "    return 2\n"
            ">>>>>>> REPLACE\n"
        )
        assert parse_edit_blocks(reply) == [
            (
                "src/foo.py",
                "def old_function():\n    return 1\n",
                "def new_function():\n    return 2\n",
            )
        ]

    def test_path_heading_decorated_with_backticks_is_stripped(self) -> None:
        reply = (
            "### `src/bar.py`\n"
            "<<<<<<< SEARCH\n"
            "old\n"
            "=======\n"
            "new\n"
            ">>>>>>> REPLACE\n"
        )
        assert parse_edit_blocks(reply) == [("src/bar.py", "old\n", "new\n")]

    def test_path_heading_with_file_prefix_is_stripped(self) -> None:
        reply = (
            "### File: src/baz.py\n"
            "<<<<<<< SEARCH\n"
            "old\n"
            "=======\n"
            "new\n"
            ">>>>>>> REPLACE\n"
        )
        assert parse_edit_blocks(reply) == [("src/baz.py", "old\n", "new\n")]

    def test_multiple_blocks_in_one_reply_are_all_parsed(self) -> None:
        reply = (
            "### src/a.py\n"
            "<<<<<<< SEARCH\n"
            "aaa\n"
            "=======\n"
            "bbb\n"
            ">>>>>>> REPLACE\n"
            "\n"
            "### src/b.py\n"
            "<<<<<<< SEARCH\n"
            "ccc\n"
            "=======\n"
            "ddd\n"
            ">>>>>>> REPLACE\n"
        )
        assert parse_edit_blocks(reply) == [
            ("src/a.py", "aaa\n", "bbb\n"),
            ("src/b.py", "ccc\n", "ddd\n"),
        ]

    def test_prose_around_blocks_is_tolerated(self) -> None:
        reply = (
            "Some introductory prose.\n\n"
            "### src/qux.py\n"
            "<<<<<<< SEARCH\n"
            "keep\n"
            "=======\n"
            "change\n"
            ">>>>>>> REPLACE\n"
            "\n\nSome trailing prose.\n"
        )
        assert parse_edit_blocks(reply) == [("src/qux.py", "keep\n", "change\n")]

    def test_reply_with_no_blocks_returns_empty_list(self) -> None:
        assert parse_edit_blocks("No edit blocks here at all.") == []
        assert parse_edit_blocks("") == []

    def test_unterminated_search_block_returns_nothing(self) -> None:
        reply = (
            "### src/broken.py\n"
            "<<<<<<< SEARCH\n"
            "this block never ends\n"
        )
        assert parse_edit_blocks(reply) == []

    def test_unterminated_search_block_after_valid_block_does_not_crash(self) -> None:
        reply = (
            "### src/good.py\n"
            "<<<<<<< SEARCH\n"
            "good\n"
            "=======\n"
            "better\n"
            ">>>>>>> REPLACE\n"
            "\n"
            "### src/broken.py\n"
            "<<<<<<< SEARCH\n"
            "never ends\n"
        )
        assert parse_edit_blocks(reply) == [("src/good.py", "good\n", "better\n")]

class TestCountOverlapping:
    """Tests for :func:`ouroboros.llm._count_overlapping`."""

    def test_counts_overlapping_occurrences(self) -> None:
        assert _count_overlapping("aaa", "aa") == 2

    def test_counts_three_overlapping_occurrences(self) -> None:
        assert _count_overlapping("aaaa", "aa") == 3

    def test_counts_non_overlapping_occurrences(self) -> None:
        assert _count_overlapping("ababab", "ab") == 3

    def test_pattern_longer_than_text_returns_zero(self) -> None:
        assert _count_overlapping("ab", "abc") == 0

    def test_empty_text_returns_zero(self) -> None:
        assert _count_overlapping("", "a") == 0

    def test_substring_not_found_returns_zero(self) -> None:
        assert _count_overlapping("hello world", "xyz") == 0

    def test_single_character_pattern(self) -> None:
        assert _count_overlapping("banana", "a") == 3

    def test_pattern_equals_text(self) -> None:
        assert _count_overlapping("abc", "abc") == 1

    def test_is_case_sensitive(self) -> None:
        assert _count_overlapping("AAA", "aa") == 0
