import pytest

from ouroboros.llm import _cut_at_line_start, _cut_to_line_start

def test_cut_at_line_start_empty():
    assert _cut_at_line_start("") == ""

def test_cut_to_line_start_empty():
    assert _cut_to_line_start("") == ""

def test_cut_at_line_start_single_line_no_newline():
    assert _cut_at_line_start("hello world") == "hello world"

def test_cut_to_line_start_single_line_no_newline():
    assert _cut_to_line_start("hello world") == "hello world"

def test_cut_at_line_start_trailing_partial():
    assert _cut_at_line_start("a\nb\nc") == "a\nb\n"

def test_cut_at_line_start_already_at_line_start():
    assert _cut_at_line_start("a\nb\n") == "a\nb\n"

def test_cut_to_line_start_leading_partial():
    assert _cut_to_line_start("a\nb\nc") == "b\nc"

def test_cut_to_line_start_already_at_line_start():
    assert _cut_to_line_start("\nb\nc") == "b\nc"

def test_cut_at_line_start_multi_newline():
    assert _cut_at_line_start("one\ntwo\nthree\nfour") == "one\ntwo\nthree\n"

def test_cut_to_line_start_multi_newline():
    assert _cut_to_line_start("one\ntwo\nthree\nfour") == "two\nthree\nfour"
