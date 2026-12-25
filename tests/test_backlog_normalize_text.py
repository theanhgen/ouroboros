"""Tests for _normalize_text_for_comparison.

These tests cover previously untested pure logic and require no source changes.
"""

import pytest

from src.ouroboros.backlog import _normalize_text_for_comparison

@pytest.mark.parametrize(
    "input_text,expected",
    [
        ("Hello, World!", "hello world"),
        ("foo.bar/baz", "foo bar baz"),
        ("Python", "python"),
        ("UPPER CASE", "upper case"),
        ("Mixed CASE Input", "mixed case input"),
        ("a   b", "a b"),
        ("  leading and trailing  ", "leading and trailing"),
        ("tab\t\tand\nnewline", "tab and newline"),
        ("C++", "c++"),
        ("C#", "c#"),
        (".NET", "net"),
        ("node.js", "node js"),
    ],
)
def test_normalize_text_common_cases(input_text, expected):
    assert _normalize_text_for_comparison(input_text) == expected

def test_normalize_text_none():
    assert _normalize_text_for_comparison(None) == ""

def test_normalize_text_empty_string():
    assert _normalize_text_for_comparison("") == ""

def test_normalize_text_whitespace_only():
    assert _normalize_text_for_comparison("   ") == ""
