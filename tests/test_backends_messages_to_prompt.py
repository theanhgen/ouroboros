from ouroboros.backends import _messages_to_prompt

def test_non_empty_system_and_user_without_json():
    result = _messages_to_prompt('System prompt', 'User prompt', want_json=False)
    assert result == 'System prompt\n\nUser prompt'

def test_empty_system_without_json():
    result = _messages_to_prompt('', 'User prompt', want_json=False)
    assert result == 'User prompt'

def test_both_empty_without_json():
    result = _messages_to_prompt('', '', want_json=False)
    assert result == ''

def test_non_empty_system_and_user_with_json():
    result = _messages_to_prompt('System prompt', 'User prompt', want_json=True)
    assert result == 'System prompt\n\nUser prompt\n\nRespond with ONLY valid JSON. No markdown fences, no prose.'

def test_empty_system_with_json():
    result = _messages_to_prompt('', 'User prompt', want_json=True)
    assert result == 'User prompt\n\nRespond with ONLY valid JSON. No markdown fences, no prose.'
