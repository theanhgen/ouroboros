from ouroboros.attention import _find_verification

def test_flat_dict_with_both_keys_returns_that_dict():
    data = {'verification_code': 'abc123', 'challenge_text': 'hello'}
    assert _find_verification(data) == data

def test_dict_missing_either_key_returns_none():
    assert _find_verification({'challenge_text': 'hello'}) is None
    assert _find_verification({'verification_code': 'abc123'}) is None

def test_nested_dict_returns_nested_object():
    data = {'outer': {'inner': {'verification_code': 'xyz', 'challenge_text': 'world'}}}
    assert _find_verification(data) == {'verification_code': 'xyz', 'challenge_text': 'world'}

def test_dict_with_only_unrelated_keys_returns_none():
    data = {'foo': 'bar', 'baz': 123}
    assert _find_verification(data) is None

def test_non_dict_input_returns_none():
    assert _find_verification(None) is None
    assert _find_verification('not a dict') is None
    assert _find_verification([1, 2, 3]) is None
    assert _find_verification(42) is None
