"""Local CLI agent backends (claude, codex) as alternatives to the OpenAI API.

Two integration modes:

  1. Completion shim -- ``CLIClient`` duck-types the OpenAI/Anthropic client
     surface that ``llm.py`` already uses (``.chat.completions.create`` and
     ``.messages.create``), so existing call sites (review, identify, social)
     work unchanged. The CLI is run in non-interactive "print" mode and its
     stdout is mapped back into a response object.

  2. Agent mode -- ``agent_generate_changes`` lets the CLI edit the working
     tree directly, then converts the resulting diff into ``CodeChange``
     objects and resets the tree. The caller's existing validate/apply/test/
     revert pipeline re-applies and gates those changes unchanged, so the
     safety caps and forbidden-path checks still apply to the agent's diff.

Notes:
  * The systemd service PATH does NOT include ``~/.local/bin`` or
    ``~/.npm-global/bin`` where these CLIs live, so binaries are resolved by
    absolute path -- never rely on PATH.
  * Both CLIs authenticate from the invoking user's home (``~/.claude`` /
    ``~/.codex``); the service runs as the same user so auth carries over.
  * codex routes to OpenAI under the hood and its stdout is human-decorated;
    it is supported but ``claude`` is the recommended default.
"""

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from .git_ops import (
    _AUTO_STATE_FILES,
    _decode_git_path,
    _git_porcelain_changes,
    _git_porcelain_target_path,
)

log = logging.getLogger(__name__)

CLI_BACKENDS = ("claude", "codex", "agy")

# Known install locations that are absent from the systemd service PATH.
_EXTRA_BIN_DIRS = (
    os.path.expanduser("~/.local/bin"),
    os.path.expanduser("~/.npm-global/bin"),
)

_DEFAULT_TIMEOUT = 600
# Free gateway models are slow, and a codex edit run is many turns of them:
# on the Pi two real tasks each ran out the 600s default mid-edit.
_GATEWAY_AGENT_TIMEOUT = 1800


class CLIBackendError(RuntimeError):
    """The CLI produced no usable reply: it exited non-zero, ran out of quota,
    timed out, or printed nothing.

    Asking the same CLI again in a different shape cannot fix any of these,
    which is what separates this from a reply that merely failed to parse.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


# agy retries RESOURCE_EXHAUSTED on its own, with backoff, until
# --print-timeout, and says so only in its log. On 2026-09-11 the account's
# quota was gone for hours: every identify call knew within a second
# ("Individual quota reached ... Resets in 1h4m22s") yet sat out the whole
# timeout and printed nothing, which surfaced as "Failed to parse LLM response:
# Expecting value: line 1 column 1 (char 0)". So _run_agy points agy's log at a
# file it owns and watches it: once the reset is further off than the
# deadline, waiting cannot succeed.
_QUOTA_POLL_SECONDS = 2.0
_QUOTA_MESSAGE = re.compile(r"RESOURCE_EXHAUSTED \(code \d+\): (.*?)\), retrying")
_QUOTA_RESET = re.compile(r"Resets in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?")


def _agy_quota_error(log_path: str) -> Optional[Tuple[str, Optional[float]]]:
    """Return (message, seconds until reset) for the last quota error agy logged."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            hits = [line for line in fh if "RESOURCE_EXHAUSTED" in line and "quota" in line.lower()]
    except OSError:
        return None
    if not hits:
        return None
    line = hits[-1]
    found = _QUOTA_MESSAGE.search(line)
    reset = _QUOTA_RESET.search(line)
    seconds = None
    if reset and any(reset.groups()):
        hours, minutes, secs = reset.groups()
        seconds = int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(secs or 0)
    return (found.group(1) if found else line.strip()), seconds


def resolve_binary(name: str) -> Optional[str]:
    """Return the absolute path to a CLI binary, or None if not found.

    Checks PATH first, then known install dirs that the systemd service PATH
    omits.
    """
    # PATH is the documented first choice: an explicit install there (e.g.
    # /usr/local/bin/codex) wins over whatever sits in ~/.local/bin.
    found = shutil.which(name)
    if found:
        return found
    # The systemd service PATH omits the user-level install dirs, so fall
    # back to those by absolute path.
    for d in _EXTRA_BIN_DIRS:
        cand = os.path.join(d, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def is_cli_backend(backend: Optional[str]) -> bool:
    """Return True if ``backend`` names a supported local CLI agent."""
    return backend in CLI_BACKENDS


def cli_available(backend: str) -> bool:
    """Return True if the backend is a CLI agent whose binary is installed."""
    return is_cli_backend(backend) and resolve_binary(backend) is not None


# --------------------------------------------------------------------------- #
# Prompt + output handling
# --------------------------------------------------------------------------- #

def _messages_to_prompt(system_prompt: str, user_prompt: str, want_json: bool) -> str:
    parts = []
    if system_prompt:
        parts.append(system_prompt)
    if user_prompt:
        parts.append(user_prompt)
    if want_json:
        parts.append("Respond with ONLY valid JSON. No markdown fences, no prose.")
    return "\n\n".join(p for p in parts if p)


def parse_claude_output(stdout: str) -> Tuple[str, Optional[Dict[str, int]]]:
    """Parse ``claude --output-format json`` stdout into (text, usage)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise CLIBackendError(f"claude produced invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise CLIBackendError(f"claude produced non-dict JSON: {type(data).__name__}")
    if data.get("is_error"):
        raise CLIBackendError(f"claude reported error: {str(data.get('result', ''))[:300]}")
    text = data.get("result", "") or ""
    usage = None
    u = data.get("usage") or {}
    if u:
        usage = {
            "prompt_tokens": int(u.get("input_tokens", 0) or 0),
            "completion_tokens": int(u.get("output_tokens", 0) or 0),
        }
    return text, usage


def parse_agy_output(stdout: str) -> str:
    """Extract the response from ``agy --print`` stdout.

    agy prints the model's reply as plain text in print mode (no JSON envelope,
    no decorated transcript), so we just trim it. Callers that need JSON do
    brace-extraction on the result, which tolerates any stray prose/fences.
    """
    return stdout.strip()


def parse_codex_output(stdout: str) -> str:
    """Best-effort extraction of the final answer from ``codex exec`` stdout.

    codex prints a human-decorated transcript; the final assistant message
    follows the last bare ``codex`` marker line and precedes the ``tokens
    used`` footer. This heuristic is intentionally forgiving and falls back to
    the raw stdout when the markers are absent.

    If the last marker has empty content, we iterate backwards through earlier
    markers and return the first non-empty message.
    """
    lines = stdout.splitlines()
    markers = [i for i, line in enumerate(lines) if line.strip() == "codex"]
    if not markers:
        return stdout.strip()

    # Iterate backwards through markers to find the first non-empty message
    for marker_idx in reversed(markers):
        collected = []
        for line in lines[marker_idx + 1:]:
            if line.strip().lower().startswith("tokens used"):
                break
            collected.append(line)
        result = "\n".join(collected).strip()
        if result:
            return result

    # All markers had empty content; fall back to raw stdout
    return stdout.strip()


def _run_claude(
    binary: str,
    prompt: str,
    *,
    model: Optional[str] = None,
    cwd: Optional[str] = None,
    edit: bool = False,
    timeout: int = _DEFAULT_TIMEOUT,
) -> Tuple[str, Optional[Dict[str, int]]]:
    cmd = [binary, "-p", prompt, "--output-format", "json"]
    if model and str(model).startswith("claude"):
        cmd += ["--model", model]
    if edit:
        cmd += ["--permission-mode", "acceptEdits"]
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise CLIBackendError(f"claude exited {proc.returncode}: {proc.stderr[:500]}")
    if not proc.stdout.strip():
        # Parsed, this was "invalid JSON" and final; codex and agy retry it.
        raise CLIBackendError("claude exited 0 but printed nothing", retryable=True)
    return parse_claude_output(proc.stdout)


def _private_codex_home(base_url: str) -> str:
    """Write a throwaway CODEX_HOME whose only provider is the gateway.

    Mode 0700/0600 under ~/.cache (codex refuses helper binaries under /tmp).
    Having no ChatGPT auth there also means codex cannot quietly fall back to
    the account this exists to keep the loop off.
    """
    from .llm import load_llm_api_key  # local import avoids a cycle

    root = Path(os.path.expanduser("~/.cache"))
    root.mkdir(parents=True, exist_ok=True)
    home = tempfile.mkdtemp(prefix="ouroboros-codex-", dir=str(root))
    os.chmod(home, 0o700)
    config = (
        'model_provider = "ouroboros"\n'
        "[model_providers.ouroboros]\n"
        'name = "ouroboros"\n'
        f"base_url = {json.dumps(base_url)}\n"
        'wire_api = "responses"\n'
        f"experimental_bearer_token = {json.dumps(load_llm_api_key())}\n"
    )
    fd = os.open(os.path.join(home, "config.toml"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(config)
    return home


def _run_codex(
    binary: str,
    prompt: str,
    *,
    model: Optional[str] = None,
    cwd: Optional[str] = None,
    edit: bool = False,
    timeout: int = _DEFAULT_TIMEOUT,
    base_url: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
) -> Tuple[str, Optional[Dict[str, int]]]:
    cmd = [binary, "exec"]
    env = None
    if edit:
        # `codex exec` is read-only by default; allow it to edit the working tree.
        cmd += ["--sandbox", "workspace-write"]
    codex_home = None
    if base_url:
        # Run codex against an OpenAI-compatible gateway (OpenRouter) instead
        # of the ChatGPT account, whose weekly limit the loop used to exhaust.
        # The key goes in a private CODEX_HOME config, not the environment:
        # codex hands a provider's env_key to every command the agent runs,
        # whatever shell_environment_policy says (checked on codex 0.156.1),
        # so a generated test could print it into a PR.
        codex_home = _private_codex_home(base_url)
        env = {k: v for k, v in os.environ.items() if k not in ("CODEX_HOME", "LLM_API_KEY")}
        env["CODEX_HOME"] = codex_home
        if model:
            cmd += ["-c", f"model={json.dumps(model)}"]
        if reasoning_effort:
            cmd += ["-c", f"model_reasoning_effort={json.dumps(reasoning_effort)}"]
    # Only override the model when an explicit codex/openai model id is given.
    elif model and str(model).startswith(("gpt", "o3", "o4", "codex")):
        cmd += ["-c", f'model="{model}"']
    cmd.append(prompt)
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL, env=env,
        )
    finally:
        if codex_home:
            shutil.rmtree(codex_home, ignore_errors=True)
    if proc.returncode != 0:
        raise CLIBackendError(f"codex exited {proc.returncode}: {proc.stderr[:500]}")
    # codex does not expose token usage in a stable machine-readable form.
    return parse_codex_output(proc.stdout), None


def _run_agy(
    binary: str,
    prompt: str,
    *,
    model: Optional[str] = None,
    cwd: Optional[str] = None,
    edit: bool = False,
    timeout: int = _DEFAULT_TIMEOUT,
) -> Tuple[str, Optional[Dict[str, int]]]:
    cmd = [binary, "-p", prompt]
    if model:
        cmd += ["--model", model]
    # A subprocess has no human to answer a permission prompt. agy DENIES and
    # exits 1 -- unlike `claude -p` / `codex exec`, which degrade to read-only.
    # That broke every planning call from 2026-08-01: agy tried to run
    # `pwd && ls -la`, was denied, exited 1, and the cycle logged it as the
    # unrelated "no plan generated".
    cmd += ["--dangerously-skip-permissions"]
    cmd += [f"--print-timeout={timeout}s"]
    if edit:
        cmd += ["--mode", "accept-edits"]
        if cwd:
            cmd += ["--add-dir", cwd]
    fd, log_path = tempfile.mkstemp(prefix="ouroboros-agy-", suffix=".log")
    os.close(fd)
    cmd += ["--log-file", log_path]

    deadline = time.monotonic() + timeout
    # "Resets in 54m30s" is an interval measured when agy WROTE that line, so it is anchored to
    # an absolute time once, at first sight. Re-comparing the fixed interval against a shrinking
    # deadline would eventually kill a call whose reset had in fact come closer than the deadline.
    # Anchoring errs late, never early: the line is at most one poll old when it is read.
    reset_at: Optional[float] = None
    quota_message = ""
    proc = subprocess.Popen(
        cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        stdin=subprocess.DEVNULL,
        # Its own process group, so a timeout can stop what the CLI started too.
        start_new_session=True,
    )
    try:
        try:
            while True:
                try:
                    stdout, stderr = proc.communicate(
                        timeout=max(0.0, min(_QUOTA_POLL_SECONDS, deadline - time.monotonic()))
                    )
                    break
                except subprocess.TimeoutExpired:
                    quota = _agy_quota_error(log_path)
                    if quota and quota[1] is not None and reset_at is None:
                        reset_at, quota_message = time.monotonic() + quota[1], quota[0]
                    if reset_at is not None and reset_at > deadline:
                        raise CLIBackendError(f"agy quota exhausted: {quota_message} (log: {log_path})")
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(cmd, timeout)
        finally:
            if proc.poll() is None:
                # The whole group: a child left running keeps the output pipe
                # open, and communicate() waits for it however long it takes.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()

        quota = _agy_quota_error(log_path)
        if proc.returncode != 0:
            if quota:
                raise CLIBackendError(f"agy quota exhausted: {quota[0]} (log: {log_path})")
            raise CLIBackendError(f"agy exited {proc.returncode}: {stderr[:500]}")
        text = parse_agy_output(stdout)
        if not text and quota:
            # An expired --print-timeout exits 0 with nothing on stdout.
            raise CLIBackendError(f"agy quota exhausted: {quota[0]} (log: {log_path})")
        # agy print mode does not expose token usage.
        return text, None
    finally:
        try:
            os.unlink(log_path)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Completion shim -- duck-types the OpenAI / Anthropic client
# --------------------------------------------------------------------------- #

class _Completions:
    def __init__(self, client: "CLIClient") -> None:
        self._client = client

    def create(self, **kwargs: Any) -> Any:
        messages = kwargs.get("messages", []) or []
        system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
        user = "\n\n".join(m["content"] for m in messages if m.get("role") != "system")
        want_json = bool(kwargs.get("response_format")) or bool(kwargs.get("tools"))
        text, usage = self._client._invoke(system, user, want_json)
        msg = SimpleNamespace(content=text, tool_calls=None)
        usage_ns = None
        if usage:
            usage_ns = SimpleNamespace(
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                total_tokens=usage["prompt_tokens"] + usage["completion_tokens"],
            )
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=usage_ns)


class _Chat:
    def __init__(self, client: "CLIClient") -> None:
        self.completions = _Completions(client)


class _Messages:
    def __init__(self, client: "CLIClient") -> None:
        self._client = client

    def create(self, **kwargs: Any) -> Any:
        system = kwargs.get("system", "") or ""
        messages = kwargs.get("messages", []) or []
        user = "\n\n".join(m["content"] for m in messages)
        text, usage = self._client._invoke(system, user, False)
        usage_ns = SimpleNamespace(
            input_tokens=usage["prompt_tokens"] if usage else 0,
            output_tokens=usage["completion_tokens"] if usage else 0,
        )
        return SimpleNamespace(content=[SimpleNamespace(text=text)], usage=usage_ns)


class CLIClient:
    """OpenAI/Anthropic-compatible client backed by a local CLI agent.

    Exposes both ``.chat.completions.create`` and ``.messages.create`` so it
    works regardless of which provider branch ``llm.py`` takes for the model
    string in use.
    """

    def __init__(
        self,
        backend: str,
        *,
        binary: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = _DEFAULT_TIMEOUT,
    ) -> None:
        if not is_cli_backend(backend):
            raise ValueError(f"Unknown CLI backend: {backend}")
        self.backend = backend
        self.binary = binary or resolve_binary(backend)
        if not self.binary:
            raise RuntimeError(f"CLI backend '{backend}' binary not found")
        self.model = model
        self.timeout = timeout
        self.chat = _Chat(self)
        self.messages = _Messages(self)

    def _invoke(self, system: str, user: str, want_json: bool) -> Tuple[str, Optional[Dict[str, int]]]:
        prompt = _messages_to_prompt(system, user, want_json)
        max_attempts = 3
        last_exc: Optional[CLIBackendError] = None
        
        for attempt in range(1, max_attempts + 1):
            try:
                if self.backend == "claude":
                    text, usage = _run_claude(self.binary, prompt, model=self.model, timeout=self.timeout)
                elif self.backend == "codex":
                    text, usage = _run_codex(self.binary, prompt, model=self.model, timeout=self.timeout)
                elif self.backend == "agy":
                    text, usage = _run_agy(self.binary, prompt, model=self.model, timeout=self.timeout)
                else:
                    raise RuntimeError(f"Unsupported CLI backend: {self.backend}")
            except subprocess.TimeoutExpired as exc:
                last_exc = CLIBackendError(f"{self.backend} timed out after {self.timeout}s", retryable=True)
                if attempt == max_attempts:
                    raise last_exc
                # Linear backoff: 1s, 2s
                time.sleep(attempt)
                continue
            except FileNotFoundError as exc:
                last_exc = CLIBackendError(f"{self.backend} binary not found: {exc}", retryable=True)
                if attempt == max_attempts:
                    raise last_exc
                # Linear backoff: 1s, 2s
                time.sleep(attempt)
                continue
            except CLIBackendError as exc:
                last_exc = exc
                if not exc.retryable or attempt == max_attempts:
                    raise
                # Linear backoff: 1s, 2s
                time.sleep(attempt)
                continue
            
            # An empty reply is never a usable completion. Returning it sent every
            # caller that parses JSON to json.loads("") and a report of "Expecting
            # value: line 1 column 1 (char 0)" in place of what the backend did.
            if not text.strip():
                last_exc = CLIBackendError(f"{self.backend} exited 0 but printed nothing", retryable=True)
                if attempt == max_attempts:
                    raise last_exc
                # Linear backoff: 1s, 2s
                time.sleep(attempt)
                continue
            
            return text, usage
        
        # Should not reach here, but just in case
        raise last_exc or CLIBackendError(f"{self.backend} failed after {max_attempts} attempts")


def make_backend_client(
    backend: Optional[str],
    *,
    openai_client: Any,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Any:
    """Return a client for ``backend``, falling back to ``openai_client``.

    For non-CLI backends (``openai``/``anthropic``/None) the original client is
    returned unchanged, unless ``base_url`` names an OpenAI-compatible endpoint
    -- then a separate client is built for it. That is how the review step
    reaches a gateway such as Ollama Cloud without moving generation off the
    default backend.

    For CLI backends, a ``CLIClient`` is returned when the binary is available;
    otherwise we log and fall back so the unattended loop never wedges on a
    missing CLI. ``base_url`` is meaningless for a CLI backend and is ignored.
    """
    if not is_cli_backend(backend):
        if not base_url:
            return openai_client
        try:
            from openai import OpenAI

            # Compatible gateways still expect some bearer token; "ollama" is
            # what a local Ollama accepts and is harmless elsewhere.
            # max_retries=0 for the same reason as llm.make_client: retry.py owns
            # retrying, and the SDK default of 2 would compound with it.
            return OpenAI(
                api_key=api_key or "ollama", base_url=base_url, max_retries=0
            )
        except Exception:
            log.warning(
                "OpenAI-compatible endpoint '%s' unavailable; falling back to the default client",
                base_url,
                exc_info=True,
            )
            return openai_client
    try:
        return CLIClient(backend, model=model)
    except Exception:
        log.warning("CLI backend '%s' unavailable; falling back to OpenAI", backend, exc_info=True)
        return openai_client


# --------------------------------------------------------------------------- #
# Agent mode -- CLI edits the working tree, we convert the diff to CodeChanges
# --------------------------------------------------------------------------- #

def _git(repo: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _untracked_files(repo: Path) -> set:
    proc = _git(repo, "ls-files", "--others", "--exclude-standard")
    return {_decode_git_path(line) for line in proc.stdout.splitlines() if line.strip()}


def _build_agent_prompt(task: Any, plan: str, config: Any, model: Optional[str] = None) -> str:
    """Build the CLI agent prompt, bounded to the target model's budget.

    CLI backends take a prompt string rather than a message list, so they do
    not pass through llm.create_completion. The description and plan are
    model-generated and unbounded, so the same ceiling is applied here --
    otherwise the configured generator_backend is a live path with no cap.
    """
    from .llm import model_input_budget, truncate_to_tokens  # local: avoids a cycle

    budget = model_input_budget(model or "")
    description = truncate_to_tokens(
        str(getattr(task, "description", "")), budget // 4, label="task description"
    )
    plan = truncate_to_tokens(plan, budget // 2, label="plan")

    forbidden = ", ".join(getattr(config, "forbidden_modification_paths", ()))
    allowed = ", ".join(getattr(config, "allowed_modification_paths", ()))
    return (
        "You are working inside a git repository. Implement the improvement below "
        "by editing files directly in the working tree.\n\n"
        f"## Task ({getattr(task, 'task_type', '')})\n{description}\n\n"
        f"## Plan\n{plan}\n\n"
        "## Hard constraints (violating any of these causes your work to be discarded)\n"
        f"- Modify at most {getattr(config, 'max_changed_files_per_pr', 3)} files.\n"
        f"- Change at most {getattr(config, 'max_lines_changed_per_pr', 200)} lines in total.\n"
        f"- Only edit files under: {allowed}\n"
        f"- NEVER edit any of: {forbidden}, config.py, git_ops.py\n"
        "- Do NOT run git commit, git push, git add, or alter git history.\n"
        "- Do NOT delete files.\n"
        "- The change must keep the existing test suite passing.\n"
    )


def _snapshot_tracked_dirty(repo: Path) -> Dict[str, Optional[str]]:
    """Contents of every already-dirty tracked file, before the agent runs.

    Without this, a file that was dirty beforehand is indistinguishable from one
    the agent edited: `_collect_changes` compares against HEAD, so it attributed
    the pre-existing edit to the agent. On 2026-08-21 that turned an untouched
    `config/learnings.md` into an agent change and tripped the forbidden-path
    policy, failing a cycle whose actual code changes were fine.

    A file already deleted in the worktree is recorded as ``None`` -- both so
    `_collect_changes` can keep that deletion out of the agent's change set and
    so `_reset_worktree` can re-delete what `git checkout` resurrects.
    """
    snapshot: Dict[str, Optional[str]] = {}
    proc = _git(repo, "status", "--porcelain")
    for status, path in _git_porcelain_changes(proc.stdout):
        if status == "??":
            continue
        if "D" in status:
            snapshot[path] = None
            continue
        try:
            snapshot[path] = (repo / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return snapshot


# Runtime state files the loop rewrites on its own (config/state.json and its
# siblings). When one changed during an agent run, collecting it as an agent
# edit tripped the forbidden-path policy and failed the cycle before any code
# was produced (#139). None of them is ever legitimate agent work, so they are
# left out of the change set and _reset_worktree puts them back as they were,
# pre-existing dirty contents included. The docs/wiki/ directory entry is not
# carried over: the agent may edit the wiki.
_RUNTIME_STATE_FILES = frozenset(
    entry for entry in _AUTO_STATE_FILES if not entry.endswith("/")
)


def _collect_changes(
    repo: Path,
    untracked_before: set,
    code_change_cls: Any,
    dirty_before: Optional[Dict[str, Optional[str]]] = None,
) -> List[Any]:
    dirty_before = dirty_before or {}
    proc = _git(repo, "status", "--porcelain")
    changes: List[Any] = []
    for status, path in _git_porcelain_changes(proc.stdout):
        if path in _RUNTIME_STATE_FILES:
            continue
        # Ignore untracked files that already existed before the agent ran
        # (e.g. local db/wal files); only agent-created ones count.
        if status == "??" and path in untracked_before:
            continue
        full = repo / path
        head = _git(repo, "show", f"HEAD:{path}")
        original = head.stdout if head.returncode == 0 else ""
        if "D" in status:
            new_content = ""
        else:
            try:
                new_content = full.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
        # Deleted before the run and still deleted: not the agent's work. The
        # membership test matters: `dirty_before.get(path) is None` is also true
        # for files never in the snapshot, which would swallow a genuine agent
        # deletion of a previously-clean file. A file the agent recreates
        # flips its status off "D" and is still collected below.
        if "D" in status and path in dirty_before and dirty_before[path] is None:
            continue
        if new_content == original:
            continue
        # Already dirty before the agent ran and untouched by it: not its work.
        if path in dirty_before and new_content == dirty_before[path]:
            continue
        changes.append(code_change_cls(
            file_path=path,
            original_content=original,
            new_content=new_content,
            description=f"Agent edit: {path}",
        ))
    return changes


def _reset_worktree(
    repo: Path,
    untracked_before: set,
    dirty_before: Optional[Dict[str, Optional[str]]] = None,
) -> None:
    """Restore tracked files, preserving pre-existing dirty contents
    and pre-existing deletions."""
    _git(repo, "reset", "-q")            # unstage anything the agent staged
    _git(repo, "checkout", "--", ".")    # restore modified tracked files
    if dirty_before:
        for path, content in dirty_before.items():
            try:
                if content is None:
                    # Deleted before the run: checkout resurrected it above,
                    # so put the operator's deletion back.
                    (repo / path).unlink()
                else:
                    (repo / path).write_text(content, encoding="utf-8")
            except OSError:
                pass
    for path in _untracked_files(repo) - untracked_before:
        try:
            (repo / path).unlink()
        except OSError:
            pass


def _run_codex_with_fallbacks(
    binary: str,
    prompt: str,
    model: Optional[str],
    repo: Path,
    config: Any,
    timeout: int,
    untracked_before: Any,
    dirty_before: Any,
) -> Tuple[str, Optional[Dict[str, int]]]:
    """Run codex on model, then on each gateway fallback until one succeeds.

    Only through a gateway: there a failure is usually the free model being
    rate-limited upstream, and the next model is a real alternative. The tree
    is reset between attempts so a half-finished edit does not carry over.
    """
    base_url = getattr(config, "codex_base_url", None) or None
    effort = getattr(config, "codex_reasoning_effort", None) or None
    models: List[Optional[str]] = [model]
    if base_url:
        models += [m for m in (getattr(config, "codex_fallback_models", None) or ()) if m != model]
        timeout = max(timeout, _GATEWAY_AGENT_TIMEOUT)
    last_exc: Optional[Exception] = None
    for i, candidate in enumerate(models):
        if i:
            _reset_worktree(repo, untracked_before, dirty_before)
            log.warning("codex on %s failed (%s); trying %s", models[i - 1], str(last_exc)[:200], candidate)
        try:
            return _run_codex(
                binary, prompt, model=candidate, cwd=str(repo), edit=True, timeout=timeout,
                base_url=base_url, reasoning_effort=effort if base_url else None,
            )
        except (subprocess.TimeoutExpired, FileNotFoundError):
            # These are terminal failures for the current candidate and should not be retried.
            # TimeoutExpired: A slow model, not a busy one: the next is no faster.
            # FileNotFoundError: The binary is missing; retrying won't fix it.
            raise
        except CLIBackendError as exc:
            # Retry on backend errors (e.g. rate limits, 500s, etc.)
            last_exc = exc
        except Exception as exc:
            # Do not retry on unknown exceptions
            raise
    assert last_exc is not None
    raise last_exc


def agent_generate_changes(
    task: Any,
    plan: str,
    repo_root: Any,
    config: Any,
    backend: str,
    *,
    model: Optional[str] = None,
    timeout: int = _DEFAULT_TIMEOUT,
) -> Tuple[Optional[List[Any]], Optional[Dict[str, int]]]:
    """Run a CLI agent to edit the tree, then return (changes, usage).

    The working tree is always reset to its pre-run state before returning, so
    the caller re-applies the resulting ``CodeChange`` list through the normal
    validate/test/revert pipeline (which enforces the safety caps and
    forbidden-path checks on the agent's diff). Returns (None, usage) when the
    agent produces nothing usable.
    """
    from .improvement import CodeChange  # local import avoids a cycle

    binary = resolve_binary(backend)
    if not binary:
        log.warning("agent backend '%s' binary not found", backend)
        return None, None

    repo = Path(repo_root)
    untracked_before = _untracked_files(repo)
    dirty_before = _snapshot_tracked_dirty(repo)
    prompt = _build_agent_prompt(task, plan, config, model)

    try:
        if backend == "claude":
            _text, usage = _run_claude(binary, prompt, model=model, cwd=str(repo), edit=True, timeout=timeout)
        elif backend == "codex":
            _text, usage = _run_codex_with_fallbacks(
                binary, prompt, model, repo, config, timeout,
                untracked_before, dirty_before,
            )
        elif backend == "agy":
            _text, usage = _run_agy(binary, prompt, model=model, cwd=str(repo), edit=True, timeout=timeout)
        else:
            return None, None
    except Exception:
        log.warning("agent run failed for backend '%s'", backend, exc_info=True)
        _reset_worktree(repo, untracked_before, dirty_before)
        return None, None

    changes = _collect_changes(repo, untracked_before, CodeChange, dirty_before)
    _reset_worktree(repo, untracked_before, dirty_before)
    if not changes:
        log.info("agent backend '%s' produced no changes", backend)
        return None, usage
    return changes, usage
