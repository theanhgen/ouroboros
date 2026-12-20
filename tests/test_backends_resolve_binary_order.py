"""resolve_binary must honor its documented order: PATH first, install dirs second."""
import os
import sys

import pytest

from ouroboros import backends

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="relies on POSIX exec-bit semantics"
)

_BINARY = "ouroboros-test-cli"

def _make_executable(directory, name=_BINARY):
    path = directory / name
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    os.chmod(path, 0o755)
    return str(path)

def test_path_takes_priority_over_local_bin(tmp_path, monkeypatch):
    """Case 1: binary on PATH AND in ~/.local/bin -> the PATH one wins."""
    path_dir = tmp_path / "path-bin"
    local_dir = tmp_path / "local-bin"
    path_dir.mkdir()
    local_dir.mkdir()
    on_path = _make_executable(path_dir)
    _make_executable(local_dir)

    monkeypatch.setenv("PATH", str(path_dir))
    monkeypatch.setattr(backends, "_EXTRA_BIN_DIRS", (str(local_dir),))

    assert backends.resolve_binary(_BINARY) == on_path

def test_local_bin_fallback_when_not_on_path(tmp_path, monkeypatch):
    """Case 2: binary only in ~/.local/bin -> still found there."""
    local_dir = tmp_path / "local-bin"
    empty_path_dir = tmp_path / "empty-path"
    local_dir.mkdir()
    empty_path_dir.mkdir()
    in_local = _make_executable(local_dir)

    monkeypatch.setenv("PATH", str(empty_path_dir))
    monkeypatch.setattr(backends, "_EXTRA_BIN_DIRS", (str(local_dir),))

    assert backends.resolve_binary(_BINARY) == in_local
