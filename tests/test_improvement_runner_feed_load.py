"""Tests for _load_feed_context_state graceful degradation."""

from __future__ import annotations

import json
import os

import pytest

from ouroboros.improvement_runner import _load_feed_context_state

def _feed_state_path(home: str) -> str:
    return os.path.join(home, ".config", "moltbook", "state.json")

def test_load_feed_context_state_missing_file_returns_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert _load_feed_context_state() == {}

def test_load_feed_context_state_corrupted_file_returns_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = _feed_state_path(str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{not valid json!!!")

    # Current code raises json.JSONDecodeError here; fixed code must return {}.
    assert _load_feed_context_state() == {}

def test_load_feed_context_state_valid_file_returns_content(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = _feed_state_path(str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {"last_feed": "2026-01-01", "counter": 42}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f)

    assert _load_feed_context_state() == payload
