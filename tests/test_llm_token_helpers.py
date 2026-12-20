from src.ouroboros.llm import DEFAULT_MAX_REQUEST_TOKENS
from src.ouroboros.llm import estimate_tokens
from src.ouroboros.llm import model_input_budget

def test_estimate_tokens_empty_string():
    assert estimate_tokens('') == 0

def test_estimate_tokens_short_input_ceil():
    assert estimate_tokens('a') == 1
    assert estimate_tokens('ab') == 1
    assert estimate_tokens('abc') == 1
    assert estimate_tokens('abcd') == 2

def test_estimate_tokens_exact_multiple():
    assert estimate_tokens('abcdef') == 2

def test_model_input_budget_gpt5():
    budget = model_input_budget('gpt-5')
    assert isinstance(budget, int)
    assert budget > 0

def test_model_input_budget_gpt4o():
    budget = model_input_budget('gpt-4o')
    assert isinstance(budget, int)
    assert budget > 0

def test_model_input_budget_claude():
    budget = model_input_budget('claude')
    assert isinstance(budget, int)
    assert budget > 0

def test_model_input_budget_llama():
    budget = model_input_budget('llama')
    assert isinstance(budget, int)
    assert budget > 0

def test_model_input_budget_ollama():
    budget = model_input_budget('ollama/')
    assert isinstance(budget, int)
    assert budget > 0

def test_model_input_budget_case_insensitive():
    assert model_input_budget('GPT-5') == model_input_budget('gpt-5')
    assert model_input_budget('Claude') == model_input_budget('claude')

def test_model_input_budget_unknown_fallback():
    assert model_input_budget('unknown-model-xyz') == DEFAULT_MAX_REQUEST_TOKENS
