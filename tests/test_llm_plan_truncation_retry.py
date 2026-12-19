# Regression tests for plan_code_change retry on truncated replies.
try:
    import ouroboros.llm as llm
except ImportError:  # pragma: no cover - fall back when src is on sys.path
    import src.ouroboros.llm as llm

plan_code_change = llm.plan_code_change

def _sample_task():
    return {
        'task_type': 'refactor',
        'description': 'simplify the module',
        'target_files': ['src/ouroboros/llm.py'],
    }

def test_truncated_plan_is_retried_once(monkeypatch):
    calls = []
    errors = []

    def fake_chat(client, system_prompt, user_prompt, model, response_format=None, max_tokens=8000, on_error=None):
        calls.append((system_prompt, user_prompt, max_tokens))
        if len(calls) == 1:
            if on_error is not None:
                on_error('TruncatedResponse: hit max_tokens=32000 (finish_reason=length)')
            return '', None
        return 'short plan', None

    monkeypatch.setattr(llm, 'chat_completion', fake_chat)
    result = plan_code_change(None, _sample_task(), 'print(1)', on_error=errors.append)
    assert result == ('short plan', None)
    assert len(calls) == 2
    assert '## Problem' in calls[1][1]
    assert '300 words' in calls[1][1]
    assert errors == ['TruncatedResponse: hit max_tokens=32000 (finish_reason=length)']

def test_both_truncated_reports_and_returns_none(monkeypatch):
    calls = []
    errors = []

    def fake_chat(client, system_prompt, user_prompt, model, response_format=None, max_tokens=8000, on_error=None):
        calls.append(None)
        if on_error is not None:
            on_error('TruncatedResponse: hit max_tokens=32000 (finish_reason=length)')
        return '', None

    monkeypatch.setattr(llm, 'chat_completion', fake_chat)
    result = plan_code_change(None, _sample_task(), 'print(1)', on_error=errors.append)
    assert result[0] is None
    assert len(calls) == 2
    assert errors == [
        'TruncatedResponse: hit max_tokens=32000 (finish_reason=length)',
        'TruncatedResponse: hit max_tokens=32000 (finish_reason=length)',
    ]

def test_connection_error_is_not_retried(monkeypatch):
    calls = []
    errors = []

    def fake_chat(client, system_prompt, user_prompt, model, response_format=None, max_tokens=8000, on_error=None):
        calls.append(None)
        if on_error is not None:
            on_error('ConnectionError: x')
        return '', None

    monkeypatch.setattr(llm, 'chat_completion', fake_chat)
    result = plan_code_change(None, _sample_task(), 'print(1)', on_error=errors.append)
    assert result[0] is None
    assert len(calls) == 1
    assert errors == ['ConnectionError: x']
