import pytest
from ouroboros.llm import estimate_tokens, model_input_budget

def test_estimate_tokens_empty_string():
    assert estimate_tokens("") == 0

def test_estimate_tokens_non_empty_positive():
    count = estimate_tokens("hello world")
    assert isinstance(count, int)
    assert count > 0

def test_estimate_tokens_monotonic():
    short = estimate_tokens("cat")
    medium = estimate_tokens("cat sat on the mat")
    long = estimate_tokens("the cat sat on the mat in the house")
    assert short <= medium <= long

def test_model_input_budget_positive():
    budget = model_input_budget("gpt-3.5-turbo")
    assert isinstance(budget, int)
    assert budget > 0
