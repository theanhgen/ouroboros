from ouroboros.storage_helper import extract_items, extract_snapshots

def test_extract_items_bare_list_passthrough():
    data = [1, 2, 3]
    assert extract_items(data, 'items') == [1, 2, 3]

def test_extract_items_dict_valid_key():
    data = {'items': [1, 2, 3]}
    assert extract_items(data, 'items') == [1, 2, 3]

def test_extract_items_missing_key_returns_default():
    data = {'other': []}
    assert extract_items(data, 'items') == []

def test_extract_items_invalid_value_type_returns_default():
    data = {'items': 'not a list'}
    assert extract_items(data, 'items') == []

def test_extract_items_non_list_non_dict_input_returns_default():
    assert extract_items('string', 'items') == []

def test_extract_items_none_input_returns_default():
    assert extract_items(None, 'items') == []

def test_extract_items_ensure_mutates_missing_key():
    data = {'other': []}
    result = extract_items(data, 'items', ensure=True)
    assert result == []
    assert data == {'other': [], 'items': []}

def test_extract_snapshots_bare_list_passthrough():
    data = [{'a': 1}]
    assert extract_snapshots(data, 'snapshots') == [{'a': 1}]

def test_extract_snapshots_dict_valid_key():
    data = {'snapshots': [{'a': 1}]}
    assert extract_snapshots(data, 'snapshots') == [{'a': 1}]

def test_extract_snapshots_missing_key_returns_default():
    data = {'other': []}
    assert extract_snapshots(data, 'snapshots') is None

def test_extract_snapshots_invalid_value_type_returns_default():
    data = {'snapshots': 'not a list'}
    assert extract_snapshots(data, 'snapshots') is None

def test_extract_snapshots_non_list_non_dict_input_returns_default():
    assert extract_snapshots('string', 'snapshots') is None

def test_extract_snapshots_none_input_returns_default():
    assert extract_snapshots(None, 'snapshots') is None
