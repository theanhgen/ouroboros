"""Tests for the improvement_runner module."""

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ouroboros.improvement_runner import _repo_relative


class TestRepoRelative:
    """Tests for the _repo_relative function."""

    def test_normal_src_path_with_repo_root(self):
        """Absolute path under repo_root with src/ should be normalized."""
        repo_root = "/home/user/ouroboros"
        assert _repo_relative("/home/user/ouroboros/src/a.py", repo_root) == "src/a.py"

    def test_normal_tests_path_with_repo_root(self):
        """Absolute path under repo_root with tests/ should be normalized."""
        repo_root = "/home/user/ouroboros"
        assert _repo_relative("/home/user/ouroboros/tests/unit/test.py", repo_root) == "tests/unit/test.py"

    def test_src_subdir_with_repo_root(self):
        """src/ with subdirectories should be normalized."""
        repo_root = "/home/user/project"
        assert _repo_relative("/home/user/project/src/subdir/file.py", repo_root) == "src/subdir/file.py"

    def test_tests_integration_with_repo_root(self):
        """tests/ with subdirectories should be normalized."""
        repo_root = "/home/user/project"
        assert _repo_relative("/home/user/project/tests/integration/test.py", repo_root) == "tests/integration/test.py"

    def test_mysrc_should_not_match_src(self):
        """mysrc/ should not match src/ (the bug case)."""
        repo_root = "/home/user/ouroboros"
        # Path not under repo_root - should return original
        assert _repo_relative("/home/user/mysrc/tests/file.py", repo_root) == "/home/user/mysrc/tests/file.py"

    def test_src_backup_should_not_match_src(self):
        """src_backup/ should not match src/ (the bug case)."""
        repo_root = "/home/user/ouroboros"
        assert _repo_relative("/home/user/src_backup/file.py", repo_root) == "/home/user/src_backup/file.py"

    def test_relative_src_path(self):
        """Already-relative src/ path should stay as-is."""
        assert _repo_relative("src/a.py") == "src/a.py"

    def test_relative_tests_path(self):
        """Already-relative tests/ path should stay as-is."""
        assert _repo_relative("tests/unit/test.py") == "tests/unit/test.py"

    def test_relative_other_path(self):
        """Other relative paths should stay as-is."""
        assert _repo_relative("other/file.py") == "other/file.py"

    def test_absolute_path_without_repo_root(self):
        """Absolute path without repo_root should not be stripped (fallback behavior)."""
        assert _repo_relative("/home/user/ouroboros/src/a.py") == "/home/user/ouroboros/src/a.py"
        assert _repo_relative("/home/user/mysrc/tests/file.py") == "/home/user/mysrc/tests/file.py"

    def test_path_under_repo_but_not_src_or_tests(self):
        """Path under repo_root but not starting with src/ or tests/ should return original."""
        repo_root = "/home/user/ouroboros"
        assert _repo_relative("/home/user/ouroboros/docs/readme.md", repo_root) == "/home/user/ouroboros/docs/readme.md"

