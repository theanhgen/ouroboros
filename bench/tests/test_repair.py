"""The model-free repairer, on made-up bugs in a throwaway package."""

import ast
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repair  # noqa: E402


def _tree(tmp_path, source, tests, extra=""):
    root = tmp_path / "tree"
    (root / "src" / "toy").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "toy" / "__init__.py").write_text("")
    (root / "src" / "toy" / "core.py").write_text(textwrap.dedent(source))
    (root / "tests" / "test_core.py").write_text(textwrap.dedent(tests))
    if extra:
        (root / "tests" / "test_other.py").write_text(textwrap.dedent(extra))
    return root


BUGS = {
    "comparison": (
        "def clip(text, limit):\n    if len(text) < limit:\n        return text\n    return text[:limit - 1] + '~'\n",
        "from toy.core import clip\n\ndef test_fits():\n    assert clip('abc', 3) == 'abc'\n\n"
        "def test_long():\n    assert clip('abcd', 3) == 'ab~'\n",
    ),
    "guard": (
        "def names(rows):\n    out = []\n    for row in rows:\n        out.append(row['name'].strip())\n    return out\n",
        "from toy.core import names\n\ndef test_junk_row():\n    assert names([None, {'name': ' a '}]) == ['a']\n\n"
        "def test_plain():\n    assert names([{'name': 'b'}]) == ['b']\n",
    ),
    "exception": (
        "import json\n\ndef load(text):\n    try:\n        return json.loads(text)\n    except KeyError:\n        return None\n",
        "from toy.core import load\n\ndef test_bad():\n    assert load('{') is None\n\n"
        "def test_good():\n    assert load('1') == 1\n",
    ),
    "module_constant": (
        "LIMIT = 9\n\ndef over(n):\n    return n > LIMIT\n",
        "from toy.core import over\n\ndef test_ten_is_fine():\n    assert not over(10)\n\n"
        "def test_eleven():\n    assert over(11)\n",
    ),
}


@pytest.mark.parametrize("name", sorted(BUGS))
def test_repairs_a_single_edit_bug(tmp_path, name):
    source, tests = BUGS[name]
    root = _tree(tmp_path, source, tests)
    report = repair.repair(root, budget=60, lanes=1)
    assert report.status == "repaired", report
    outcomes = repair.run_tests(root)
    assert outcomes and set(outcomes.values()) == {"passed"}


def test_an_edit_that_breaks_another_test_is_refused(tmp_path):
    # The only edits that satisfy the failing test break the other file's.
    root = _tree(
        tmp_path,
        "def flag():\n    return False\n",
        "from toy.core import flag\n\ndef test_on():\n    assert flag() is True\n",
        extra="from toy.core import flag\n\ndef test_off():\n    assert flag() is False\n",
    )
    before = (root / "src" / "toy" / "core.py").read_text()
    report = repair.repair(root, budget=30, lanes=1)
    assert report.status == "passed_but_broke_others"
    assert report.patches == []
    assert (root / "src" / "toy" / "core.py").read_text() == before


def test_forbidden_files_are_left_alone(tmp_path):
    source, tests = BUGS["comparison"]
    root = _tree(tmp_path, source, tests)
    report = repair.repair(root, budget=30, lanes=1, forbidden=["core.py"])
    assert report.status == "no_editable_line_runs"


def test_a_missing_name_is_not_searched_for(tmp_path):
    root = _tree(tmp_path, "x = 1\n", "from toy.core import nope\n\ndef test_it():\n    nope()\n")
    report = repair.repair(root, budget=30, lanes=1)
    assert report.status == "test_file_does_not_import"
    assert report.tried == 0


def test_every_op_has_a_prior_and_is_generated():
    source = textwrap.dedent('''
        import json
        LIMIT = 3

        def helper(a, b=1, *, strict=False):
            return a

        def other(a, b):
            """Docstring: never edited."""
            total = 0
            for item in a:
                if item.kind == "x" and not b:
                    total = total + helper(item, b, strict=True)
                if item.size < LIMIT:
                    helper(item)
                names = ["p", "q"]
                try:
                    json.loads(item.text[1:])
                except ValueError:
                    continue
            flag = True
            missing = None
            return total
    ''')
    mutator = repair.Mutator(source, repair.Evidence(constants=["z", 7]))
    edits = list(mutator.edits(set(range(1, source.count("\n") + 1))))
    assert {e.op for e in edits} == set(repair.PRIORS)
    raw = source.encode()
    doc = raw.index(b'"""Docstring')
    assert not any(e.start <= doc < e.end and e.op == "change_string" for e in edits)
    parsed = 0
    for edit in edits:
        try:
            ast.parse(edit.apply(raw))
            parsed += 1
        except SyntaxError:
            pass
    assert parsed > 0.95 * len(edits)


def test_offsets_survive_non_ascii_text():
    source = 'def f(n):\n    return "é…", n < 3\n'
    edits = repair.Mutator(source).edits({2})
    swapped = [e.apply(source.encode()).decode() for e in edits if e.op == "change_operator"]
    assert 'def f(n):\n    return "é…", n <= 3\n' in swapped
