"""Tests for the shutdown flag lifecycle in src/ouroboros/lifecycle.py."""

import unittest

from ouroboros.lifecycle import is_shutting_down, request_shutdown, reset

class TestLifecycleSimple(unittest.TestCase):
    def setUp(self) -> None:
        reset()

    def test_is_shutting_down_false_initially(self) -> None:
        self.assertFalse(is_shutting_down())

    def test_request_shutdown_sets_flag(self) -> None:
        request_shutdown()
        self.assertTrue(is_shutting_down())

    def test_reset_clears_flag(self) -> None:
        request_shutdown()
        self.assertTrue(is_shutting_down())
        reset()
        self.assertFalse(is_shutting_down())

if __name__ == "__main__":
    unittest.main()
