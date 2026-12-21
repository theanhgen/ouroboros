"""The suite runs on pytest-xdist workers, and coverage is measured by path.

On the Pi the full suite took ~110 s serially (2026-12-21). On 4 xdist workers
it took a third of that locally, but coverage read 78% instead of 81%, enough
to trip the 1-point coverage gate. The cause predates xdist: with
`--cov=ouroboros` coverage.py decides per file, the first time the file runs,
by the running module's name; a test that imports `src.ouroboros.x` leaves x
unmeasured for the rest of that process. Measuring by path does not care.
"""

import subprocess
import sys

import pytest

from ouroboros import test_runner
from ouroboros.test_runner import RunnerOutcome


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _package_repo(root):
    pkg = root / "src" / "ouroboros"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "mod.py").write_text("def f():\n    return 1\n")
    (root / "src" / "__init__.py").write_text("")
    tests = root / "tests"
    tests.mkdir()
    # Runs first, through the src. prefix the way several real tests do.
    (tests / "test_a.py").write_text("from src.ouroboros.mod import f\n\ndef test_a():\n    assert f() == 1\n")
    (tests / "test_b.py").write_text("from ouroboros.mod import f\n\ndef test_b():\n    assert f() == 1\n")
    return root


def test_a_src_prefixed_import_does_not_hide_a_file_from_coverage(tmp_path, monkeypatch):
    pytest.importorskip("pytest_cov")
    root = _package_repo(tmp_path / "repo")
    monkeypatch.setenv("PYTHONPATH", str(root / "src"))
    monkeypatch.setattr(test_runner, "_test_workers", lambda: 0, raising=False)
    outcome = test_runner._run_pytest(root, 120, with_cov=True)
    assert outcome.passed == 2
    assert outcome.coverage_percent == 100.0


@pytest.mark.parametrize("has_xdist, cores, expected", [
    (True, 4, ["-n", "4"]),
    (True, 16, ["-n", "4"]),
    (True, 1, []),
    (False, 4, []),
])
def test_workers_only_with_xdist_and_more_than_one_core(monkeypatch, has_xdist, cores, expected):
    monkeypatch.setattr(test_runner, "_has_xdist", lambda: has_xdist)
    monkeypatch.setattr(test_runner.os, "cpu_count", lambda: cores)
    args = test_runner._pytest_args(test_runner.Path("."), with_cov=False, parallel=True)
    assert args[2:] == expected


def test_a_repo_without_the_source_tree_measures_the_package(tmp_path):
    args = test_runner._pytest_args(tmp_path, with_cov=True, parallel=False)
    assert args[-1] == "--cov=ouroboros"
    (tmp_path / "src" / "ouroboros").mkdir(parents=True)
    args = test_runner._pytest_args(tmp_path, with_cov=True, parallel=False)
    assert args[-1] == "--cov=src/ouroboros"


def test_the_usage_error_retry_runs_serially_without_coverage(tmp_path, monkeypatch):
    """A broken xdist must not leave the gate looking at '0 passed' twice."""
    monkeypatch.setattr(test_runner, "_has_xdist", lambda: True)
    monkeypatch.setattr(test_runner.os, "cpu_count", lambda: 4)
    monkeypatch.setattr(test_runner.SafetyConfig, "sandbox_enabled", False, raising=False)
    commands = []

    def fake_run(cmd, **kwargs):
        if "pytest" not in cmd:  # the cache key's git calls: not a repo here
            return subprocess.CompletedProcess(cmd, 128, "", "not a git repository")
        commands.append(cmd)
        if len(commands) == 1:
            return subprocess.CompletedProcess(cmd, 4, "", "error: unrecognized arguments: -n")
        return subprocess.CompletedProcess(cmd, 0, "3 passed in 0.1s", "")

    monkeypatch.setattr(test_runner.subprocess, "run", fake_run)
    outcome = test_runner.run_tests(tmp_path)
    assert outcome.passed == 3
    assert "-n" in commands[0]
    assert "-n" not in commands[1] and not any(a.startswith("--cov") for a in commands[1])


def test_a_result_from_another_runner_setup_is_not_reused(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("x = 1\n")
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    monkeypatch.setattr(test_runner.SafetyConfig, "sandbox_enabled", False, raising=False)
    runs = []

    def fake(repo_root, timeout, with_cov, phase=None, parallel=True):
        runs.append(repo_root)
        return RunnerOutcome(passed=5, returncode=0, coverage_percent=80.0)

    monkeypatch.setattr(test_runner, "_run_pytest", fake)
    monkeypatch.setattr(test_runner, "_has_xdist", lambda: False)
    test_runner.run_tests(root)
    monkeypatch.setattr(test_runner, "_has_xdist", lambda: True)
    monkeypatch.setattr(test_runner.os, "cpu_count", lambda: 4)
    test_runner.run_tests(root)
    assert len(runs) == 2
