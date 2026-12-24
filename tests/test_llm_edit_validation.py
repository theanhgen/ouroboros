import pytest
from src.ouroboros.llm import apply_edit_blocks

def test_apply_edit_blocks_overlapping_search():
    """Verify that multiple occurrences (even overlapping) cause an error."""
    files = {"test.py": "aaa"}
    # "aa" appears twice in "aaa" (index 0 and index 1)
    blocks = [("test.py", "aa", "bb")]
    
    new_contents, errors = apply_edit_blocks(files, blocks)
    
    assert new_contents == {}
    assert len(errors) == 1
    assert "matches 2 times" in errors[0]

def test_apply_edit_blocks_missing_search():
    """Verify that a missing SEARCH block causes an error."""
    files = {"test.py": "def foo():\n    pass\n"}
    blocks = [("test.py", "def bar():\n    pass\n", "def baz():\n    pass\n")]
    
    new_contents, errors = apply_edit_blocks(files, blocks)
    
    assert new_contents == {}
    assert len(errors) == 1
    assert "not found" in errors[0]

def test_apply_edit_blocks_unique_search():
    """Verify that a unique SEARCH block is applied correctly."""
    files = {"test.py": "def foo():\n    pass\ndef bar():\n    pass\n"}
    blocks = [("test.py", "def foo():\n    pass\n", "def foo():\n    return\n")]
    
    new_contents, errors = apply_edit_blocks(files, blocks)
    
    assert errors == []
    assert new_contents["test.py"] == "def foo():\n    return\ndef bar():\n    pass\n"
