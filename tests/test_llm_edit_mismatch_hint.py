"""A SEARCH block that drifts from the file says where (2026-12-21).

34 cycles from 2026-12-14 to 2026-12-21 failed on EditMismatch. In the ones
read, the SEARCH block's first line was real and a later line was miscopied,
and the corrective round told the model only "not found" plus that first
line, which it had right. It now also gets the file's real line where its
copy went wrong.
"""

from ouroboros.llm import apply_edit_blocks

FILE = (
    "import os\n"
    "\n"
    "def f(x):\n"
    "    y = x + 1\n"
    "    return y * 2\n"
)


def test_a_block_that_drifts_names_the_real_line():
    search = "def f(x):\n    y = x + 1\n    return y * 3\n"
    _, errors = apply_edit_blocks({"src/a.py": FILE}, [("src/a.py", search, "pass\n")])
    assert len(errors) == 1
    assert errors[0].startswith("src/a.py: SEARCH block not found")
    assert "'return y * 3'" in errors[0]
    assert "'return y * 2'" in errors[0]
    assert "line 5" in errors[0]


def test_a_block_that_runs_past_the_end_says_so():
    search = "    y = x + 1\n    return y * 2\n    print(y)\n"
    _, errors = apply_edit_blocks({"src/a.py": FILE}, [("src/a.py", search, "pass\n")])
    assert "end of the file" in errors[0]


def test_a_block_with_no_real_first_line_gets_no_hint():
    search = "def g():\n    return 0\n"
    _, errors = apply_edit_blocks({"src/a.py": FILE}, [("src/a.py", search, "pass\n")])
    assert errors == ["src/a.py: SEARCH block not found: 'def g():'"]


def test_a_matching_block_still_applies():
    search = "    return y * 2\n"
    new, errors = apply_edit_blocks({"src/a.py": FILE}, [("src/a.py", search, "    return y * 4\n")])
    assert errors == []
    assert "return y * 4" in new["src/a.py"]
