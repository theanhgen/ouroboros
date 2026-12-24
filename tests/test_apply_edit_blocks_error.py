"""Regression tests for apply_edit_blocks error handling."""

import pytest

from ouroboros.llm import apply_edit_blocks

def test_missing_search_block_raises_value_error():
    files = {"src/foo.py": "def bar():\n    pass\n"}
    blocks = [
        ("src/foo.py", "def missing():\n    return 1\n", "def missing():\n    return 2\n"),
    ]
    with pytest.raises(ValueError, match="src/foo.py"):
        apply_edit_blocks(files, blocks, raise_on_error=True)

def test_valid_edit_returns_new_content_and_empty_errors():
    files = {"src/foo.py": "def bar():\n    pass\n"}
    blocks = [
        ("src/foo.py", "def bar():\n    pass\n", "def bar():\n    return 42\n"),
    ]
    new_contents, errors = apply_edit_blocks(files, blocks, raise_on_error=True)
    assert errors == []
    assert new_contents == {"src/foo.py": "def bar():\n    return 42\n"}

def test_missing_block_after_prior_valid_edit_raises():
    files = {
        "src/foo.py": "def bar():\n    pass\n\ndef baz():\n    return 1\n"
    }
    blocks = [
        ("src/foo.py", "def bar():\n    pass\n", "def bar():\n    return 42\n"),
        ("src/foo.py", "def missing():\n    return 1\n", "def missing():\n    return 2\n"),
    ]
    with pytest.raises(ValueError, match="src/foo.py"):
        apply_edit_blocks(files, blocks, raise_on_error=True)
