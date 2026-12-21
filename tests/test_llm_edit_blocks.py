"""Deterministic unit tests for parse_edit_blocks and apply_edit_blocks."""

import pytest

from src.ouroboros.llm import apply_edit_blocks, parse_edit_blocks

def test_parse_edit_blocks_single_block():
    text = (
        "### src/foo.py\n"
        "<<<<<<< SEARCH\n"
        "def old():\n"
        "    pass\n"
        "=======\n"
        "def new():\n"
        "    pass\n"
        ">>>>>>> REPLACE\n"
    )
    blocks = parse_edit_blocks(text)
    assert len(blocks) == 1
    path, search, replace = blocks[0]
    assert path == "src/foo.py"
    assert search == "def old():\n    pass\n"
    assert replace == "def new():\n    pass\n"

def test_parse_edit_blocks_multiple_blocks():
    text = (
        "### src/a.py\n"
        "<<<<<<< SEARCH\n"
        "old a\n"
        "=======\n"
        "new a\n"
        ">>>>>>> REPLACE\n"
        "### src/b.py\n"
        "<<<<<<< SEARCH\n"
        "old b\n"
        "=======\n"
        "new b\n"
        ">>>>>>> REPLACE\n"
    )
    blocks = parse_edit_blocks(text)
    assert len(blocks) == 2
    assert blocks[0] == ("src/a.py", "old a\n", "new a\n")
    assert blocks[1] == ("src/b.py", "old b\n", "new b\n")

def test_parse_edit_blocks_no_blocks():
    text = "Just some prose with no edit markers.\n```python\nprint('hi')\n```\n"
    assert parse_edit_blocks(text) == []

def test_apply_edit_blocks_single_replace():
    files = {"src/foo.py": "def old():\n    pass\n"}
    blocks = [
        ("src/foo.py", "def old():\n    pass\n", "def new():\n    pass\n"),
    ]
    new_contents, errors = apply_edit_blocks(files, blocks)
    assert errors == []
    assert new_contents == {"src/foo.py": "def new():\n    pass\n"}

def test_apply_edit_blocks_multiple_files():
    files = {"src/a.py": "old a\n", "src/b.py": "old b\n"}
    blocks = [
        ("src/a.py", "old a\n", "new a\n"),
        ("src/b.py", "old b\n", "new b\n"),
    ]
    new_contents, errors = apply_edit_blocks(files, blocks)
    assert errors == []
    assert new_contents == {
        "src/a.py": "new a\n",
        "src/b.py": "new b\n",
    }

def test_apply_edit_blocks_empty_blocks():
    files = {"src/foo.py": "content\n"}
    blocks = []
    new_contents, errors = apply_edit_blocks(files, blocks)
    assert errors == []
    assert new_contents == {}
    assert files == {"src/foo.py": "content\n"}
