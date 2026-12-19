from src.ouroboros.memory import _clamp_trust

def test_negative_values_clamp_to_zero():
    assert _clamp_trust(-1) == 0
    assert _clamp_trust(-0.5) == 0
    assert _clamp_trust(-100) == 0

def test_values_above_one_clamp_to_one():
    assert _clamp_trust(1.5) == 1
    assert _clamp_trust(2) == 1
    assert _clamp_trust(100) == 1

def test_values_within_range_pass_through():
    assert _clamp_trust(0.25) == 0.25
    assert _clamp_trust(0.5) == 0.5
    assert _clamp_trust(0.75) == 0.75

def test_boundary_zero_is_preserved():
    assert _clamp_trust(0) == 0

def test_boundary_one_is_preserved():
    assert _clamp_trust(1) == 1
