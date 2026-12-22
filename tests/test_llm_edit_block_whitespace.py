"""Regression tests for edit blocks whose SEARCH text has whitespace drift."""

from ouroboros.llm import apply_edit_blocks

def test_search_more_indented_than_file_is_applied():
    """SEARCH block indented relative to the file must still match and apply."""
    files = {"src/example.py": "def foo():\n    pass\n"}
    blocks = [
        (
            "src/example.py",
            "    def foo():\n        pass\n",
            "    def bar():\n        pass\n",
        )
    ]
    new_contents, errors = apply_edit_blocks(files, blocks)
    assert not errors, errors
    assert new_contents["src/example.py"] == "def bar():\n    pass\n"

def test_search_less_indented_than_file_is_applied():
    """SEARCH block dedented relative to the file must still match and apply."""
    files = {"src/example.py": "    def foo():\n        pass\n"}
    blocks = [
        (
            "src/example.py",
            "def foo():\n    pass\n",
            "def bar():\n    pass\n",
        )
    ]
    new_contents, errors = apply_edit_blocks(files, blocks)
    assert not errors, errors
    assert new_contents["src/example.py"] == "    def bar():\n        pass\n"

def test_trailing_whitespace_in_search_is_ignored():
    """Trailing whitespace on SEARCH lines must not prevent a match."""
    files = {"src/example.py": "def foo():\n    pass\n"}
    blocks = [
        (
            "src/example.py",
            "def foo():\n    pass   \n",
            "def bar():\n    pass\n",
        )
    ]
    new_contents, errors = apply_edit_blocks(files, blocks)
    assert not errors, errors
    assert new_contents["src/example.py"] == "def bar():\n    pass\n"
