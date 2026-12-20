import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from ouroboros.memory import _informative

def test_informative_false_empty_string():
    assert _informative('') is False

def test_informative_false_whitespace_only_string():
    assert _informative('   ') is False

def test_informative_false_common_stopwords():
    for word in ('the', 'and', 'or', 'in', 'on'):
        assert _informative(word) is False

def test_informative_true_content_words():
    for word in ('python', 'function', 'class'):
        assert _informative(word) is True

def test_informative_case_insensitive_stopwords():
    assert _informative('The') is False
    assert _informative('AND') is False
    assert _informative('Or') is False

def test_informative_case_insensitive_content_words():
    assert _informative('Python') is True
    assert _informative('FUNCTION') is True
    assert _informative('Class') is True
