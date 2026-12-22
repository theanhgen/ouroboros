"""Unit tests for llm.model_input_budget and llm.estimate_tokens."""

import pytest

from ouroboros.llm import estimate_tokens, model_input_budget

# ---------------------------------------------------------------------------
# estimate_tokens
# ---------------------------------------------------------------------------

def test_estimate_tokens_none() -> None:
    assert estimate_tokens(None) == 0

def test_estimate_tokens_empty_string() -> None:
    assert estimate_tokens("") == 0

def test_estimate_tokens_short_text() -> None:
    result = estimate_tokens("Hello world")
    assert isinstance(result, int)
    assert result > 0

def test_estimate_tokens_long_text() -> None:
    short = estimate_tokens("Hello world")
    long_text = "The quick brown fox jumps over the lazy dog. " * 100
    result = estimate_tokens(long_text)
    assert result > short

def test_estimate_tokens_unicode() -> None:
    result = estimate_tokens("Hello 世界 🚀")
    assert isinstance(result, int)
    assert result >= 0

# ---------------------------------------------------------------------------
# model_input_budget
# ---------------------------------------------------------------------------

def test_model_input_budget_none() -> None:
    assert model_input_budget(None) == model_input_budget("")

def test_model_input_budget_empty_string() -> None:
    budget = model_input_budget("")
    assert isinstance(budget, int)
    assert budget > 0

def test_model_input_budget_unknown_model() -> None:
    default = model_input_budget("")
    assert model_input_budget("unknown-model-xyz") == default
    assert model_input_budget("some-random-llm") == default

def test_model_input_budget_gpt5_prefix() -> None:
    budget = model_input_budget("gpt-5")
    assert isinstance(budget, int)
    assert budget > 0
    assert model_input_budget("gpt-5-preview") == budget
    assert model_input_budget("gpt-5-2025-01") == budget

def test_model_input_budget_gpt4o_prefix() -> None:
    budget = model_input_budget("gpt-4o")
    assert isinstance(budget, int)
    assert budget > 0
    assert model_input_budget("gpt-4o-mini") == budget
    assert model_input_budget("gpt-4o-2024-08-06") == budget

def test_model_input_budget_claude_prefix() -> None:
    budget = model_input_budget("claude-3-opus")
    assert isinstance(budget, int)
    assert budget > 0
    assert model_input_budget("claude-3-sonnet") == budget
    assert model_input_budget("claude-3-haiku") == budget

def test_model_input_budget_gemma_prefix() -> None:
    budget = model_input_budget("gemma-7b")
    assert isinstance(budget, int)
    assert budget > 0
    assert model_input_budget("gemma-2b") == budget

def test_model_input_budget_default_fallback() -> None:
    default = model_input_budget("")
    assert model_input_budget(None) == default
    assert model_input_budget("completely-made-up-model") == default
    assert model_input_budget("") == default
