import math

import pytest
from ouroboros.holographic import snr_estimate

def test_snr_estimate_dim_leq_zero_raises_value_error():
    for dim in (0, -1, -100):
        with pytest.raises(ValueError):
            snr_estimate(dim, 1)

def test_snr_estimate_n_items_leq_zero_returns_inf():
    for n_items in (0, -1, -5):
        result = snr_estimate(10, n_items)
        assert math.isinf(result)
        assert result > 0

def test_snr_estimate_dim_lt_2n_items_raises_value_error():
    with pytest.raises(ValueError, match="SNR"):
        snr_estimate(3, 2)

def test_snr_estimate_dim_eq_2n_items_returns_sqrt2():
    result = snr_estimate(4, 2)
    assert result == math.sqrt(2)

def test_snr_estimate_snr_below_2_logs_warning(caplog):
    caplog.set_level("WARNING")
    result = snr_estimate(3, 1)
    assert "SNR" in caplog.text or "snr" in caplog.text.lower()
    assert math.isclose(result, math.sqrt(3), rel_tol=1e-9)

def test_snr_estimate_snr_well_above_2_returns_exact_float():
    result = snr_estimate(100, 1)
    assert isinstance(result, float)
    assert result == 10.0
