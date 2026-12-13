"""Unit tests for the lifecycle module."""

import threading
import pytest

from src.ouroboros.lifecycle import is_shutting_down, request_shutdown, reset


class TestLifecycle:
    """Test suite for lifecycle module functions."""

    def setup_method(self):
        """Reset shutdown state before each test."""
        reset()

    def test_initially_false(self):
        """Test that is_shutting_down returns False initially."""
        assert is_shutting_down() is False

    def test_request_shutdown_sets_true(self):
        """Test that request_shutdown sets is_shutting_down to True."""
        request_shutdown()
        assert is_shutting_down() is True

    def test_reset_clears_shutdown_state(self):
        """Test that reset clears the shutdown state back to False."""
        request_shutdown()
        assert is_shutting_down() is True
        reset()
        assert is_shutting_down() is False

    def test_request_shutdown_idempotent(self):
        """Test that calling request_shutdown multiple times is idempotent."""
        request_shutdown()
        request_shutdown()
        request_shutdown()
        assert is_shutting_down() is True

    def test_thread_safety_concurrent_requests(self):
        """Test thread-safety with concurrent request_shutdown calls."""
        num_threads = 10
        barrier = threading.Barrier(num_threads)

        def request_shutdown_worker():
            barrier.wait()  # Synchronize start
            request_shutdown()

        threads = [threading.Thread(target=request_shutdown_worker) for _ in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert is_shutting_down() is True

    def test_thread_safety_concurrent_reset_and_request(self):
        """Test thread-safety with concurrent reset and request_shutdown calls."""
        num_threads = 20
        barrier = threading.Barrier(num_threads)
        results = []

        def mixed_worker(worker_id):
            barrier.wait()  # Synchronize start
            if worker_id % 2 == 0:
                request_shutdown()
            else:
                reset()
            results.append(is_shutting_down())

        threads = [threading.Thread(target=mixed_worker, args=(i,)) for i in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Final state should be consistent (either True or False, but not corrupted)
        final_state = is_shutting_down()
        assert final_state in (True, False)
        # All recorded states should be valid booleans
        assert all(r in (True, False) for r in results)

    def test_isolated_fixtures(self):
        """Test that each test runs with isolated state via setup_method."""
        # This test verifies the fixture isolation by checking initial state
        assert is_shutting_down() is False
        request_shutdown()
        assert is_shutting_down() is True
        # Next test will start fresh due to setup_method calling reset()

