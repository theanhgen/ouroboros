"""A green suite result is reused for an unchanged tree (2026-12-21).

Each cycle starts by running the suite on main, which most cycles have not
changed; on the Pi that is ~110s of a ~17 minute cycle.
"""

import json
import os
import subprocess
import time

import pytest

from ouroboros import test_runner
from ouroboros.test_runner import RunnerOutcome


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "src" / "a.py").write_text("x = 1\n")
    (root / "config" / "state.json").write_text("{}\n")
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return root


class _Runs(list):
    pass


@pytest.fixture
def pytest_runs(monkeypatch):
    runs = _Runs()
    result = {"outcome": RunnerOutcome(passed=5, returncode=0, coverage_percent=80.0)}

    def fake(repo_root, timeout, with_cov, phase=None):
        runs.append(repo_root)
        return result["outcome"]

    monkeypatch.setattr(test_runner, "_run_pytest", fake)
    monkeypatch.setattr(test_runner.SafetyConfig, "sandbox_enabled", False, raising=False)
    runs.result = result
    return runs


def test_an_unchanged_tree_runs_the_suite_once(repo, pytest_runs):
    first = test_runner.run_tests(repo)
    second = test_runner.run_tests(repo)
    assert len(pytest_runs) == 1
    assert second.passed == first.passed == 5 and second.coverage_percent == 80.0


def test_a_state_file_change_still_reuses_the_result(repo, pytest_runs):
    test_runner.run_tests(repo)
    (repo / "config" / "state.json").write_text('{"n": 1}\n')
    test_runner.run_tests(repo)
    assert len(pytest_runs) == 1


@pytest.mark.parametrize("change", ["edit", "untracked"])
def test_a_code_change_runs_the_suite_again(repo, pytest_runs, change):
    test_runner.run_tests(repo)
    if change == "edit":
        (repo / "src" / "a.py").write_text("x = 2\n")
    else:
        (repo / "src" / "b.py").write_text("y = 1\n")
    test_runner.run_tests(repo)
    assert len(pytest_runs) == 2


def test_a_red_result_is_never_reused(repo, pytest_runs):
    pytest_runs.result["outcome"] = RunnerOutcome(passed=4, failed=1, returncode=1)
    test_runner.run_tests(repo)
    test_runner.run_tests(repo)
    assert len(pytest_runs) == 2


def test_outside_a_git_repo_nothing_is_cached(tmp_path, pytest_runs):
    test_runner.run_tests(tmp_path)
    test_runner.run_tests(tmp_path)
    assert len(pytest_runs) == 2

def test_cached_outcome_invalid_json_returns_none(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(test_runner, "_RESULT_CACHE_DIR", tmp_path)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    (tmp_path / commit).write_text("{not valid json")
    assert test_runner._cached_outcome(repo) is None

def test_cached_outcome_stale_returns_none(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(test_runner, "_RESULT_CACHE_DIR", tmp_path)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    cache_file = tmp_path / commit
    cache_file.write_text(
        json.dumps({"passed": 5, "returncode": 0, "coverage_percent": 80.0})
    )
    old_time = time.time() - test_runner._RESULT_CACHE_SECONDS - 1
    os.utime(cache_file, (old_time, old_time))
    assert test_runner._cached_outcome(repo) is None

def test_cached_outcome_missing_fields_returns_none(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(test_runner, "_RESULT_CACHE_DIR", tmp_path)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    (tmp_path / commit).write_text(
        json.dumps({"passed": 5, "coverage_percent": 80.0})
    )
    assert test_runner._cached_outcome(repo) is None
