"""Deterministic unit tests for the pure ``trim_list`` helper.

``trim_list`` caps a sequence at ``max_size`` elements: longer inputs are
sliced to their first ``max_size`` elements, already-short inputs come back
with unchanged contents (as an equal list, not necessarily the same
object), and a negative ``max_size`` is rejected.
"""

import pytest

from ouroboros.storage_helper import trim_list

def test_trim_list_keeps_first_n_elements_for_long_list():
    data = [1, 2, 3, 4, 5]

    result = trim_list(data, 3)

    assert result == [1, 2, 3]
    assert data == [1, 2, 3, 4, 5]  # pure helper: input is not mutated

def test_trim_list_short_list_returns_equal_list():
    data = [1, 2, 3]

    result = trim_list(data, 5)

    assert result == [1, 2, 3]
    assert data == [1, 2, 3]  # input untouched

def test_trim_list_empty_list_returns_empty_list():
    assert trim_list([], 5) == []

def test_trim_list_max_size_zero_returns_empty_list():
    assert trim_list([1, 2, 3], 0) == []

def test_trim_list_negative_max_size_raises_value_error():
    with pytest.raises(ValueError):
        trim_list([1, 2, 3], -1)

def test_trim_list_slices_string_input_like_sequence():
    assert trim_list("hello", 3) == "hel"
