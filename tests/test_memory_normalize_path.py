"""Deterministic unit tests for ouroboros.memory._normalize_code_path."""

from ouroboros.memory import _normalize_code_path

def test_windows_backslashes_converted_to_forward_slashes():
    assert _normalize_code_path('a\\b\\c') == 'a/b/c'

def test_dot_segments_removed():
    assert _normalize_code_path('a/./b/./c') == 'a/b/c'

def test_dotdot_resolution_relative():
    assert _normalize_code_path('a/b/../c') == 'a/c'

def test_dotdot_resolution_absolute():
    assert _normalize_code_path('/a/b/../c') == '/a/c'

def test_absolute_path_preserved():
    assert _normalize_code_path('/a/b/c') == '/a/b/c'

def test_empty_input_returns_dot():
    assert _normalize_code_path('') == '.'

def test_duplicate_slashes_collapsed():
    assert _normalize_code_path('a//b///c') == 'a/b/c'

def test_leading_dotdot_preserved():
    assert _normalize_code_path('../../a/b') == '../../a/b'
