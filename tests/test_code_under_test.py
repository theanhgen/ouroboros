"""Planning and generation see the source a test is about, not only the test file.

Only target_files used to be loaded. For "add tests for X in a new file" that is
one empty file, so tests were written against guessed code: 74 of the 84
regressions of 2026-12-21..24 were add_test or fix_test.
"""

from types import SimpleNamespace

import pytest

from ouroboros import codebase, improvement, llm
from ouroboros.config import SafetyConfig
from ouroboros.improvement import CodeChange, ImprovementTask
from ouroboros.test_runner import FailureDetail, RunnerOutcome

CALC = "LIMIT = 100\n\n\ndef _clip(v):\n    \"\"\"Clip v.\"\"\"\n    return min(v, LIMIT)\n"
BIG = ("import os\n\nSEP = '|'\n\n\n"
       + "".join(f"def filler_{i}(a, b=None):\n    x = {i}\n" + "    x += 1\n" * 40 + "    return x\n\n\n" for i in range(60))
       + "class Store:\n    def put(self, key, value):\n        return SEP.join([key, value])\n\n"
         "    def drop(self, key):\n        return os.path.basename(key)\n")


@pytest.fixture
def repo(tmp_path):
    src = tmp_path / "src" / "ouroboros"
    src.mkdir(parents=True)
    (src / "calc.py").write_text(CALC, encoding="utf-8")
    (src / "calc_store.py").write_text(BIG, encoding="utf-8")
    (src / "other.py").write_text("def unrelated():\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_misc.py").write_text(
        "from ouroboros.calc import _clip\nfrom ouroboros import other\n\ndef test_a():\n    assert _clip(1) == 1\n",
        encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("text,files,expected", [
    ("Add unit tests for src/ouroboros/calc.py::_clip", ["tests/test_x_new.py"], ["src/ouroboros/calc.py"]),
    ("Add unit tests for `calc.py::_clip`", ["tests/test_x_new.py"], ["src/ouroboros/calc.py"]),
    ("Cover ouroboros.calc._clip", ["tests/test_x_new.py"], ["src/ouroboros/calc.py"]),
    # The longest module name wins: test_calc_store_edges.py is not about calc.py.
    ("Add edge-case tests", ["tests/test_calc_store_edges.py"], ["src/ouroboros/calc_store.py"]),
    ("Add edge-case tests", ["tests/test_misc.py"], ["src/ouroboros/calc.py", "src/ouroboros/other.py"]),
    ("Cover the `filler_3` helper", ["tests/test_x_new.py"], ["src/ouroboros/calc_store.py"]),
    ("Improve the README", ["README.md"], []),
])
def test_modules_are_found_from_paths_names_and_imports(repo, text, files, expected):
    assert codebase.modules_under_test(text, files, repo) == expected


def test_a_small_module_is_shown_whole():
    assert codebase.excerpt_module(CALC, "Cover _clip", 5000) == CALC


def test_a_big_module_is_shown_as_the_named_code_and_an_outline():
    text = codebase.excerpt_module(BIG, "Cover Store.put with a missing key", 6000)
    assert "return SEP.join([key, value])" in text
    assert "SEP = '|'" in text, "the constant the shown code uses"
    assert "def filler_7(a, b=None):" in text and "x = 7" not in text
    assert len(text) <= 6000


def _capture(monkeypatch):
    prompts = []

    def create(_client, **kw):
        prompts.append(kw["messages"][-1]["content"])
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(
            tool_calls=None, content="tests/test_x_new.py\n<<<<<<< SEARCH\n=======\ndef test_a():\n    pass\n>>>>>>> REPLACE\n"))])

    monkeypatch.setattr(llm, "create_completion", create)
    return prompts


def test_plan_generate_revision_and_retry_all_see_the_source(repo, monkeypatch):
    from unittest.mock import MagicMock
    prompts = _capture(monkeypatch)
    failing = RunnerOutcome(passed=1, failed=1, returncode=1, failure_details=[
        FailureDetail("test_a", "tests/test_x_new.py", 1, "assert 1 == 2", "E   assert 1 == 2")])
    runs = iter([RunnerOutcome(passed=1), failing, failing])
    git = MagicMock()
    git.has_open_improvement_prs.return_value = False
    verdicts = iter([(False, "wrong", None), (True, "ok", None)])
    for name, value in {
        "get_repo_root": lambda: repo, "improvements_today": lambda _r: 0, "git_ops": git,
        "load_history": lambda _r: [], "get_codebase_summary": lambda _r: "summary",
        "run_tests": lambda _r: next(runs), "record_improvement": lambda *a, **k: None,
    }.items():
        monkeypatch.setattr(improvement, name, value)
    monkeypatch.setattr(improvement.backends, "make_backend_client", lambda *a, **k: MagicMock())
    monkeypatch.setattr(llm, "review_code_changes", lambda *a, **k: next(verdicts))
    monkeypatch.setattr(llm, "identify_improvements", lambda *a, **k: ({
        "task_type": "add_test", "description": "Add unit tests for src/ouroboros/calc.py::_clip in a new file",
        "target_files": ["tests/test_x_new.py"], "evidence": "e"}, None))
    monkeypatch.setenv("HOME", str(repo))
    result = improvement._run_improvement_cycle({}, MagicMock(), {}, config=SafetyConfig(reviewer_model="r"))
    assert result.status == "reverted"
    assert len(prompts) == 4, "plan, generate, revision, retry"
    for step, prompt in zip(("plan", "generate", "revision", "retry"), prompts):
        assert "return min(v, LIMIT)" in prompt, step
    current = prompts[1].split("## Current Code")[1]
    assert "def _clip" not in current, "read-only code is not offered as an editable file"


def test_a_shown_file_is_not_repeated_and_the_total_is_bounded(repo):
    task = ImprovementTask("t", "fix_bug", "Fix src/ouroboros/calc.py::_clip like src/ouroboros/calc_store.py", [], "e")
    reference = improvement._reference_code(task, ["src/ouroboros/calc.py"], repo)
    assert list(reference) == ["src/ouroboros/calc_store.py"]
    assert sum(map(len, reference.values())) <= improvement._MAX_REFERENCE_CHARS
