import pytest

from ouroboros.backends import CLIBackendError, CLIClient

def test_invoke_retries_missing_binary_then_raises_retryable(monkeypatch):
    calls = []

    def fake_run_claude(*args, **kwargs):
        calls.append(1)
        raise FileNotFoundError("[Errno 2] No such file or directory: '/no/such/claude'")

    monkeypatch.setattr("ouroboros.backends._run_claude", fake_run_claude)
    monkeypatch.setattr("ouroboros.backends.time.sleep", lambda *a, **k: None)

    client = CLIClient("claude", binary="/no/such/claude")

    with pytest.raises(CLIBackendError) as exc:
        client._invoke("sys", "user", False)

    assert exc.value.retryable is True
    assert len(calls) == 3

def test_invoke_propagates_non_retryable_cli_error_immediately(monkeypatch):
    calls = []

    def fake_run_claude(*args, **kwargs):
        calls.append(1)
        raise CLIBackendError("fatal", retryable=False)

    monkeypatch.setattr("ouroboros.backends._run_claude", fake_run_claude)

    client = CLIClient("claude", binary="/no/such/claude")

    with pytest.raises(CLIBackendError) as exc:
        client._invoke("sys", "user", False)

    assert str(exc.value) == "fatal"
    assert exc.value.retryable is False
    assert len(calls) == 1
