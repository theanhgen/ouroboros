"""pull_latest must never pull another branch into the one checked out.

On 2026-12-21 the moltbook loop's deploy poll looked up the current branch
while the improvement cycle, in the same checkout, was on its PR branch. The
cycle switched back to main, the poll then ran `git pull --ff-only origin
<PR branch>`, and main fast-forwarded onto the PR's commit. GitHub squash-
merged the PR as a different commit, so main could no longer fast-forward or
push: every cycle after it was skipped_dirty_repo, for 2.5 hours.
"""

import subprocess

from ouroboros import git_ops


def _run(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _clone_with_pushed_branch(tmp_path):
    remote = tmp_path / "remote.git"
    _run(tmp_path, "init", "-q", "--bare", str(remote))
    repo = tmp_path / "repo"
    repo.mkdir()
    _run(repo, "init", "-q", "-b", "main")
    _run(repo, "remote", "add", "origin", str(remote))
    (repo / "a.txt").write_text("a\n")
    _run(repo, "add", ".")
    _run(repo, "commit", "-qm", "init")
    _run(repo, "push", "-q", "-u", "origin", "main")
    _run(repo, "checkout", "-q", "-b", "pr-branch")
    (repo / "b.txt").write_text("b\n")
    _run(repo, "add", ".")
    _run(repo, "commit", "-qm", "pr work")
    _run(repo, "push", "-q", "-u", "origin", "pr-branch")
    return repo


def test_a_branch_switch_during_the_pull_does_not_pull_the_old_branch(tmp_path, monkeypatch):
    repo = _clone_with_pushed_branch(tmp_path)
    main_before = _run(repo, "rev-parse", "main")
    real_current_branch = git_ops.current_branch

    def lookup_then_cycle_switches_back(r):
        name = real_current_branch(r)
        _run(repo, "checkout", "-q", "main")  # the improvement cycle, meanwhile
        return name

    monkeypatch.setattr(git_ops, "current_branch", lookup_then_cycle_switches_back)
    _run(repo, "checkout", "-q", "pr-branch")
    git_ops.pull_latest(repo)
    _run(repo, "checkout", "-q", "main")
    assert _run(repo, "rev-parse", "main") == main_before


def test_main_still_pulls_new_commits_from_origin(tmp_path):
    repo = _clone_with_pushed_branch(tmp_path)
    other = tmp_path / "other"
    _run(tmp_path, "clone", "-q", "-b", "main", str(tmp_path / "remote.git"), str(other))
    (other / "src").mkdir()
    (other / "src" / "c.py").write_text("x = 1\n")
    _run(other, "add", ".")
    _run(other, "commit", "-qm", "merged elsewhere")
    _run(other, "push", "-q", "origin", "main")
    _run(repo, "checkout", "-q", "main")
    assert git_ops.pull_latest(repo) is True
    assert (repo / "src" / "c.py").exists()
