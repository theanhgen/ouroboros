from ouroboros.llm import apply_edit_blocks

def test_apply_edit_blocks_discards_partial_changes_on_error():
    files = {"a.py": "line 1\n", "b.py": "line 1\n"}
    blocks = [
        ("a.py", "line 1\n", "new a\n"),
        ("b.py", "nonexistent search block", "new b\n"),
    ]
    new_contents, errors = apply_edit_blocks(files, blocks)

    # Should return {} because there was an error.
    assert new_contents == {}
    assert len(errors) == 1
    assert "not found" in errors[0]
