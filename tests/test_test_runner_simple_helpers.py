import sys
from pathlib import Path

# Ensure the ouroboros package (src/ouroboros) is importable whether or not the
# project has been installed in editable mode.
_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from ouroboros.test_runner import _is_special_file_reference, _create_line_range

def test_is_special_file_reference_true():
    assert _is_special_file_reference("<string>") is True
    assert _is_special_file_reference("<stdin>") is True
    assert _is_special_file_reference("<module>") is True
    assert _is_special_file_reference("<frozen importlib._bootstrap>") is True

def test_is_special_file_reference_false():
    assert _is_special_file_reference(None) is False
    assert _is_special_file_reference("") is False
    assert _is_special_file_reference("/usr/local/lib/python3.11/os.py") is False
    assert _is_special_file_reference("foo.py") is False

def test_create_line_range_none():
    assert _create_line_range(None) == "unknown"

def test_create_line_range_integers():
    assert _create_line_range(0) == "0"
    assert _create_line_range(1) == "1"
    assert _create_line_range(42) == "42"
