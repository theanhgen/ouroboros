"""Deterministic unit tests for ouroboros.llm._suggested_slug.

No source changes are required; these tests only exercise the pure helper
function.
"""

import pytest

from ouroboros.llm import _suggested_slug

def test_no_404_returns_none():
    assert _suggested_slug("page not found") is None

def test_404_without_slug_hint_returns_none():
    assert _suggested_slug("Error 404: Not Found") is None

def test_404_with_slug_hint_returns_slug():
    assert _suggested_slug("404 use this slug instead: my-page") == "my-page"

def test_slug_with_allowed_characters():
    slug = "a.b_c/d:e-f-123"
    assert _suggested_slug(f"404 use this slug instead: {slug}") == slug

def test_slug_hint_without_404_returns_none():
    assert _suggested_slug("use this slug instead: my-page") is None
