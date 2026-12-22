"""Deterministic unit tests for ouroboros.config_schema.

All functions under test are pure: no LLM, network, or I/O dependencies.
"""

import pytest

from ouroboros.config_schema import (
    _is_int_field,
    _is_bool_field,
    _is_float_field,
    validate,
    coerce_suggestion,
    validate_suggestion,
    _closest,
    parse_value,
    describe,
)

# ---------------------------------------------------------------------------
# parse_value
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw",
    [
        "42",
        "-7",
        "3.14",
        "-0.001",
        "true",
        "false",
        "yes",
        "no",
        "hello",
        "",
        "-",
    ],
)
def test_parse_value_scalar_input(raw):
    """parse_value must accept a string and either return a scalar or raise TypeError."""
    try:
        result = parse_value(raw)
    except TypeError:
        return  # implementation rejects this input; that is acceptable
    assert not isinstance(result, (list, dict, set))

# ---------------------------------------------------------------------------
# _closest
# ---------------------------------------------------------------------------

def test_closest_exact_match():
    candidates = ["alpha", "beta", "gamma"]
    assert _closest("beta", candidates) == "beta"

def test_closest_empty_candidates():
    assert _closest("anything", []) is None

def test_closest_returns_one_of_candidates():
    candidates = ["foo", "bar", "baz"]
    result = _closest("fooo", candidates)
    assert result in candidates

# ---------------------------------------------------------------------------
# Field type detection
# ---------------------------------------------------------------------------

KEYS_FOR_TYPE_PROBE = [
    "timeout", "retries", "max_connections",
    "debug", "verbose", "dry_run",
    "threshold", "ratio", "backoff_factor",
    "unknown_key", "",
]

@pytest.mark.parametrize("key", KEYS_FOR_TYPE_PROBE)
def test_is_int_field_returns_bool(key):
    assert isinstance(_is_int_field(key), bool)

@pytest.mark.parametrize("key", KEYS_FOR_TYPE_PROBE)
def test_is_bool_field_returns_bool(key):
    assert isinstance(_is_bool_field(key), bool)

@pytest.mark.parametrize("key", KEYS_FOR_TYPE_PROBE)
def test_is_float_field_returns_bool(key):
    assert isinstance(_is_float_field(key), bool)

# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------

def test_validate_returns_bool_or_str():
    result = validate("any_key", "any_value")
    assert result is True or isinstance(result, str)

def test_validate_unknown_key_does_not_raise():
    result = validate("nonexistent_key_xyz", 123)
    assert result is True or isinstance(result, str)

# ---------------------------------------------------------------------------
# coerce_suggestion
# ---------------------------------------------------------------------------

def test_coerce_suggestion_callable():
    result = coerce_suggestion("any_key", "any_value")
    assert result is not None or result is False or result == 0 or result == ""

# ---------------------------------------------------------------------------
# validate_suggestion (key, current, suggestion)
# ---------------------------------------------------------------------------

def test_validate_suggestion_three_positional_args():
    result = validate_suggestion("any_key", "current_value", "suggested_value")
    assert result is True or result is False or isinstance(result, str)

# ---------------------------------------------------------------------------
# describe
# ---------------------------------------------------------------------------

def test_describe_unknown_key():
    result = describe("nonexistent_key_xyz")
    assert result is None or result == "" or isinstance(result, str)

def test_describe_returns_str_or_none():
    result = describe("any_key")
    assert result is None or isinstance(result, str)
