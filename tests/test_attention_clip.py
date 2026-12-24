from src.ouroboros.attention import _clip

def test_clip_shorter_than_limit_returns_unchanged():
    assert _clip("short", 10) == "short"

def test_clip_longer_than_limit_clips_to_limit():
    result = _clip("hello world", 5)
    assert len(result) <= 5

def test_clip_exact_limit_returns_unchanged():
    assert _clip("exact", 5) == "exact"

def test_clip_empty_string_returns_empty():
    assert _clip("", 5) == ""

def test_clip_non_string_converted_to_string():
    result = _clip(12345, 3)
    assert len(result) <= 3
    assert result.startswith("12")
