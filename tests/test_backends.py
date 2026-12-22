"""Tests for the local CLI agent backends (claude/codex)."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from ouroboros import backends


# --------------------------------------------------------------------------- #
# Binary resolution + backend predicates
# --------------------------------------------------------------------------- #

def test_is_cli_backend():
    assert backends.is_cli_backend("claude")
    assert backends.is_cli_backend("codex")
    assert backends.is_cli_backend("agy")
    assert not backends.is_cli_backend("openai")
    assert not backends.is_cli_backend(None)


def test_parse_agy_output():
    assert backends.parse_agy_output("  OK done\n") == "OK done"
    assert backends.parse_agy_output('```json\n{"a":1}\n```') == '```json\n{"a":1}\n```'


def test_cliclient_agy_invoke(monkeypatch):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/" + name)
    captured = {}

    def fake_run(binary, prompt, *, model=None, timeout=600):
        captured["binary"] = binary
        return "agy-reply", None

    monkeypatch.setattr(backends, "_run_agy", fake_run)
    client = backends.CLIClient("agy")
    resp = client.chat.completions.create(messages=[{"role": "user", "content": "hi"}])
    assert resp.choices[0].message.content == "agy-reply"
    assert resp.usage is None  # agy does not report tokens
    assert captured["binary"] == "/usr/bin/agy"


def test_resolve_binary_falls_back_to_known_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(backends.shutil, "which", lambda name: None)
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setattr(backends, "_EXTRA_BIN_DIRS", (str(tmp_path),))
    assert backends.resolve_binary("claude") == str(fake)


def test_resolve_binary_missing(monkeypatch):
    monkeypatch.setattr(backends.shutil, "which", lambda name: None)
    monkeypatch.setattr(backends, "_EXTRA_BIN_DIRS", ())
    assert backends.resolve_binary("claude") is None


# --------------------------------------------------------------------------- #
# Output parsing
# --------------------------------------------------------------------------- #

def test_parse_claude_output_success():
    stdout = json.dumps({
        "is_error": False,
        "result": "hello",
        "usage": {"input_tokens": 12, "output_tokens": 3},
    })
    text, usage = backends.parse_claude_output(stdout)
    assert text == "hello"
    assert usage == {"prompt_tokens": 12, "completion_tokens": 3}


def test_parse_claude_output_error_raises():
    stdout = json.dumps({"is_error": True, "result": "boom"})
    with pytest.raises(RuntimeError):
        backends.parse_claude_output(stdout)

def test_parse_claude_output_is_error_raises_clibackenderror():
    """claude output with is_error=true must raise CLIBackendError so _invoke can retry it."""
    stdout = json.dumps({"is_error": True, "result": "boom"})
    with pytest.raises(backends.CLIBackendError):
        backends.parse_claude_output(stdout)


def test_parse_claude_output_empty_or_malformed_raises_clibackenderror():
    """Empty or invalid JSON from claude should raise CLIBackendError, not JSONDecodeError."""
    with pytest.raises(backends.CLIBackendError):
        backends.parse_claude_output("")
    
    with pytest.raises(backends.CLIBackendError):
        backends.parse_claude_output("not json")
    
    with pytest.raises(backends.CLIBackendError):
        backends.parse_claude_output("{invalid json")


def test_parse_codex_output_extracts_final_answer():
    stdout = (
        "OpenAI Codex v0.1\n--------\nuser\nhi\ncodex\nOK done\ntokens used\n7,284\n"
    )
    assert backends.parse_codex_output(stdout) == "OK done"


def test_parse_codex_output_fallback_when_no_marker():
    assert backends.parse_codex_output("just text") == "just text"


def test_parse_codex_output_fallbacks_to_previous_marker():
    # Multiple codex markers; last one has empty content before 'tokens used'
    stdout = (
        "OpenAI Codex v0.1\n"
        "--------\n"
        "user\nhi\n"
        "codex\nFirst answer\n"
        "tokens used\n7,284\n"
        "codex\n"
        "\n"
        "tokens used\n8,123\n"
    )
    # Should fall back to the previous non-empty marker's content
    assert backends.parse_codex_output(stdout) == "First answer"


def test_parse_codex_output_multiple_empty_markers_falls_back_to_raw():
    # All markers have empty content; should return raw stdout
    stdout = (
        "OpenAI Codex v0.1\n"
        "--------\n"
        "codex\n"
        "tokens used\n1,000\n"
        "codex\n"
        "tokens used\n2,000\n"
    )
    assert backends.parse_codex_output(stdout) == stdout.strip()


# --------------------------------------------------------------------------- #
# CLIClient duck-typing (no real subprocess)
# --------------------------------------------------------------------------- #

@pytest.fixture
def fake_claude(monkeypatch):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/" + name)

    def fake_invoke(self, system, user, want_json):
        return f"S={system}|U={user}|J={want_json}", {"prompt_tokens": 5, "completion_tokens": 2}

    monkeypatch.setattr(backends.CLIClient, "_invoke", fake_invoke)
    return backends.CLIClient("claude")


def test_cliclient_chat_completions(fake_claude):
    resp = fake_claude.chat.completions.create(
        messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ],
        response_format={"type": "json_object"},
    )
    msg = resp.choices[0].message
    assert "S=sys" in msg.content and "U=usr" in msg.content and "J=True" in msg.content
    assert msg.tool_calls is None
    assert resp.usage.prompt_tokens == 5
    assert resp.usage.completion_tokens == 2


def test_cliclient_messages_interface(fake_claude):
    resp = fake_claude.messages.create(
        system="sys",
        messages=[{"role": "user", "content": "usr"}],
    )
    assert "S=sys" in resp.content[0].text
    assert resp.usage.input_tokens == 5
    assert resp.usage.output_tokens == 2


def test_cliclient_unknown_backend_rejected(monkeypatch):
    with pytest.raises(ValueError):
        backends.CLIClient("not-a-backend")


# --------------------------------------------------------------------------- #
# make_backend_client routing + fallback
# --------------------------------------------------------------------------- #

def test_make_backend_client_passthrough_for_openai():
    sentinel = object()
    assert backends.make_backend_client("openai", openai_client=sentinel) is sentinel


def test_make_backend_client_falls_back_when_missing(monkeypatch):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: None)
    sentinel = object()
    assert backends.make_backend_client("claude", openai_client=sentinel) is sentinel


def test_make_backend_client_returns_cliclient(monkeypatch):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/claude")
    sentinel = object()
    client = backends.make_backend_client("claude", openai_client=sentinel)
    assert isinstance(client, backends.CLIClient)


# --------------------------------------------------------------------------- #
# Agent mode -- real temp git repo, mocked CLI run
# --------------------------------------------------------------------------- #

def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t.t")
    _git(repo, "config", "user.name", "t")
    src = repo / "src"
    src.mkdir()
    (src / "mod.py").write_text("x = 1\n")
    # A pre-existing untracked file that must survive the reset.
    (repo / "untracked.txt").write_text("keep me\n")
    _git(repo, "add", "src/mod.py")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


class _Task:
    task_type = "fix_bug"
    description = "bump x"


class _Cfg:
    max_changed_files_per_pr = 3
    max_lines_changed_per_pr = 200
    allowed_modification_paths = ("src/",)
    forbidden_modification_paths = ("config.py",)


def test_agent_generate_changes_captures_diff_and_resets(monkeypatch, git_repo):
    def fake_run_claude(binary, prompt, *, model=None, cwd=None, edit=False, timeout=600):
        # Simulate the agent editing a tracked file and creating a new one.
        (Path(cwd) / "src" / "mod.py").write_text("x = 2\n")
        (Path(cwd) / "src" / "new.py").write_text("y = 9\n")
        return "done", {"prompt_tokens": 10, "completion_tokens": 4}

    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(backends, "_run_claude", fake_run_claude)

    changes, usage = backends.agent_generate_changes(
        _Task(), "the plan", git_repo, _Cfg(), "claude",
    )

    assert usage == {"prompt_tokens": 10, "completion_tokens": 4}
    by_path = {c.file_path: c for c in changes}
    assert by_path["src/mod.py"].original_content == "x = 1\n"
    assert by_path["src/mod.py"].new_content == "x = 2\n"
    assert by_path["src/new.py"].original_content == ""
    assert by_path["src/new.py"].new_content == "y = 9\n"

    # Tree is reset: tracked file restored, agent-created file removed,
    # pre-existing untracked file preserved.
    assert (git_repo / "src" / "mod.py").read_text() == "x = 1\n"
    assert not (git_repo / "src" / "new.py").exists()
    assert (git_repo / "untracked.txt").read_text() == "keep me\n"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("R  old.py -> new.py", "new.py"),
        ('R  "old name.py" -> "new name.py"', "new name.py"),
        (r' M "src/space \"quote\" \\ \303\251.py"', 'src/space "quote" \\ \u00e9.py'),
        ('R  "old -> name.py" -> "new -> name.py"', "new -> name.py"),
    ],
)
def test_git_porcelain_target_path_extracts_rename_destination(line, expected):
    assert backends._git_porcelain_target_path(line) == expected


def test_untracked_files_decodes_git_quoted_paths(monkeypatch, tmp_path):
    rel_path = "src/newline\n\u00e9.py"

    def fake_git(repo, *args, timeout=30):
        assert args == ("ls-files", "--others", "--exclude-standard")
        return subprocess.CompletedProcess(args, 0, stdout=r'"src/newline\n\303\251.py"' + "\n", stderr="")

    monkeypatch.setattr(backends, "_git", fake_git)

    assert backends._untracked_files(tmp_path) == {rel_path}


def test_collect_changes_decodes_quoted_porcelain_paths(monkeypatch, tmp_path):
    rel_path = 'src/space "quote" \\ \u00e9.py'
    target = tmp_path / rel_path
    target.parent.mkdir()
    target.write_text("new\n", encoding="utf-8")
    porcelain_path = r'"src/space \"quote\" \\ \303\251.py"'

    def fake_git(repo, *args, timeout=30):
        if args == ("status", "--porcelain"):
            return subprocess.CompletedProcess(args, 0, stdout=f" M {porcelain_path}\n", stderr="")
        if args == ("show", f"HEAD:{rel_path}"):
            return subprocess.CompletedProcess(args, 0, stdout="old\n", stderr="")
        raise AssertionError(args)

    monkeypatch.setattr(backends, "_git", fake_git)

    changes = backends._collect_changes(tmp_path, set(), SimpleNamespace)

    assert len(changes) == 1
    assert changes[0].file_path == rel_path
    assert changes[0].original_content == "old\n"
    assert changes[0].new_content == "new\n"


def test_commit_auto_state_decodes_quoted_porcelain_paths(monkeypatch):
    from ouroboros import git_ops

    calls = []
    rel_path = 'docs/wiki/state "note" \u00e9.md'
    porcelain_path = r'"docs/wiki/state \"note\" \303\251.md"'

    def fake_git(repo, *args, **kwargs):
        calls.append(args)
        if args == ("status", "--porcelain"):
            return subprocess.CompletedProcess(args, 0, stdout=f" M {porcelain_path}\n", stderr="")
        if args == ("diff", "--cached", "--name-only"):
            return subprocess.CompletedProcess(args, 0, stdout=f"{rel_path}\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_ops, "_git", fake_git)
    monkeypatch.setattr(git_ops, "current_branch", lambda repo: "main")

    assert git_ops.commit_auto_state(Path("/tmp/repo")) is True
    assert calls[1] == ("add", rel_path)


def test_agent_generate_changes_no_changes_returns_none(monkeypatch, git_repo):
    def fake_run_claude(binary, prompt, *, model=None, cwd=None, edit=False, timeout=600):
        return "did nothing", {"prompt_tokens": 1, "completion_tokens": 1}

    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(backends, "_run_claude", fake_run_claude)

    changes, usage = backends.agent_generate_changes(
        _Task(), "plan", git_repo, _Cfg(), "claude",
    )
    assert changes is None
    assert usage == {"prompt_tokens": 1, "completion_tokens": 1}


def test_agent_generate_changes_resets_on_crash(monkeypatch, git_repo):
    def fake_run_claude(binary, prompt, *, model=None, cwd=None, edit=False, timeout=600):
        (Path(cwd) / "src" / "mod.py").write_text("corrupted\n")
        raise RuntimeError("agent died mid-edit")

    monkeypatch.setattr(backends, "resolve_binary", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(backends, "_run_claude", fake_run_claude)

    changes, usage = backends.agent_generate_changes(
        _Task(), "plan", git_repo, _Cfg(), "claude",
    )
    assert changes is None
    # Partial edit was rolled back.
    assert (git_repo / "src" / "mod.py").read_text() == "x = 1\n"


def test_agent_generate_changes_missing_binary(monkeypatch, git_repo):
    monkeypatch.setattr(backends, "resolve_binary", lambda name: None)
    changes, usage = backends.agent_generate_changes(
        _Task(), "plan", git_repo, _Cfg(), "claude",
    )
    assert changes is None and usage is None
