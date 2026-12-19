import logging

import pytest

from src.ouroboros.llm import truncate_to_tokens

def test_truncate_to_tokens_empty_string_returns_empty():
    assert truncate_to_tokens('', 10) == ''

def test_truncate_to_tokens_under_budget_returns_unchanged():
    text = 'short text'
    assert truncate_to_tokens(text, 100) == text

def test_truncate_to_tokens_over_budget_cuts_at_line_start_no_mid_word_split():
    text = 'first line\nsecond line\nthird line\n'
    result = truncate_to_tokens(text, 20)
    assert text.startswith(result)
    if result:
        assert result.endswith('\n')

def test_truncate_to_tokens_warning_includes_label(caplog):
    text = 'a very long string that will definitely exceed the token budget'
    with caplog.at_level(logging.WARNING):
        truncate_to_tokens(text, 3, label='my-label')
    for record in caplog.records:
        assert 'my-label' in record.getMessage()
