"""Unit tests for pure holographic vector operations.

All tests are deterministic, use fixed dimensions, and do not rely on
randomness, mocks, LLM calls, git, or network access.
"""

import numpy as np
import pytest

from ouroboros.holographic import (
    encode_atom,
    bind,
    unbind,
    bundle,
    similarity,
    phases_to_bytes,
    bytes_to_phases,
)

# Fixed dimension for all vector tests (no randomness).
DIM = 128

def test_encode_atom_returns_requested_dimension_and_is_deterministic():
    """encode_atom returns a vector of the requested dimension and is deterministic."""
    first = encode_atom("apple", DIM)
    second = encode_atom("apple", DIM)
    other = encode_atom("banana", DIM)

    assert len(first) == DIM
    assert len(second) == DIM
    assert len(other) == DIM
    assert np.array_equal(first, second)  # same input => same output

def test_bind_unbind_recovers_original_vector():
    """bind followed by unbind recovers the original vector (inverse property)."""
    v1 = encode_atom("red", DIM)
    v2 = encode_atom("blue", DIM)

    bound = bind(v1, v2)
    recovered = unbind(bound, v2)

    assert similarity(recovered, v1) == pytest.approx(1.0, abs=1e-6)

def test_bundle_preserves_dimensionality_and_is_commutative():
    """bundle preserves dimensionality and is commutative."""
    v1 = encode_atom("cat", DIM)
    v2 = encode_atom("dog", DIM)

    bundled = bundle(v1, v2)
    assert len(bundled) == DIM
    assert np.array_equal(bundle(v1, v2), bundle(v2, v1))

def test_similarity_is_symmetric_and_self_maximal():
    """similarity is symmetric and self-similarity is maximal."""
    v1 = encode_atom("alpha", DIM)
    v2 = encode_atom("beta", DIM)

    assert similarity(v1, v2) == pytest.approx(similarity(v2, v1), abs=1e-6)
    assert similarity(v1, v1) == pytest.approx(1.0, abs=1e-6)

def test_phases_to_bytes_and_bytes_to_phases_are_round_trip_inverses():
    """phases_to_bytes and bytes_to_phases are round-trip inverses."""
    fixed_phases = np.array([0.0, 1.57079632679, 3.14159265359, 4.7123889], dtype=np.float64)

    encoded = phases_to_bytes(fixed_phases)
    decoded = bytes_to_phases(encoded)

    assert np.allclose(decoded, fixed_phases, atol=1e-6)
