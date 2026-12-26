"""A CLI backend that cannot answer must say why, and must not be asked twice.

On 2026-09-11 agy's quota was exhausted for hours. agy knew within a second but
retried silently until its print timeout, printed nothing, and each identify
cycle reported "Failed to parse LLM response: Expecting value: line 1 column 1
(char 0)" -- after two full timeouts, because the plain-JSON fallback ran the
same CLI again.
"""

import os
import stat
import subprocess
import sys
import time

import pytest

from ouroboros import backends, llm, retry

QUOTA_LINE = (
    "I0911 17:05:53.703564     365 run.go:387] Run: attempt 1 failed (RESOURCE_EXHAUSTED "
    "(code 429): Individual quota reached. Please upgrade your subscription to increase your "
    "limits. Resets in {reset}.), retrying in 4s\n"
)


def _fake_agy(tmp_path, *, reset=None, stdout="", sleep=0.0, exit_code=0):
    """An executable that behaves like agy: writes its log, maybe waits, maybe answers."""
    script = tmp_path / "agy"
    log_line = QUOTA_LINE.format(reset=reset) if reset else "I0911 run.go:1] Print mode: starting\n"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys, time\n"
        "args = sys.argv[1:]\n"
        "with open(args[args.index('--log-file') + 1], 'a') as fh:\n"
        f"    fh.write({log_line!r})\n"
        f"time.sleep({sleep})\n"
        f"sys.stdout.write({stdout!r})\n"
        f"sys.exit({exit_code})\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.fixture
def fast_poll(monkeypatch):
    monkeypatch.setattr(backends, "_QUOTA_POLL_SECONDS", 0.05)


# -- _run_agy ------------------------------------------------------------------

def test_a_quota_that_outlasts_the_deadline_fails_fast(tmp_path, fast_poll):
    agy = _fake_agy(tmp_path, reset="54m30s", sleep=30)
    started = time.monotonic()
    with pytest.raises(backends.CLIBackendError, match="agy quota exhausted: Individual quota reached"):
        backends._run_agy(agy, "hi", timeout=20)
    assert time.monotonic() - started < 10  # not the 20s deadline, let alone agy's 30s


def test_a_quota_that_resets_before_the_deadline_is_waited_out(tmp_path, fast_poll):
    agy = _fake_agy(tmp_path, reset="1s", stdout="OK", sleep=0.5)
    assert backends._run_agy(agy, "hi", timeout=20) == ("OK", None)


def test_nothing_printed_after_a_quota_error_names_the_quota(tmp_path, fast_poll):
    # An expired --print-timeout looks like this: exit 0, empty stdout.
    agy = _fake_agy(tmp_path, reset="1s")
    with pytest.raises(backends.CLIBackendError, match="quota exhausted"):
        backends._run_agy(agy, "hi", timeout=20)


def test_a_reset_near_the_deadline_is_not_killed_as_time_passes(tmp_path, fast_poll):
    """The logged interval is measured when agy wrote the line, not when we read it.

    Comparing that fixed interval against a shrinking deadline killed a call whose
    reset was in fact closer than the deadline: at t=1s of a 12s call, a "Resets in
    11s" line looks later than the 11s remaining, though only 10s of it are left.
    """
    agy = _fake_agy(tmp_path, reset="11s", stdout="OK", sleep=3)
    assert backends._run_agy(agy, "hi", timeout=12) == ("OK", None)


def test_a_non_zero_exit_is_a_backend_error(tmp_path, fast_poll):
    agy = _fake_agy(tmp_path, exit_code=1)
    with pytest.raises(backends.CLIBackendError, match="agy exited 1"):
        backends._run_agy(agy, "hi", timeout=20)


def test_a_timeout_does_not_wait_for_the_clis_own_children(tmp_path):
    """Killing agy alone leaves its children holding the output pipe, and the call
    waits for them: a 1 s timeout in test_backends_agy_log_cleanup took 30 s."""
    agy = tmp_path / "agy"
    agy.write_text("#!/bin/sh\nsleep 6\necho done\n", encoding="utf-8")
    agy.chmod(0o755)
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        backends._run_agy(str(agy), "hi", timeout=1)
    assert time.monotonic() - started < 4


def test_empty_reply_is_retryable():
    """Empty reply CLIBackendError should be marked retryable."""
    exc = backends.CLIBackendError("agy exited 0 but printed nothing", retryable=True)
    assert exc.retryable is True
    assert retry.is_retryable(exc) is True


def test_quota_exhausted_is_not_retryable():
    """Quota exhausted CLIBackendError should NOT be retryable."""
    exc = backends.CLIBackendError("agy quota exhausted: Individual quota reached")
    assert exc.retryable is False
    assert retry.is_retryable(exc) is False


def test_nonzero_exit_is_not_retryable():
    """Non-zero exit CLIBackendError should NOT be retryable."""
    exc = backends.CLIBackendError("agy exited 1: boom")
    assert exc.retryable is False
    assert retry.is_retryable(exc) is False


def test_timeout_is_not_retryable():
    """Timeout CLIBackendError should NOT be retryable."""
    exc = backends.CLIBackendError("agy timed out after 600s")
    assert exc.retryable is False
    assert retry.is_retryable(exc) is False


def test_retry_decorator_retries_on_empty_reply(monkeypatch):
    """The retry decorator should retry on empty-reply CLIBackendError."""
    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 3:
            raise backends.CLIBackendError("claude exited 0 but printed nothing", retryable=True)
        return "success"

    @retry.retry_with_backoff(max_attempts=4)
    def wrapped():
        return flaky()

    result = wrapped()
    assert result == "success"
    assert len(attempts) == 3


def test_a_successful_call_leaves_no_log_behind(tmp_path, fast_poll, monkeypatch):
    made = []
    real_mkstemp = backends.tempfile.mkstemp

    def spy(*args, **kwargs):
        fd, path = real_mkstemp(*args, **kwargs)
        made.append(path)
        return fd, path

    monkeypatch.setattr(backends.tempfile, "mkstemp", spy)
    agy = _fake_agy(tmp_path, stdout="reply")
    assert backends._run_agy(agy, "hi", timeout=20) == ("reply", None)
    assert made and not os.path.exists(made[0])


# -- CLIClient -----------------------------------------------------------------

def test_an_empty_reply_is_a_backend_error_not_a_parse_error(monkeypatch):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(backends, "_run_agy", lambda binary, prompt, *, model=None, timeout=600: ("", None))
    with pytest.raises(backends.CLIBackendError, match="printed nothing"):
        backends.CLIClient("agy").chat.completions.create(messages=[{"role": "user", "content": "hi"}])


def test_a_cli_timeout_is_a_backend_error(monkeypatch):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/" + name)

    def hang(binary, prompt, *, model=None, timeout=600):
        raise subprocess.TimeoutExpired(binary, timeout)

    monkeypatch.setattr(backends, "_run_agy", hang)
    with pytest.raises(backends.CLIBackendError, match="timed out"):
        backends.CLIClient("agy").chat.completions.create(messages=[{"role": "user", "content": "hi"}])


# -- identify_improvements -----------------------------------------------------

def _client(create):
    completions = type("Completions", (), {"create": staticmethod(create)})()
    chat = type("Chat", (), {})()
    chat.completions = completions
    client = type("Client", (), {})()
    client.chat = chat
    return client


def test_identify_does_not_rerun_a_backend_that_could_not_answer(monkeypatch):
    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)
    attempts = []

    def create(**kwargs):
        attempts.append(kwargs)
        raise backends.CLIBackendError("agy quota exhausted: Individual quota reached.")

    result, err = llm.identify_improvements(_client(create), "summary", "tests", "history", model="gpt-test")

    assert result is None
    assert err == "agy quota exhausted: Individual quota reached."
    assert len(attempts) == 1


def test_identify_reports_why_the_fallback_call_failed(monkeypatch):
    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)

    def create(**kwargs):
        if "tools" in kwargs:
            raise ValueError("this model does not support tools")
        raise backends.CLIBackendError("agy exited 1: boom")

    result, err = llm.identify_improvements(_client(create), "summary", "tests", "history", model="gpt-test")

    assert result is None
    assert "agy exited 1: boom" in err
    assert "Expecting value" not in err


def test_cli_client_retries_on_empty_reply(monkeypatch):
    """CLIClient._invoke should retry up to 3 times on empty reply."""
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)  # speed up test
    
    attempts = []
    
    def flaky_agy(binary, prompt, *, model=None, timeout=600):
        attempts.append(1)
        if len(attempts) < 3:
            return "", None  # empty stdout
        return "success", None
    
    monkeypatch.setattr(backends, "_run_agy", flaky_agy)
    
    client = backends.CLIClient("agy")
    text, usage = client._invoke("system", "user", False)
    
    assert text == "success"
    assert len(attempts) == 3


@pytest.mark.parametrize("returncode, calls, message", [
    (0, 3, "claude exited 0 but printed nothing"),
    (1, 1, "claude exited 1: boom"),
])
def test_claude_printing_nothing_is_retried_but_a_failed_exit_is_not(monkeypatch, returncode, calls, message):
    seen = []
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(backends.time, "sleep", lambda _d: None)
    monkeypatch.setattr(backends.subprocess, "run", lambda cmd, **k: seen.append(cmd) or
                        subprocess.CompletedProcess(cmd, returncode, "", "boom"))
    with pytest.raises(backends.CLIBackendError, match=message):
        backends.CLIClient("claude")._invoke("system", "user", False)
    assert len(seen) == calls
