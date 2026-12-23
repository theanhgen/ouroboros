import unittest
from unittest.mock import patch, MagicMock
import subprocess
from pathlib import Path
from ouroboros.backends import _run_codex_with_fallbacks, CLIBackendError

class TestCodexFallbacks(unittest.TestCase):
    def setUp(self):
        self.repo = Path("/tmp/repo")
        self.config = MagicMock()
        self.config.codex_base_url = "http://localhost"
        self.config.codex_fallback_models = ["fallback-model"]
        self.binary = "/usr/bin/codex"
        self.prompt = "prompt"
        self.model = "model-a"
        self.timeout = 10
        self.untracked_before = set()
        self.dirty_before = {}

    @patch("ouroboros.backends._run_codex")
    @patch("ouroboros.backends._reset_worktree")
    def test_retries_on_backend_error(self, mock_reset, mock_run):
        # 1st attempt fails, 2nd attempt succeeds
        mock_run.side_effect = [
            CLIBackendError("first fail"),
            ("success", {"a": 1})
        ]
        
        result = _run_codex_with_fallbacks(
            self.binary, self.prompt, self.model, self.repo, self.config, self.timeout, 
            self.untracked_before, self.dirty_before
        )
        
        self.assertEqual(result, ("success", {"a": 1}))
        self.assertEqual(mock_run.call_count, 2)
        mock_reset.assert_called_once()
        # Verify correct models passed
        self.assertEqual(mock_run.call_args_list[0].kwargs['model'], "model-a")
        self.assertEqual(mock_run.call_args_list[1].kwargs['model'], "fallback-model")

    @patch("ouroboros.backends._run_codex")
    @patch("ouroboros.backends._reset_worktree")
    def test_does_not_retry_on_timeout(self, mock_reset, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=["codex"], timeout=10)
        
        with self.assertRaises(subprocess.TimeoutExpired):
            _run_codex_with_fallbacks(
                self.binary, self.prompt, self.model, self.repo, self.config, self.timeout, 
                self.untracked_before, self.dirty_before
            )
        
        self.assertEqual(mock_run.call_count, 1)
        mock_reset.assert_not_called()

    @patch("ouroboros.backends._run_codex")
    @patch("ouroboros.backends._reset_worktree")
    def test_does_not_retry_on_filenotfound(self, mock_reset, mock_run):
        mock_run.side_effect = FileNotFoundError("binary not found")
        
        with self.assertRaises(FileNotFoundError):
            _run_codex_with_fallbacks(
                self.binary, self.prompt, self.model, self.repo, self.config, self.timeout, 
                self.untracked_before, self.dirty_before
            )
        
        self.assertEqual(mock_run.call_count, 1)
        mock_reset.assert_not_called()

    @patch("ouroboros.backends._run_codex")
    @patch("ouroboros.backends._reset_worktree")
    def test_raises_if_all_fail(self, mock_reset, mock_run):
        mock_run.side_effect = [
            CLIBackendError("1"),
            CLIBackendError("2")
        ]
        
        with self.assertRaises(CLIBackendError) as cm:
            _run_codex_with_fallbacks(
                self.binary, self.prompt, self.model, self.repo, self.config, self.timeout, 
                self.untracked_before, self.dirty_before
            )
        
        self.assertEqual(str(cm.exception), "2")
        self.assertEqual(mock_run.call_count, 2)
        self.assertEqual(mock_reset.call_count, 1)
