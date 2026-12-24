"""Tests that _run_agy never leaks its temporary agy log file."""

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from ouroboros.backends import _run_agy, CLIBackendError

def _fake_agy_binary(tmp_path: Path, *, script: str) -> Path:
    binary = tmp_path / "agy"
    binary.write_text(script)
    binary.chmod(0o755)
    return binary

def _capture_mkstemp_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect tempfile.mkstemp into tmp_path and return the list of created paths."""
    created: list[str] = []
    real = tempfile.mkstemp

    def fake(prefix="", suffix="", dir=None, **kwargs):
        fd, path = real(prefix=prefix, suffix=suffix, dir=str(tmp_path), **kwargs)
        created.append(path)
        return fd, path

    monkeypatch.setattr(tempfile, "mkstemp", fake)
    return created

def test_agy_log_deleted_on_nonzero_exit(tmp_path, monkeypatch):
    created = _capture_mkstemp_paths(tmp_path, monkeypatch)
    binary = _fake_agy_binary(
        tmp_path, script="#!/bin/sh\necho failure >&2\nexit 1\n"
    )
    with pytest.raises(CLIBackendError):
        _run_agy(str(binary), "prompt", cwd=str(tmp_path), timeout=10)

    for path in created:
        assert not os.path.exists(path), f"leaked agy log file: {path}"

def test_agy_log_deleted_on_timeout(tmp_path, monkeypatch):
    created = _capture_mkstemp_paths(tmp_path, monkeypatch)
    binary = _fake_agy_binary(
        tmp_path, script="#!/bin/sh\nsleep 30\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        _run_agy(str(binary), "prompt", cwd=str(tmp_path), timeout=1)

    for path in created:
        assert not os.path.exists(path), f"leaked agy log file: {path}"
