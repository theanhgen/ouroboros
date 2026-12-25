"""A target repository is worked on from outside: its state never enters it."""

import json
import subprocess
from pathlib import Path

import pytest

from ouroboros import backlog, cli, codebase, evaluation, improvement, improvement_runner, metrics, prompts
from ouroboros.nightcrew import target as crew


def git(root, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(root), *args],
        check=True, capture_output=True, text=True).stdout


@pytest.fixture
def other(tmp_path, monkeypatch):
    """An onboarded repository that is not Ouroboros, not yet active."""
    monkeypatch.delenv(crew.TARGET_ENV, raising=False)
    monkeypatch.setenv(crew.STATE_HOME_ENV, str(tmp_path / "state"))
    root = tmp_path / "calc-repo"
    (root / "calc").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "calc" / "__init__.py").write_text("def add(a, b):\n    return a + b\n")
    (root / "tests" / "test_calc.py").write_text(
        "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    git(tmp_path, "init", "-q", "-b", "trunk", str(root))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    target = crew.Target(name=crew.slug(root), root=str(root), state_dir=str(crew.state_dir_for(root)),
                         base_branch="trunk", source_paths=("calc/",), test_paths=("tests/",))
    target.save()
    return target


def test_without_a_target_every_path_is_the_repository_itself(tmp_path, monkeypatch):
    monkeypatch.delenv(crew.TARGET_ENV, raising=False)
    assert crew.current() is None
    assert crew.state_root(tmp_path) == tmp_path
    assert (codebase.get_repo_root() / "src" / "ouroboros").is_dir()
    assert improvement_runner._scheduler_state_path().endswith(".config/moltbook/self_improvement_state.json")
    assert "the Ouroboros codebase" in prompts.load_program_section("identify")


def test_onboarding_a_repository_does_not_redirect_anything_by_itself(other, tmp_path):
    assert crew.state_root(other.root) == Path(other.root)
    assert codebase.get_repo_root() != Path(other.root)


def test_state_goes_outside_the_target_and_its_tree_stays_clean(other):
    crew.activate(other.root)
    root, state = Path(other.root), other.state_path
    assert codebase.get_repo_root() == root

    backlog.add_item(root, "fix_bug", "something", priority=9)
    improvement._append_learning(root, "2026-12-24 | fix_bug | x | failed | y")
    metrics.save_metrics(root, [{"a": 1}])
    task = improvement.ImprovementTask("1", "fix_bug", "a thing", ["calc/__init__.py"], "")
    evaluation.record_improvement(improvement.ImprovementResult(task=task, status="failed"), root)

    assert [r.description for r in evaluation.load_history(root)] == ["a thing"]
    assert improvement._read_recent_learnings(root)
    assert git(root, "status", "--porcelain", "--ignored") == ""
    for name in ("backlog.json", "learnings.md", "metrics.json", "ouroboros.db"):
        assert (state / "config" / name).exists(), name
    assert improvement_runner._scheduler_state_path().startswith(str(state))


def test_the_prompts_describe_the_target(other):
    crew.activate(other.root)
    summary = codebase.get_codebase_summary()
    assert "calc/__init__.py" in summary and "tests/test_calc.py" in summary
    assert "src/ouroboros" not in summary
    assert "the calc-repo codebase" in prompts.load_program_section("identify")
    assert "Ouroboros" not in prompts.load_program_section("identify")


def test_the_grep_tool_searches_the_target(other):
    crew.activate(other.root)
    found = improvement.ToolRunner(Path(other.root)).execute("grep_codebase", {"pattern": "def add"})
    assert "calc/__init__.py" in found


def test_code_that_is_not_python_is_seen_too(other):
    root = Path(other.root)
    (root / "calc" / "page.js").write_text("export const half = (x) => x / 2;\n")
    (root / "tests" / "page.test.js").write_text("import test from 'node:test';\n")
    crew.activate(other.root)
    summary = codebase.get_codebase_summary()
    assert "calc/page.js" in summary and "tests/page.test.js" in summary
    assert codebase.get_function_signatures(root / "calc" / "page.js") == []
    assert "page.js" in improvement.ToolRunner(root).execute("grep_codebase", {"pattern": "const half"})


@pytest.mark.parametrize("ref", ["/nowhere/at/all", "unknown-name"])
def test_a_target_that_cannot_be_read_stops_the_cycle(monkeypatch, tmp_path, ref):
    """Falling back to self here would edit the wrong repository."""
    monkeypatch.setenv(crew.STATE_HOME_ENV, str(tmp_path / "state"))
    monkeypatch.setenv(crew.TARGET_ENV, ref)
    with pytest.raises(crew.TargetError):
        codebase.get_repo_root()


def test_a_damaged_profile_stops_the_cycle(other):
    crew.activate(other.root)
    (other.state_path / crew.PROFILE).write_text("{")
    with pytest.raises(crew.TargetError):
        codebase.get_repo_root()


def test_state_inside_the_target_is_refused(other, monkeypatch):
    monkeypatch.setenv(crew.STATE_HOME_ENV, str(Path(other.root) / "config"))
    with pytest.raises(crew.TargetError):
        crew.state_dir_for(Path(other.root))


def test_only_the_targets_own_paths_may_change(other):
    from dataclasses import replace

    config = replace(improvement.SafetyConfig(), **other.safety_paths())
    assert improvement._is_path_allowed("calc/config.py", config)
    for path in ("setup.py", ".github/workflows/ci.yml", "tests/conftest.py", "../x.py", "pyproject.toml"):
        assert not improvement._is_path_allowed(path, config), path


@pytest.mark.parametrize("argv", [["moltbook", "run"], ["improve", "community"], ["improve", "github"],
                                  ["improve", "scout"], ["backlog", "clean"]])
def test_commands_about_ouroboros_itself_refuse_a_target(other, monkeypatch, capsys, argv):
    monkeypatch.setenv(crew.TARGET_ENV, other.root)
    monkeypatch.setattr("sys.argv", ["ouroboros", *argv])
    assert cli.main() == 2
    assert "only works on Ouroboros itself" in capsys.readouterr().out


def test_the_agent_may_not_edit_any_of_this():
    config = improvement.SafetyConfig()
    for path in Path(crew.__file__).parent.glob("*.py"):
        assert not improvement._is_path_allowed(f"src/ouroboros/nightcrew/{path.name}", config)


def test_a_targets_tests_never_run_outside_the_sandbox(other, monkeypatch):
    from ouroboros import lessons, test_runner
    from ouroboros.nightcrew import sandbox

    crew.activate(other.root)
    monkeypatch.setattr(sandbox, "available", lambda: "no sandbox here")
    monkeypatch.setattr(test_runner, "_run_pytest", lambda *a, **k: pytest.fail("ran unsandboxed"))
    monkeypatch.setattr(lessons.subprocess, "run", lambda *a, **k: pytest.fail("ran unsandboxed"))
    outcome = test_runner.run_tests(Path(other.root))
    assert outcome.returncode == -1 and outcome.passed == 0
    with pytest.raises(sandbox.SandboxError):
        lessons._run_test_files(Path(other.root), ["tests/test_calc.py"])


def test_profiles_survive_a_round_trip(other):
    assert crew.Target.load(other.state_path) == other
    assert json.loads((other.state_path / crew.PROFILE).read_text())["base_branch"] == "trunk"
    assert [t.name for t in crew.all_targets()] == [other.name]
