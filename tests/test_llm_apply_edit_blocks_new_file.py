"""apply_edit_blocks must apply blocks that create brand-new files.

When asked for a new file, models often emit a SEARCH block quoting content
they imagined (a docstring, an import). That SEARCH text can match nothing,
and apply_edit_blocks used to report a mismatch and discard the whole
REPLACE block -- killing the run on a perfectly recoverable edit. A block
whose target is absent from ``files`` (or present but empty/whitespace) must
instead take its REPLACE text as the file's full content. The mismatch
failure for files that exist with real content is unchanged.
"""

from ouroboros.llm import apply_edit_blocks

def test_block_for_path_missing_from_files_creates_it():
    files = {"src/existing.py": "x = 1\n"}
    search = '"""Imagined module docstring."""\n'
    replace = '"""Tests for the codebase."""\n\n\ndef test_smoke():\n    assert True\n'
    blocks = [("tests/test_codebase.py", search, replace)]

    result, errors = apply_edit_blocks(files, blocks)

    assert errors == []
    assert result == {"tests/test_codebase.py": replace}
    # Contract: the input mapping is never mutated; the returned dict holds
    # only the paths blocks changed.
    assert files == {"src/existing.py": "x = 1\n"}

def test_block_for_path_present_but_empty_creates_it():
    search = '"""Imagined module docstring."""\n'
    replace = "def test_one():\n    assert True\n"

    files = {"tests/test_codebase.py": ""}
    result, errors = apply_edit_blocks(files, [("tests/test_codebase.py", search, replace)])
    assert errors == []
    assert result == {"tests/test_codebase.py": replace}
    assert files == {"tests/test_codebase.py": ""}

    # Whitespace-only content counts as empty for this purpose too.
    files = {"tests/test_codebase.py": "   \n\n"}
    result, errors = apply_edit_blocks(files, [("tests/test_codebase.py", search, replace)])
    assert errors == []
    assert result == {"tests/test_codebase.py": replace}

def test_nonmatching_search_on_existing_nonempty_file_still_fails():
    files = {"src/real.py": "value = 1\n"}
    blocks = [("src/real.py", "value = 999\n", "value = 2\n")]

    result, errors = apply_edit_blocks(files, blocks)

    assert result == {}
    # Exact current message; generate_code prefixes this with "EditMismatch: ".
    assert errors == ["src/real.py: SEARCH block not found: 'value = 999'"]
    assert files == {"src/real.py": "value = 1\n"}
