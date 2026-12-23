from unittest import mock

import numpy as np
import pytest

from ouroboros.holographic import encode_fact

def test_returns_numpy_array_of_requested_dim():
    vec = encode_fact("capital of France is Paris", entities=["France", "Paris"], dim=64)
    assert isinstance(vec, np.ndarray)
    assert vec.shape == (64,)

def test_is_deterministic_for_identical_inputs():
    v1 = encode_fact("the cat sat on the mat", entities=["cat", "mat"], dim=32)
    v2 = encode_fact("the cat sat on the mat", entities=["cat", "mat"], dim=32)
    assert np.array_equal(v1, v2)

def test_different_content_produces_different_vectors():
    v1 = encode_fact("apple", entities=["apple"], dim=64)
    v2 = encode_fact("banana", entities=["banana"], dim=64)
    assert not np.array_equal(v1, v2)

def test_different_entities_produce_different_vectors():
    v1 = encode_fact("loves", entities=["Alice", "Bob"], dim=64)
    v2 = encode_fact("loves", entities=["Alice", "Charlie"], dim=64)
    assert not np.array_equal(v1, v2)

def test_empty_entities_still_yields_valid_vector():
    vec = encode_fact("some fact", entities=[], dim=16)
    assert isinstance(vec, np.ndarray)
    assert vec.shape == (16,)
    assert np.isfinite(vec).all()

def test_self_similarity_is_high():
    vec = encode_fact("the quick brown fox", entities=["fox"], dim=128)
    norm = np.linalg.norm(vec)
    sim = np.dot(vec, vec) / (norm * norm)
    assert sim > 0.9

def test_raises_runtime_error_when_numpy_unavailable():
    import ouroboros.holographic as holo

    class NumpyUnavailable:
        """Stand-in for an unavailable numpy: any attribute access fails."""

        def __getattr__(self, name):
            raise RuntimeError("numpy is unavailable")

    with mock.patch.object(holo, "np", NumpyUnavailable(), create=True):
        with pytest.raises(RuntimeError):
            holo.encode_fact("test", entities=[], dim=8)
