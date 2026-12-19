from ouroboros.config_schema import _closest

def test_closest_exact_key_returns_key():
    known = {'host': 'localhost', 'port': 8080}
    assert _closest('host', known) == 'host'

def test_closest_near_miss_returns_closest_key():
    known = {'host': 'localhost', 'port': 8080}
    assert _closest('hosst', known) == 'host'

def test_closest_unrelated_key_returns_none():
    known = {'host': 'localhost', 'port': 8080}
    assert _closest('xyzzy', known) is None

def test_closest_empty_known_returns_none():
    known = {}
    assert _closest('host', known) is None
