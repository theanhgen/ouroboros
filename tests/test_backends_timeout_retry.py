"""Regression test: TimeoutExpired from a CLI backend is retried instead of re-raised."""

import subprocess

from ouroboros.backends import CLIClient

def test_invoke_retries_timeout_expired(monkeypatch):
    calls = []

    def fake_run_claude(binary, prompt, *, model=None, cwd=None, edit=False, timeout=600):
        calls.append((binary, prompt))
        if len(calls) == 1:
            raise subprocess.TimeoutExpired("claude", timeout)
        return "ok", None

    monkeypatch.setattr("ouroboros.backends._run_claude", fake_run_claude)

    client = CLIClient("claude", binary="/fake/claude")
    text, usage = client._invoke("system prompt", "user prompt", False)

    assert text == "ok"
    assert usage is None
    assert len(calls) == 2
