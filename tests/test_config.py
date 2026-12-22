from types import SimpleNamespace

from ouroboros.config import SafetyConfig, reviewer_safety_kwargs
from ouroboros.model_defaults import DEFAULT_OPENAI_MODEL

def test_safety_config_defaults():
    config = SafetyConfig()
    assert config.pr_only is True
    assert config.allow_self_modification is True
    assert config.reviewer_model == DEFAULT_OPENAI_MODEL
    assert "src/ouroboros/" in config.allowed_modification_paths
    assert "config.py" in config.forbidden_modification_paths

def test_safety_config_override():
    config = SafetyConfig(pr_only=False, max_improvements_per_day=10)
    assert config.pr_only is False
    assert config.max_improvements_per_day == 10

def test_reviewer_safety_kwargs_default_backend_is_openai():
    cfg = SimpleNamespace()
    kwargs = reviewer_safety_kwargs(cfg)
    assert kwargs["reviewer_backend"] == "openai"

def test_reviewer_safety_kwargs_uses_cfg_backend():
    cfg = SimpleNamespace(reviewer_backend="litellm")
    kwargs = reviewer_safety_kwargs(cfg)
    assert kwargs["reviewer_backend"] == "litellm"

def test_reviewer_safety_kwargs_includes_model_only_when_set():
    cfg_set = SimpleNamespace(reviewer_backend="openai", reviewer_model="gpt-4")
    kwargs_set = reviewer_safety_kwargs(cfg_set)
    assert kwargs_set["reviewer_model"] == "gpt-4"

    cfg_unset = SimpleNamespace(reviewer_backend="openai")
    kwargs_unset = reviewer_safety_kwargs(cfg_unset)
    assert "reviewer_model" not in kwargs_unset

def test_reviewer_safety_kwargs_includes_base_url_only_when_set():
    cfg_set = SimpleNamespace(reviewer_backend="openai", reviewer_base_url="http://localhost:8000")
    kwargs_set = reviewer_safety_kwargs(cfg_set)
    assert kwargs_set["reviewer_base_url"] == "http://localhost:8000"

    cfg_unset = SimpleNamespace(reviewer_backend="openai")
    kwargs_unset = reviewer_safety_kwargs(cfg_unset)
    assert "reviewer_base_url" not in kwargs_unset

def test_reviewer_safety_kwargs_includes_api_key_only_when_not_none():
    cfg_set = SimpleNamespace(reviewer_backend="openai", reviewer_api_key="sk-test123")
    kwargs_set = reviewer_safety_kwargs(cfg_set)
    assert kwargs_set["reviewer_api_key"] == "sk-test123"

    cfg_none = SimpleNamespace(reviewer_backend="openai", reviewer_api_key=None)
    kwargs_none = reviewer_safety_kwargs(cfg_none)
    assert "reviewer_api_key" not in kwargs_none

    cfg_unset = SimpleNamespace(reviewer_backend="openai")
    kwargs_unset = reviewer_safety_kwargs(cfg_unset)
    assert "reviewer_api_key" not in kwargs_unset

def test_reviewer_safety_kwargs_missing_fields_fall_back_to_defaults_without_error():
    cfg = SimpleNamespace()
    kwargs = reviewer_safety_kwargs(cfg)
    assert isinstance(kwargs, dict)
    assert kwargs["reviewer_backend"] == "openai"

def test_reviewer_safety_kwargs_cfg_with_no_reviewer_attributes_returns_valid_dict():
    cfg = SimpleNamespace()
    kwargs = reviewer_safety_kwargs(cfg)
    assert isinstance(kwargs, dict)
    assert kwargs["reviewer_backend"] == "openai"
