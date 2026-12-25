"""Tests for pure helpers in src/ouroboros/memory.py."""

from ouroboros.memory import (
    _clamp_trust,
    _informative,
    _normalize_code_path,
    _fts5_match_query,
)

class TestClampTrust:
    def test_below_zero_clamps_to_zero(self):
        assert _clamp_trust(-0.5) == 0.0
        assert _clamp_trust(-1.0) == 0.0

    def test_above_one_clamps_to_one(self):
        assert _clamp_trust(1.5) == 1.0
        assert _clamp_trust(2.0) == 1.0

    def test_boundaries_pass_through(self):
        assert _clamp_trust(0.0) == 0.0
        assert _clamp_trust(1.0) == 1.0

    def test_mid_range_passes_through(self):
        assert _clamp_trust(0.5) == 0.5
        assert _clamp_trust(0.123) == 0.123

class TestInformative:
    def test_ordinary_word_is_informative(self):
        assert _informative("python") is True
        assert _informative("memory") is True

    def test_stopwords_are_not_informative(self):
        assert _informative("the") is False
        assert _informative("and") is False
        assert _informative("is") is False

    def test_punctuation_only_tokens_are_not_informative(self):
        assert _informative("-----") is False
        assert _informative("=====") is False

    def test_empty_string_is_not_informative(self):
        assert _informative("") is False

    def test_token_with_surrounding_punctuation_is_informative(self):
        assert _informative("hello!") is True
        assert _informative("(python)") is True

class TestNormalizeCodePath:
    def test_backslashes_converted_to_forward_slashes(self):
        assert _normalize_code_path("src\\ouroboros\\memory.py") == "src/ouroboros/memory.py"

    def test_leading_dot_slash_removed(self):
        assert _normalize_code_path("./src/ouroboros/memory.py") == "src/ouroboros/memory.py"

    def test_trailing_slash_removed(self):
        assert _normalize_code_path("src/ouroboros/") == "src/ouroboros"
        assert _normalize_code_path("src//ouroboros") == "src/ouroboros"

    def test_absolute_paths_keep_leading_slash(self):
        assert _normalize_code_path("/src/ouroboros/memory.py") == "/src/ouroboros/memory.py"

    def test_double_dot_resolves_relative(self):
        assert _normalize_code_path("src/ouroboros/../memory.py") == "src/memory.py"
        assert _normalize_code_path("a/b/../../c") == "c"

    def test_double_dot_at_root_preserved_absolute(self):
        assert _normalize_code_path("/../src") == "/src"
        assert _normalize_code_path("/..") == "/"

    def test_standalone_dot_normalizes_to_dot(self):
        assert _normalize_code_path(".") == "."
        assert _normalize_code_path("./") == "."

class TestFTS5MatchQuery:
    def test_plain_text_quoted_tokens_joined_by_space(self):
        assert _fts5_match_query("hello world") == '"hello" "world"'

    def test_special_characters_are_quoted(self):
        assert _fts5_match_query("issue:123") == '"issue:123"'

    def test_embedded_double_quotes_are_escaped_by_doubling(self):
        assert _fts5_match_query('say "hello"') == '"say" """hello"""'

    def test_match_all_false_joins_with_or(self):
        assert _fts5_match_query("hello world", match_all=False) == '"hello" OR "world"'

    def test_max_tokens_keeps_longest_preserving_order(self):
        assert _fts5_match_query("a bb ccc dd eee", max_tokens=3) == '"bb" "ccc" "eee"'

    def test_empty_input_returns_empty_string(self):
        assert _fts5_match_query("") == ""
        assert _fts5_match_query("   ") == ""

    def test_null_characters_replaced_with_spaces(self):
        assert _fts5_match_query("foo\x00bar") == '"foo" "bar"'
        assert "\x00" not in _fts5_match_query("foo\x00bar")

    def test_stopwords_filtered_when_match_all_false(self):
        assert _fts5_match_query("the hello", match_all=False) == '"hello"'
