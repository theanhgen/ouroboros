import pytest
from ouroboros.llm import apply_edit_blocks

def test_overlapping_edits_rejected():
    files = {"test.py": "line 1\nline 2\nline 3\nline 4"}
    blocks = [
        ("test.py", "line 1\nline 2", "line 1\nline 1.5\nline 2"),
        ("test.py", "line 2\nline 3", "line 2\nline 2.5\nline 3"),
    ]
    
    new_files, errors = apply_edit_blocks(files, blocks)
    
    # Assert that errors are returned and no files were updated
    assert errors, "Expected errors due to overlapping blocks"
    assert any("overlap" in e.lower() for e in errors)
    assert not new_files
