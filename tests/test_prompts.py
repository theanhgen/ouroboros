import pytest

from ouroboros.prompts import (
    load_comment_system_prompt,
    load_post_generation_prompt,
    load_code_suggestion_prompt,
    load_comment_analysis_prompt,
    load_question_post_prompt,
    load_comment_mining_prompt,
    load_topic_signal_prompt,
    load_insight_extraction_prompt,
    load_kb_summary_prompt,
    load_github_issue_analysis_prompt,
    load_github_issue_fix_prompt,
    load_suggestion_implementation_prompt,
)

LOADERS = [
    load_comment_system_prompt,
    load_post_generation_prompt,
    load_code_suggestion_prompt,
    load_comment_analysis_prompt,
    load_question_post_prompt,
    load_comment_mining_prompt,
    load_topic_signal_prompt,
    load_insight_extraction_prompt,
    load_kb_summary_prompt,
    load_github_issue_analysis_prompt,
    load_github_issue_fix_prompt,
    load_suggestion_implementation_prompt,
]

@pytest.mark.parametrize("loader", LOADERS, ids=[fn.__name__ for fn in LOADERS])
def test_prompt_loader_returns_nonempty_str(loader):
    """Each parameterless loader returns a non-empty str."""
    result = loader()
    assert isinstance(result, str)
    assert len(result) > 0

@pytest.mark.parametrize("loader", LOADERS, ids=[fn.__name__ for fn in LOADERS])
def test_prompt_loader_is_stable_across_repeated_calls(loader):
    """Each parameterless loader is deterministic: repeated calls return the same str."""
    first = loader()
    second = loader()
    third = loader()
    assert first == second == third
