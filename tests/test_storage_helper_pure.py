# Deterministic unit tests for storage_helper.trim_json_list.
#
# trim_json_list reads a JSON file, bounds a list (root-level, or under
# list_key in an object) to its first max_size elements and writes it back
# only when trimming changed something. extract_items/extract_snapshots are
# covered in test_storage_helper_extract.py and trim_list in
# test_storage_helper_trim.py.

import json

import pytest

from ouroboros.storage_helper import trim_json_list


def _write(path, data):
    path.write_text(json.dumps(data), encoding='utf-8')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def test_trim_json_list_bounds_list_under_key_and_keeps_other_keys(tmp_path):
    target = tmp_path / 'data.json'
    _write(target, {'items': [1, 2, 3, 4, 5], 'meta': 'x'})

    assert trim_json_list(tmp_path, 'data.json', 3, list_key='items') is None

    assert _read(target) == {'items': [1, 2, 3], 'meta': 'x'}


def test_trim_json_list_bounds_root_level_list(tmp_path):
    target = tmp_path / 'data.json'
    _write(target, ['a', 'b', 'c', 'd'])

    trim_json_list(tmp_path, 'data.json', 2)

    assert _read(target) == ['a', 'b']


def test_trim_json_list_max_size_zero_empties_list(tmp_path):
    target = tmp_path / 'data.json'
    _write(target, {'items': [1, 2, 3]})

    trim_json_list(tmp_path, 'data.json', 0, list_key='items')

    assert _read(target) == {'items': []}


def test_trim_json_list_within_limit_does_not_rewrite_file(tmp_path):
    target = tmp_path / 'data.json'
    # Compact formatting: a rewrite would re-indent it, so unchanged bytes
    # prove no write happened.
    original = '{"items": [1, 2]}'
    target.write_text(original, encoding='utf-8')

    trim_json_list(tmp_path, 'data.json', 5, list_key='items')

    assert target.read_text(encoding='utf-8') == original


def test_trim_json_list_root_list_within_limit_does_not_rewrite_file(tmp_path):
    target = tmp_path / 'data.json'
    original = '[1, 2]'
    target.write_text(original, encoding='utf-8')

    trim_json_list(tmp_path, 'data.json', 2)

    assert target.read_text(encoding='utf-8') == original


def test_trim_json_list_missing_file_is_noop(tmp_path):
    trim_json_list(tmp_path, 'absent.json', 3, list_key='items')

    assert not (tmp_path / 'absent.json').exists()


def test_trim_json_list_invalid_json_is_left_untouched(tmp_path):
    target = tmp_path / 'data.json'
    target.write_text('{not json', encoding='utf-8')

    trim_json_list(tmp_path, 'data.json', 1)

    assert target.read_text(encoding='utf-8') == '{not json'


def test_trim_json_list_missing_key_is_noop(tmp_path):
    target = tmp_path / 'data.json'
    original = '{"other": [1, 2, 3]}'
    target.write_text(original, encoding='utf-8')

    trim_json_list(tmp_path, 'data.json', 1, list_key='items')

    assert target.read_text(encoding='utf-8') == original


def test_trim_json_list_non_list_value_under_key_is_noop(tmp_path):
    target = tmp_path / 'data.json'
    original = '{"items": "not a list"}'
    target.write_text(original, encoding='utf-8')

    trim_json_list(tmp_path, 'data.json', 1, list_key='items')

    assert target.read_text(encoding='utf-8') == original


def test_trim_json_list_key_given_but_root_is_list_raises_type_error(tmp_path):
    _write(tmp_path / 'data.json', [1, 2, 3])

    with pytest.raises(TypeError):
        trim_json_list(tmp_path, 'data.json', 1, list_key='items')


def test_trim_json_list_no_key_but_root_is_object_raises_type_error(tmp_path):
    _write(tmp_path / 'data.json', {'items': [1, 2, 3]})

    with pytest.raises(TypeError):
        trim_json_list(tmp_path, 'data.json', 1)


def test_trim_json_list_negative_max_size_raises_value_error(tmp_path):
    target = tmp_path / 'data.json'
    _write(target, [1, 2, 3])

    with pytest.raises(ValueError):
        trim_json_list(tmp_path, 'data.json', -1)

    assert _read(target) == [1, 2, 3]
