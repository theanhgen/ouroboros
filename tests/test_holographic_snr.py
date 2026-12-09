"""Tests for snr_estimate validation and edge cases."""

import math
import pytest

from ouroboros.holographic import snr_estimate


def test_snr_estimate_positive_dim():
    """Test that valid positive dimensions work correctly."""
    # Basic case: dim=1024, n_items=100 -> SNR = sqrt(10.24) ≈ 3.2
    snr = snr_estimate(1024, 100)
    assert math.isclose(snr, math.sqrt(10.24), rel_tol=1e-6)

    # Boundary case: dim = 2 * n_items -> SNR = sqrt(2)
    snr = snr_estimate(200, 100)
    assert math.isclose(snr, math.sqrt(2), rel_tol=1e-6)

    # High SNR case
    snr = snr_estimate(10000, 10)
    assert math.isclose(snr, math.sqrt(1000), rel_tol=1e-6)


def test_snr_estimate_zero_dim_raises():
    """Test that dim=0 raises ValueError."""
    with pytest.raises(ValueError, match="dim must be positive, got 0"):
        snr_estimate(0, 100)


def test_snr_estimate_negative_dim_raises():
    """Test that negative dim raises ValueError."""
    with pytest.raises(ValueError, match="dim must be positive, got -1"):
        snr_estimate(-1, 100)

    with pytest.raises(ValueError, match="dim must be positive, got -100"):
        snr_estimate(-100, 100)


def test_snr_estimate_zero_n_items_returns_inf():
    """Test that n_items=0 returns infinity (avoids ZeroDivisionError)."""
    assert snr_estimate(1024, 0) == float("inf")


def test_snr_estimate_negative_n_items_returns_inf():
    """Test that negative n_items returns infinity."""
    assert snr_estimate(1024, -1) == float("inf")
    assert snr_estimate(1024, -100) == float("inf")


def test_snr_estimate_insufficient_dim_raises():
    """Test that dim < 2 * n_items raises ValueError for unreliable SNR."""
    # dim=100, n_items=100 -> SNR=1 < sqrt(2)
    with pytest.raises(ValueError, match="must be >= 2 \\* n_items"):
        snr_estimate(100, 100)

    # dim=150, n_items=100 -> SNR=sqrt(1.5) < sqrt(2)
    with pytest.raises(ValueError, match="must be >= 2 \\* n_items"):
        snr_estimate(150, 100)


def test_snr_estimate_warning_near_capacity(caplog):
    """Test that SNR between sqrt(2) and 2.0 logs a warning."""
    import logging
    caplog.set_level(logging.WARNING)
    
    # dim=500, n_items=100 -> SNR=sqrt(5)≈2.236 > 2.0, no warning
    snr_estimate(500, 100)
    assert len(caplog.records) == 0
    
    caplog.clear()
    
    # dim=300, n_items=100 -> SNR=sqrt(3)≈1.732, between sqrt(2) and 2.0
    snr_estimate(300, 100)
    assert len(caplog.records) == 1
    assert "HRR storage near capacity" in caplog.text
    assert "SNR=1.73" in caplog.text
