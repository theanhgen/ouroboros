"""Tests for DEFAULT_OPENAI_MODEL default configuration."""

try:
    from ouroboros.config import DEFAULT_OPENAI_MODEL
except ImportError:  # pragma: no cover
    from src.ouroboros.config import DEFAULT_OPENAI_MODEL

def test_default_openai_model_defined():
    """DEFAULT_OPENAI_MODEL must be defined and not None."""
    assert DEFAULT_OPENAI_MODEL is not None

def test_default_openai_model_is_non_empty_string():
    """DEFAULT_OPENAI_MODEL must be a non-empty string."""
    assert isinstance(DEFAULT_OPENAI_MODEL, str)
    assert len(DEFAULT_OPENAI_MODEL) > 0

def test_default_openai_model_equals_expected_value():
    """DEFAULT_OPENAI_MODEL must equal the required model identifier."""
    assert DEFAULT_OPENAI_MODEL == "gpt-5.4-nano-2026-03-17"
