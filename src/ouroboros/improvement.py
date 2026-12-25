"""Core self-improvement engine -- identify, plan, generate, validate, PR."""

import datetime
import logging
import os
import stat
import tempfile
import time
import uuid
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import backends, git_ops, lessons, llm, prompts
from .codebase import excerpt_module, get_codebase_summary, get_repo_root, modules_under_test, read_file_raw
from .config import SafetyConfig
from . import jail, solver
from .solver_tools import Workspace
from .evaluation import (
    EvaluationRecord,
    improvements_today,
    load_history,
    record_improvement,
    summarize_history,
)
from .model_defaults import DEFAULT_OPENAI_MODEL
from .test_runner import FailureDetail, RunnerOutcome, describe_failures, run_tests

log = logging.getLogger(__name__)

# Type alias for the notification callback.
# on_event(event_type: str, message: str, data: dict)
EventCallback = Optional[Callable[[str, str, Dict[str, Any]], None]]


@dataclass
class ImprovementTask:
    task_id: str
    task_type: str  # fix_test | add_test | fix_bug | refactor | improve_docs | add_feature
    description: str
    target_files: List[str]
    evidence: str
    _usage: Optional[Dict[str, int]] = None

    @classmethod
    def from_llm_response(cls, data: dict) -> "ImprovementTask":
        return cls(
            task_id=str(uuid.uuid4())[:8],
            task_type=data.get("task_type", "fix_bug"),
            description=data.get("description", ""),
            target_files=data.get("target_files", []),
            evidence=data.get("evidence", ""),
            _usage=data.get("_usage"),
        )


_PLACEHOLDER_DESCRIPTIONS = frozenset({"placeholder", "todo", "tbd", "none", "n/a"})


def names_no_task(data: dict) -> bool:
    """True when an identify answer proposes nothing to do: task_type "none",
    or no description -- "{}", which the attached _usage makes truthy (#213).

    A placeholder counts as no description: "..." and "placeholder" were
    identified 20 times in 2026-12-01..21 and each spent a plan and a generate
    call on nothing before dying as EmptyChanges.
    """
    words = str(data.get("description") or "").strip().strip(".… ").lower()
    return data.get("task_type") == "none" or not words or words in _PLACEHOLDER_DESCRIPTIONS


@dataclass
class CodeChange:
    file_path: str
    original_content: str
    new_content: str
    description: str
    # Whether the file was already on disk before the change was applied.
    # An empty original_content cannot tell a newly created file from an
    # existing empty one, so apply_changes stamps this from the filesystem and
    # revert_changes trusts it instead of guessing (#91). None = never went
    # through apply_changes, so revert_changes leaves that file alone.
    existed_before: Optional[bool] = None
    # The resolved path apply_changes validated and wrote to. revert_changes
    # writes here instead of rebuilding repo_root / file_path, which a symlink
    # swapped in while the tests ran would redirect (#142).
    applied_path: Optional[Path] = None


@dataclass
class ImprovementResult:
    task: ImprovementTask
    changes: List[CodeChange] = field(default_factory=list)
    test_before: Optional[RunnerOutcome] = None
    test_after: Optional[RunnerOutcome] = None
    pr_url: Optional[str] = None
    details: str = ""
    status: str = "pending"  # pending | success | failed | reverted | skipped
    total_usage: Dict[str, int] = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0})
    solver: Optional[Dict[str, Any]] = None  # how the multi-step solver got there, if it ran


PYTHON_SUFFIXES = frozenset({".py", ".pyi", ".pyw"})


def _is_python_source(file_path: str, content: str = "") -> bool:
    """Whether this change should be read as Python.

    By suffix, or by shebang for an extensionless script. Not "try to parse
    it and see": a Markdown or JSON change is not source, and reporting it as
    unparseable would block legitimate work.
    """
    # Trailing spaces and dots are stripped by some filesystems on write, so
    # "foo.py " can land as "foo.py" -- judge it as the file it will become.
    trimmed = file_path.rstrip(" .")
    if Path(trimmed).suffix.lower() in PYTHON_SUFFIXES:
        return True

    first_line = content.split("\n", 1)[0] if content else ""
    return first_line.startswith("#!") and "python" in first_line.lower()


def _is_path_allowed(file_path: str, config: SafetyConfig) -> bool:
    """Check if a file path is allowed for modification.

    Both halves come from policies, so this gate and
    validate_modification_scope cannot drift apart -- they did, and the raw
    prefix compare here accepted "src/../../etc/passwd" as being under "src/".

    The immutable-file list comes from config for the same reason. This gate
    used to carry its own hardcoded copy, which validate_modification_scope --
    the version metrics reports from -- could not see, so a change to either
    list would have made enforcement and metrics disagree (#112).
    """
    from .policies import is_forbidden_modification_path, is_within_allowed_paths

    if is_forbidden_modification_path(file_path, config.forbidden_modification_paths):
        return False

    return is_within_allowed_paths(file_path, config.allowed_modification_paths)


def _validate_changes(changes: List[CodeChange], config: SafetyConfig) -> List[str]:
    """Validate that proposed changes respect safety constraints.

    Returns a list of violation messages (empty = valid).
    """
    from .policies import validate_import_policy

    violations = []

    if len(changes) > config.max_changed_files_per_pr:
        violations.append(
            f"Too many files changed: {len(changes)} > {config.max_changed_files_per_pr}"
        )

    total_lines = 0
    for change in changes:
        if not _is_path_allowed(change.file_path, config):
            violations.append(f"Forbidden file modification: {change.file_path}")

        # Only Python is parseable, and a JSON or Markdown change reported as
        # unparseable would be a false positive, not a finding. Stubs and .pyw
        # count, and the suffix is lowercased because a case-insensitive
        # filesystem makes "x.PY" the same file as "x.py".
        if _is_python_source(change.file_path, change.new_content):
            violations.extend(
                validate_import_policy(
                    change.file_path, change.new_content, config
                )
            )

        total_lines += _count_changed_lines(
            change.original_content, change.new_content
        )

    if total_lines > config.max_lines_changed_per_pr:
        violations.append(
            f"Too many lines changed: {total_lines} > {config.max_lines_changed_per_pr}"
        )

    return violations


def _count_changed_lines(original: str, new: str) -> int:
    """Count added + removed lines using a real line diff.

    Uses difflib so that inserting or deleting lines near the top of a file does
    not mis-align every subsequent line (an index-by-index comparison reports
    almost the whole file as changed for a small early insertion, which would
    trip the line-change cap and wrongly reject correct changes). This matches
    the semantics of ``git diff --numstat`` (insertions + deletions).
    """
    import difflib

    orig_lines = original.splitlines()
    new_lines = new.splitlines()
    matcher = difflib.SequenceMatcher(None, orig_lines, new_lines, autojunk=False)
    changed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "replace":
            # A modified block counts once per line (max of removed/added), so a
            # one-line edit is 1, matching the "lines that differ" semantics.
            changed += max(i2 - i1, j2 - j1)
        elif tag == "delete":
            changed += i2 - i1
        elif tag == "insert":
            changed += j2 - j1
    return changed


def identify_improvements(
    client: Any,
    codebase_summary: str,
    test_results: RunnerOutcome,
    history: List[EvaluationRecord],
    model: str = DEFAULT_OPENAI_MODEL,
    additional_context: str = "",
    on_error: Optional[Callable[[str], None]] = None,
) -> Optional[ImprovementTask]:
    """Ask the LLM to identify one improvement to make.

    `on_error` receives the LLM error, so a caller can tell a failed call
    from "no improvement found" (both return None).
    """
    test_summary = test_results.summary()
    if test_results.failure_details:
        test_summary += f"\n\nFailure details:\n{describe_failures(test_results.failure_details)}\n"

    history_summary = summarize_history(history)
    result, err = llm.identify_improvements(
        client, codebase_summary, test_summary, history_summary,
        model=model, additional_context=additional_context,
    )

    if err:
        log.warning("[improve] LLM error during identification: %s", err)
        if on_error is not None:
            on_error(err)
        return None
    if not result or names_no_task(result):
        return None

    return ImprovementTask.from_llm_response(result)


def plan_improvement(
    client: Any,
    task: ImprovementTask,
    relevant_code: Dict[str, str],
    model: str = DEFAULT_OPENAI_MODEL,
    on_error: Optional[Callable[[str], None]] = None,
) -> tuple[Optional[str], Optional[dict]]:
    """Generate a plan for the improvement. Returns (plan, usage).

    `on_error` distinguishes "the model returned nothing" from "the call
    failed" -- see llm.chat_completion.
    """
    code_text = "\n\n".join(
        f"### {path}\n{content}" for path, content in relevant_code.items()
    )
    task_dict = {
        "task_type": task.task_type,
        "description": task.description,
        "target_files": task.target_files,
        "evidence": task.evidence,
    }
    return llm.plan_code_change(client, task_dict, code_text, model=model,
                                on_error=on_error)


# Read-only source shown next to the files a task edits, in characters: about
# 6k tokens in all, and no more than two thirds of that for one module.
_MAX_REFERENCE_CHARS = 24_000


def _reference_code(task: ImprovementTask, shown: Iterable[str], repo_root: Path) -> Dict[str, str]:
    """The source under a task's tests that the task does not itself edit.

    A test was written against code the model had never seen: only target_files
    were loaded, and for a new test file that is an empty string.
    """
    shown = set(shown)
    text = f"{task.description}\n{task.evidence}"
    room = _MAX_REFERENCE_CHARS
    reference: Dict[str, str] = {}
    for path in modules_under_test(text, task.target_files or [], repo_root):
        if path in shown or room < 1000:
            continue
        reference[path] = excerpt_module(read_file_raw(repo_root / path), text,
                                         min(room, _MAX_REFERENCE_CHARS * 2 // 3))
        room -= len(reference[path])
    return reference


def _format_reference(reference: Dict[str, str]) -> str:
    """Reference code as a prompt section, or "" when there is none."""
    if not reference:
        return ""
    return ("\n\n## Code under test (read-only: write tests against what it really does; "
            "edits to these files are refused)\n"
            + "\n\n".join(f"### {path}\n```python\n{code}\n```" for path, code in reference.items()))


def generate_changes(
    client: Any,
    task: ImprovementTask,
    plan: str,
    file_contents: Dict[str, str],
    config: SafetyConfig,
    model: str = DEFAULT_OPENAI_MODEL,
    on_error: Optional[Callable[[str], None]] = None,
) -> tuple[Optional[List[CodeChange]], Optional[dict]]:
    """Generate code changes from a plan. Returns (changes, usage)."""
    # Agent-mode backend: let the CLI edit the working tree directly, then take
    # its diff as the change set. On failure we fall through to the LLM path so
    # the autonomous loop never wedges. agent_generate_changes resets the tree,
    # so the LLM fallback (and the downstream validate step) start clean.
    backend = getattr(config, "generator_backend", "openai")
    if backends.is_cli_backend(backend):
        repo_root = get_repo_root()
        changes, usage = backends.agent_generate_changes(
            task, plan, repo_root, config, backend,
            model=getattr(config, "generator_model", None),
        )
        if changes:
            log.info("[improve] agent backend '%s' produced %d change(s)", backend, len(changes))
            return changes, usage
        log.warning("[improve] agent backend '%s' yielded no changes; falling back to LLM", backend)

    constraints = (
        f"- Maximum {config.max_changed_files_per_pr} files\n"
        f"- Maximum {config.max_lines_changed_per_pr} lines changed\n"
        f"- Only modify files under: {', '.join(config.allowed_modification_paths)}\n"
        f"- NEVER modify: {', '.join(config.forbidden_modification_paths)}\n"
        f"- Task type: {task.task_type}"
    )

    raw_changes, usage = llm.generate_code(
        client, plan, file_contents, constraints, model=model, on_error=on_error
    )
    if not raw_changes:
        return None, usage

    changes = []
    repo_root = None
    for raw in raw_changes:
        file_path = raw.get("file_path", "")
        new_content = raw.get("new_content", "")
        description = raw.get("description", "")
        original = file_contents.get(file_path, "")
        if file_path not in file_contents and Path(file_path).parts[:1] == ("tests",):
            # The model "created" a test file it was never shown. If it already
            # exists, writing it would replace every test in it, and
            # apply_changes refuses the whole set, the source fix included.
            # That refusal was the top failure in bench runs (2026-12-20).
            # Dropping only this file lets the fix go on to be checked against
            # the existing tests.
            repo_root = repo_root or get_repo_root()
            existing = repo_root / file_path
            if existing.is_file() and existing.stat().st_size:
                log.warning("[improve] Dropping a rewrite of %s: it exists and was not read", file_path)
                continue
        changes.append(CodeChange(
            file_path=file_path,
            original_content=original,
            new_content=new_content,
            description=description,
        ))

    return (changes or None), usage


def _resolved_inside(repo_root: Path, file_path: str, config: SafetyConfig) -> Path:
    """Resolve a change path and re-judge what it actually names.

    The policy checks are lexical, which cannot see a symlink: a component
    pointing outside the tree satisfies every prefix rule while naming a file
    somewhere else. Only the filesystem can answer that, and only here, where
    repo_root is known.

    Landing inside the repository is not sufficient either. A symlink at
    src/ouroboros/link.py pointing to src/ouroboros/config.py resolves to a
    path that is inside and passes every name-based check, while the write
    goes to the agent's own SafetyConfig. So the resolved path is put back
    through the same gate as the one that was asked for.
    """
    root = repo_root.resolve()
    full_path = (repo_root / file_path).resolve()

    if full_path != root and root not in full_path.parents:
        raise PermissionError(
            f"Path escapes the repository: {file_path} -> {full_path}"
        )

    resolved_relative = full_path.relative_to(root).as_posix()
    if not _is_path_allowed(resolved_relative, config):
        raise PermissionError(
            f"Path resolves to a forbidden file: {file_path} -> {resolved_relative}"
        )
    return full_path


def apply_changes(
    changes: List[CodeChange],
    repo_root: Path,
    config: SafetyConfig | None = None,
) -> None:
    """Write changes to disk. Raises on forbidden paths.

    Takes the config the caller validated against. Defaulting to a fresh
    SafetyConfig meant a caller with custom allowed paths passed validation and
    was then refused at the write.
    """
    config = config or SafetyConfig()
    # Every change is checked before any is written, so a refusal leaves the
    # tree untouched.
    targets = []
    seen = set()
    for change in changes:
        if not _is_path_allowed(change.file_path, config):
            raise PermissionError(f"Cannot modify forbidden file: {change.file_path}")
        full_path = _resolved_inside(repo_root, change.file_path, config)
        # An empty original on a file that has content means the change was
        # made without reading it (an empty-SEARCH "create" for a file the
        # model was never shown). Its revert would write "" over the real
        # file: on 2026-12-14 that emptied a 500-line test file and wedged
        # every cycle. Only a path's first change is judged: a later one
        # edits what the earlier one wrote.
        if (change.file_path not in seen and not change.original_content
                and full_path.is_file() and full_path.stat().st_size):
            raise PermissionError(
                f"Refusing to overwrite {change.file_path}: it exists but the "
                "change was made without reading it"
            )
        seen.add(change.file_path)
        targets.append((change, full_path))
    for change, full_path in targets:
        # Ground truth for the revert: taken from the filesystem here because
        # this is the last moment the pre-change tree still exists.
        change.existed_before = full_path.exists()
        change.applied_path = full_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(change.new_content, encoding="utf-8")


def _revert_target(change: CodeChange, repo_root: Path) -> Optional[Path]:
    """The path revert_changes may write for ``change``, or None to refuse.

    Tests run between apply and revert, and anything that replaced one of the
    file's parent directories with a symlink in the meantime would have the
    rollback write through it -- outside the repository, or into an
    immutable file like config.py (#142). The path apply_changes validated is
    fully resolved, so no component below the root was a symlink then; a
    parent that is a symlink now was swapped in, and the change is refused.
    What sits at the file itself is handled by revert_changes, which replaces
    the entry rather than writing through it.

    Every component is checked with lstat rather than by comparing the path
    to its own resolve(): the repository root may itself sit behind a symlink
    (macOS /var -> /private/var) or be given relative, and that must not
    block a legitimate rollback. A change with no applied_path (built by hand
    rather than by apply_changes) is rebuilt lexically, never resolved, so a
    symlink at file_path is still seen instead of followed, and is put through
    the same path policy apply_changes enforces.
    """
    root = repo_root.resolve()
    full_path = change.applied_path
    if full_path is None:
        full_path = Path(os.path.normpath(root / change.file_path))
        if root not in full_path.parents:
            return None
        config = SafetyConfig()
        if not (_is_path_allowed(change.file_path, config) and _is_path_allowed(
                full_path.relative_to(root).as_posix(), config)):
            return None
    if root not in full_path.parents:
        return None
    probe = root
    for part in full_path.relative_to(root).parts[:-1]:
        probe = probe / part
        if probe.is_symlink():
            return None
    return full_path


def revert_changes(changes: List[CodeChange], repo_root: Path) -> List[str]:
    """Undo what ``apply_changes`` wrote, in reverse order of application.

    Reverse order because two entries can name the same file (a create
    followed by an edit of it). Applied forwards, the create is undone first
    -- the file is unlinked -- and then the edit resurrects it, leaving a
    stray file behind and the worktree dirty, which blocks every later cycle.

    Returns the file_paths it refused to restore, so the caller does not
    report a tree as reverted while it still holds what the tests left.
    """
    refused: List[str] = []
    for change in reversed(changes):
        # An existing empty file carries original_content == "" just like a
        # brand new one, so emptiness cannot say whether the file is ours to
        # delete (#91). Only the filesystem can, and apply_changes recorded
        # what it saw there. None means this change never reached
        # apply_changes -- nothing was written, so there is nothing to undo,
        # and touching the file would clobber content we never wrote.
        if change.existed_before is None:
            continue
        full_path = _revert_target(change, repo_root)
        try:
            st = os.lstat(full_path) if full_path is not None else None
        except FileNotFoundError:
            st = None
        if full_path is None or (st is not None and stat.S_ISDIR(st.st_mode)):
            log.error("Refusing to revert %s: it no longer names the file "
                      "apply_changes wrote (symlink, directory or outside "
                      "the repository)", change.file_path)
            refused.append(change.file_path)
            continue
        # Whatever the tests left at the file itself -- a symlink, a hard
        # link to another file, a FIFO -- is replaced, never written through
        # or opened (#142). Unlinking removes only this directory entry.
        if st is not None and (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
            full_path.unlink()
            st = None
        if change.existed_before:
            full_path.write_text(change.original_content, encoding="utf-8")
        elif st is not None:
            # File was newly created, remove it
            full_path.unlink()
    return refused


def _format_failure_details(test_result: RunnerOutcome) -> str:
    """Format test failure details for LLM root cause analysis."""
    if not test_result.failure_details:
        return f"Tests: {test_result.summary()}"
    return (f"Tests: {test_result.summary()}\n\nFailure details:\n"
            f"{describe_failures(test_result.failure_details)}")


# How many failure clusters the retry prompt names, largest first.
_MAX_TRIAGE_CLUSTERS = 3

# pytest --tb=short frame header, e.g. "src/ouroboros/x.py:12: in helper".
_TB_FRAME_RE = re.compile(r"^(\S+?):\d+: in (\S+)", re.MULTILINE)
# The raised exception, e.g. "E   ValueError: bad input".
_TB_EXC_RE = re.compile(r"^E\s+(.+)$", re.MULTILINE)


def _failure_signature(fail: FailureDetail) -> Tuple[str, str]:
    """(location, exception) key that is stable across runs and tests.

    Location is the innermost traceback frame as path::function -- line
    numbers are dropped so an edit above the fault does not split a cluster.
    The exception keeps its type and message with numbers, hex addresses and
    quoted literals masked, so "assert 3 == 2" and "assert 4 == 2" from the
    same broken helper land together.
    """
    tb = fail.traceback or ""
    frames = list(_TB_FRAME_RE.finditer(tb))
    location = f"{frames[-1].group(1)}::{frames[-1].group(2)}" if frames else fail.file
    # Take the exception raised at that innermost frame: in a chained
    # traceback the first "E" line belongs to an earlier section.
    exc_lines = _TB_EXC_RE.findall(tb, frames[-1].end()) if frames else []
    exc_lines = exc_lines or _TB_EXC_RE.findall(tb)
    exception = (exc_lines[0] if exc_lines else fail.message or "").strip()
    exception = re.sub(r"0x[0-9a-fA-F]+", "0x?", exception)
    exception = re.sub(r"'[^']*'|\"[^\"]*\"", "'?'", exception)
    exception = re.sub(r"\d+", "N", exception)
    return location, exception or "<no message>"


def _format_failure_triage(test_result: RunnerOutcome) -> str:
    """Group failures that share a root cause so the retry fixes that first.

    Returns "" when there are no failure details, leaving the retry prompt as
    it was before triage existed.
    """
    clusters: Dict[Tuple[str, str], List[FailureDetail]] = {}
    failures = test_result.failure_details or []
    for fail in failures:
        clusters.setdefault(_failure_signature(fail), []).append(fail)
    if not clusters:
        return ""

    # Largest first; dict order (first seen) breaks ties deterministically.
    ranked = sorted(clusters.items(), key=lambda kv: -len(kv[1]))
    total = len(failures)
    lines = [f"{total} failure(s) in {len(ranked)} distinct root cause cluster(s):"]
    for (location, exception), fails in ranked[:_MAX_TRIAGE_CLUSTERS]:
        tests = ", ".join(f"{f.file}::{f.test_name}" for f in fails[:3])
        more = f" (+{len(fails) - 3} more)" if len(fails) > 3 else ""
        lines.append(f"- [{len(fails)}x] {exception} at {location} -- e.g. {tests}{more}")
    if len(ranked) > _MAX_TRIAGE_CLUSTERS:
        lines.append(f"- ... {len(ranked) - _MAX_TRIAGE_CLUSTERS} smaller cluster(s) omitted")

    (location, exception), fails = ranked[0]
    if len(fails) > 1:
        lines.append(
            f"\nSuggested next experiment: {len(fails)} of {total} failures share "
            f"`{exception}` at {location}. Fix that one cause first; the rest of "
            "that cluster should pass with it."
        )
    else:
        lines.append(
            "\nSuggested next experiment: no failure repeats, so there is no "
            f"dominant cause. Start with `{exception}` at {location} and check "
            "whether the change broke a contract several callers rely on."
        )
    return "\n".join(lines)


def _unvalidated_run_reason(before: RunnerOutcome, after: RunnerOutcome) -> Optional[str]:
    """Why ``after`` cannot count as "no worse" than ``before``, or None.

    Failure/error counts alone read a run that executed less (collection or
    usage error, crash, deleted tests) as 0 failed / 0 errors -- no regression.
    """
    if after.total < before.total:
        return f"fewer tests ran: {before.total} before, {after.total} after"
    if after.returncode != 0 and before.returncode == 0:
        return f"test run exited {after.returncode} where the baseline exited 0"
    if before.coverage_percent is not None and after.coverage_percent is None:
        return "coverage was measured before but not after"
    return None


def _retry_with_root_cause(
    client: Any,
    task: ImprovementTask,
    original_changes: List[CodeChange],
    test_before: RunnerOutcome,
    test_after: RunnerOutcome,
    config: SafetyConfig,
    repo_root: Path,
    model: str = DEFAULT_OPENAI_MODEL,
    on_event: EventCallback = None,
) -> Optional[ImprovementResult]:
    """After a test regression, analyze the root cause and retry once."""
    if on_event:
        on_event("retry_start", "Analyzing failure root cause for retry...", {
            "task_type": task.task_type,
        })

    failure_info = _format_failure_details(test_after)
    original_code = {c.file_path: c.original_content for c in original_changes}
    attempted_code = {c.file_path: c.new_content for c in original_changes}

    retry_prompt = (
        f"The previous code change caused test regressions.\n\n"
        f"## Task\n{task.description}\n\n"
        f"## Test results BEFORE change\n{test_before.summary()}\n\n"
        f"## Test results AFTER change (REGRESSION)\n{failure_info}\n\n"
    )
    triage = _format_failure_triage(test_after)
    if triage:
        retry_prompt += f"## Failure triage\n{triage}\n\n"
    retry_prompt += "## What was attempted\n"
    for fp, content in attempted_code.items():
        retry_prompt += f"\n### {fp} (attempted version)\n```\n{content[:2000]}\n```\n"

    retry_prompt += _format_reference(_reference_code(task, original_code, repo_root))
    retry_prompt += (
        "\n\nAnalyze why the tests failed and generate a CORRECTED version "
        "that fixes the original task WITHOUT causing test regressions."
    )

    constraints = (
        f"- Maximum {config.max_changed_files_per_pr} files\n"
        f"- Maximum {config.max_lines_changed_per_pr} lines changed\n"
        f"- Only modify files under: {', '.join(config.allowed_modification_paths)}\n"
        f"- NEVER modify: {', '.join(config.forbidden_modification_paths)}\n"
        f"- Task type: {task.task_type}"
    )

    raw_changes, usage = llm.generate_code(client, retry_prompt, original_code, constraints, model=model)
    if not raw_changes:
        log.info("[retry] LLM could not generate corrected code")
        return None

    retry_changes = []
    for raw in raw_changes:
        file_path = raw.get("file_path", "")
        new_content = raw.get("new_content", "")
        description = raw.get("description", "")
        original = original_code.get(file_path, "")
        retry_changes.append(CodeChange(
            file_path=file_path,
            original_content=original,
            new_content=new_content,
            description=description,
        ))

    violations = _validate_changes(retry_changes, config)
    if violations:
        log.info("[retry] Corrected code has safety violations: %s", violations)
        return None

    try:
        apply_changes(retry_changes, repo_root, config)
    except PermissionError:
        return None

    retry_test = run_tests(repo_root)
    log.info("[retry] Tests after corrected code: %s", retry_test.summary())

    # The same gates validate_improvement applies to the first attempt.
    unvalidated = _unvalidated_run_reason(test_before, retry_test)
    if unvalidated:
        log.warning("[retry] Corrected code not validated (%s), reverting", unvalidated)
        revert_changes(retry_changes, repo_root)
        return None

    if test_before.coverage_percent is not None and retry_test.coverage_percent is not None:
        cov_delta = test_before.coverage_percent - retry_test.coverage_percent
        if cov_delta > 1.0:
            log.warning("[retry] Corrected code drops coverage by %.1f%%, reverting", cov_delta)
            revert_changes(retry_changes, repo_root)
            return None

    if (retry_test.failed > test_before.failed or retry_test.errors > test_before.errors
            or lessons.newly_failing(test_before, retry_test)):
        log.warning("[retry] Corrected code still regresses, reverting")
        refused = revert_changes(retry_changes, repo_root)
        if refused:
            return ImprovementResult(
                task=task, changes=retry_changes, test_before=test_before,
                test_after=retry_test, status="failed",
                details=f"Revert refused for: {', '.join(refused)}",
            )
        return None

    if on_event:
        on_event("retry_success", "Retry succeeded -- corrected code passes tests", {
            "tests_passed": retry_test.passed,
        })

    result = ImprovementResult(
        task=task,
        changes=retry_changes,
        test_before=test_before,
        test_after=retry_test,
        status="success",
        details="Succeeded on retry after root cause analysis",
    )
    if usage:
        result.total_usage["prompt_tokens"] = usage.get("prompt_tokens", 0)
        result.total_usage["completion_tokens"] = usage.get("completion_tokens", 0)
    return result


def validate_improvement(
    task: ImprovementTask,
    changes: List[CodeChange],
    repo_root: Path,
    *,
    client: Any = None,
    config: SafetyConfig | None = None,
    model: str = DEFAULT_OPENAI_MODEL,
    on_event: EventCallback = None,
    baseline: Optional[RunnerOutcome] = None,
) -> ImprovementResult:
    """Apply changes, run tests, revert if tests regress.

    `baseline` is a run of the same, unchanged tree from earlier in the
    cycle. Passing it skips a second identical full-suite run: nothing between
    the cycle's analysis step and here writes to the tree.

    If tests regress and client is provided with config.max_retry_on_failure > 0,
    performs root cause analysis and retries once.

    Returns an ImprovementResult with test_before, test_after, and status.
    """
    config = config or SafetyConfig()
    result = ImprovementResult(task=task, changes=changes)

    # Run tests before changes (or reuse the cycle's run of the same tree)
    result.test_before = baseline if baseline is not None else run_tests(repo_root)
    log.info("Tests before: %s", result.test_before.summary())

    # Hard safety gate: if the baseline test run did not actually execute any
    # tests (e.g. a misconfigured runner returning a usage error), we cannot
    # detect regressions -- so refuse to proceed rather than merge unvalidated.
    if result.test_before.total == 0 and not result.test_before.success:
        log.error(
            "Baseline tests did not run (%s); refusing to validate/merge",
            result.test_before.summary(),
        )
        result.details = (
            f"Cannot validate: baseline test run produced no results "
            f"({result.test_before.summary()})"
        )
        result.status = "failed"
        return result

    # Validate safety constraints
    violations = _validate_changes(changes, config)
    if violations:
        log.warning("Safety violations: %s", violations)
        result.details = "; ".join(violations)
        result.status = "failed"
        return result

    # Apply changes
    try:
        apply_changes(changes, repo_root, config)
    except PermissionError as e:
        log.error("Permission denied: %s", e)
        result.details = str(e)
        result.status = "failed"
        return result

    # Run tests after changes
    result.test_after = run_tests(repo_root)
    log.info("Tests after: %s", result.test_after.summary())

    # Check for regression (failures/errors). By name too (lesson 16): one
    # test fixed and another broken leaves the counts where they were.
    new_failures = lessons.newly_failing(result.test_before, result.test_after)
    has_regression = (
        result.test_after.failed > result.test_before.failed
        or result.test_after.errors > result.test_before.errors
        or bool(new_failures)
    )

    # Check for coverage regression (Quality Gate)
    if result.test_before.coverage_percent is not None and result.test_after.coverage_percent is not None:
        cov_delta = result.test_before.coverage_percent - result.test_after.coverage_percent
        if cov_delta > 1.0:
            log.warning("Coverage regression detected: %.1f%% drop", cov_delta)
            result.details = f"Coverage regression: dropped from {result.test_before.coverage_percent}% to {result.test_after.coverage_percent}%"
            refused = revert_changes(changes, repo_root)
            result.status = "failed" if refused else "reverted"
            if refused:
                result.details += f"; revert refused for: {', '.join(refused)}"
            return result

    if has_regression:
        regression_type = "failures" if result.test_after.failed > result.test_before.failed else "errors"
        log.warning(
            "Test regression detected (%s), reverting",
            regression_type,
        )
        refused = revert_changes(changes, repo_root)

        # Attempt retry with root cause analysis
        if client and config.max_retry_on_failure > 0 and not refused:
            log.info("[retry] Attempting root cause analysis and retry...")
            retry_result = _retry_with_root_cause(
                client, task, changes,
                result.test_before, result.test_after,
                config, repo_root, model=model,
                on_event=on_event,
            )
            if retry_result:
                return retry_result
            log.info("[retry] Retry failed, keeping revert")

        if result.test_after.failed > result.test_before.failed:
            result.details = (
                f"Test regression detected: {result.test_before.failed} failures before, "
                f"{result.test_after.failed} after"
            )
        elif new_failures and result.test_after.errors <= result.test_before.errors:
            result.details = (
                f"Test regression detected: newly failing: {', '.join(new_failures[:3])}"
            )
        else:
            result.details = (
                f"New test errors detected: {result.test_before.errors} errors before, "
                f"{result.test_after.errors} after"
            )
        result.status = "reverted"
        if refused:
            result.status = "failed"
            result.details += f"; revert refused for: {', '.join(refused)}"
        return result

    # A hollow or truncated run reports 0 failed / 0 errors (#107).
    unvalidated = _unvalidated_run_reason(result.test_before, result.test_after)
    if unvalidated:
        log.warning("Test run after change not validated (%s), reverting", unvalidated)
        result.details = f"Cannot validate change: {unvalidated}"
        revert_changes(changes, repo_root)
        result.status = "reverted"
        return result

    result.status = "success"
    return result


def _gain_failure(
    task: ImprovementTask, before: Any, after: Any, changes: List[Any], repo_root: Path,
    run: Optional[Callable] = None,
) -> Optional[str]:
    """Why a change that broke nothing still gained nothing, or None.

    Lessons 1 and 3: passing the suite is not the same as gaining something.
    An add_test that adds no test, or a fix_bug whose test passes without the
    fix, is reverted here instead of merged.
    """
    # Lesson 17: no change may delete an existing test (#527 deleted 10).
    # Lesson 16: half a bug fixed is still a bug, and auto-merge would ship it.
    gate = (
        lessons.deleted_tests(changes)
        or lessons.hollow_reason(task.task_type, before, after)
        or lessons.partial_fix_reason(task.task_type, before, after, task.description)
        or lessons.moved_goalposts(task.task_type, before, after, changes)
    )
    if gate is None and task.task_type == "fix_bug":
        gate = lessons.reproduction_failure(changes, repo_root, run, before=before, after=after)
    return gate


# ---------------------------------------------------------------------------
# The multi-step solver in place of plan and generate (config.enable_solver)
# ---------------------------------------------------------------------------

# A job needs a few replies to get anywhere; with fewer left today, wait.
_MIN_SOLVER_REQUESTS = 10


def _failing_tests_task(test_results: RunnerOutcome, history: List[EvaluationRecord]) -> Optional[ImprovementTask]:
    """A red suite is its own task: nobody has to be asked what to work on.

    23 of the 29 cycles in the first bench baseline named no task with failing
    tests in front of them. As fix_bug, not fix_test, because then the tests
    may not be edited. Only while it is new: once an attempt at these files has
    failed this week, identify decides, or one unfixable test would take every cycle.
    """
    files = sorted({d.file for d in test_results.failure_details or [] if d.file})
    if not files:
        return None
    names = ", ".join(files[:3]) + (f" and {len(files) - 3} more files" if len(files) > 3 else "")
    description = f"Fix the code so that the failing tests in {names} pass"
    week_ago = time.time() - 7 * 86400
    if any(r.description == description and r.timestamp > week_ago for r in history):
        return None
    failed = test_results.failed + test_results.errors
    return ImprovementTask(
        task_id=str(uuid.uuid4())[:8], task_type="fix_bug", description=description, target_files=[],
        evidence=f"{failed} failing test(s) on the unchanged code",
    )


def _make_solver(
    client: Any, task: ImprovementTask, repo_root: Path, config: SafetyConfig, model: str, red: bool,
) -> "solver.Solver":
    """The solver for one task, held to this module's gates."""

    def can_write(path: str) -> Optional[str]:
        if _is_path_allowed(path, config):
            return None
        return (f"{path} may not be changed here: only {', '.join(config.allowed_modification_paths)}, "
                f"and never {', '.join(config.forbidden_modification_paths)}")

    def check(path: str, content: str) -> Optional[str]:
        from .policies import validate_import_policy

        if not _is_python_source(path, content):
            return None
        return "; ".join(validate_import_policy(path, content, config)) or None

    def gate(changes: List[Any], before: Any, after: Any, run_on_old_source: Callable) -> Optional[str]:
        proposed = _as_code_changes(changes)
        violations = _validate_changes(proposed, config)
        if violations:
            return "; ".join(violations)
        new = lessons.newly_failing(before, after)
        if new or after.failed > before.failed or after.errors > before.errors:
            return f"these tests passed before your change and fail now: {', '.join(new[:5]) or after.summary()}"
        unvalidated = _unvalidated_run_reason(before, after)
        if unvalidated:
            return unvalidated
        # reproduction_failure swaps the source under repo_root before it calls
        # `run`; the solver's runner brings its own tree, so any directory will do.
        with tempfile.TemporaryDirectory() as empty:
            for c in proposed:
                (Path(empty) / c.file_path).parent.mkdir(parents=True, exist_ok=True)
            return _gain_failure(task, before, after, proposed, Path(empty), run=run_on_old_source)

    if red:
        kind = "fix"
    else:
        kind = "hunt" if task.task_type == "fix_bug" else "change"
    left_today = max(0, config.solver_daily_requests - solver.requests_today())
    return solver.Solver(
        client, getattr(config, "generator_model", None) or model,
        solver.Job(kind, task.description, tuple(task.target_files or ()), task.evidence),
        Workspace(repo_root, can_write, check), gate,
        solver.Settings(
            max_requests=min(config.solver_max_requests, left_today),
            max_tokens=config.solver_max_tokens, tool_mode=config.solver_tool_mode,
            fallback_models=tuple(config.solver_fallback_models or ()),
        ),
    )


class _SolverStep:
    """The solver in the shape the cycle calls: changes and usage, errors told aside."""

    def __init__(self, engine: "solver.Solver", result: ImprovementResult):
        self.engine, self.result = engine, result
        self.claim = ""
        self._counted: Dict[str, int] = {}
        self._ledgered = 0

    def generate(self, on_error: Callable[[str], None]) -> tuple[Optional[List[CodeChange]], Dict[str, int]]:
        return self._take(self.engine.run(), on_error)

    def revise(self, feedback: str, on_error: Callable[[str], None]) -> tuple[Optional[List[CodeChange]], Dict[str, int]]:
        return self._take(self.engine.resume(
            f"The work was reviewed and rejected. Fix every point, with an edit:\n{feedback}"), on_error)

    def _take(self, report: "solver.Report", on_error: Callable[[str], None]):
        self.result.solver = report.stats
        solver.add_requests(report.stats["requests"] - self._ledgered)
        self._ledgered = report.stats["requests"]
        spent = {k: v - self._counted.get(k, 0) for k, v in report.usage.items()}
        self._counted = report.usage
        if not report.solved:
            # "Unproven" when it looked and found nothing to fix: that is about
            # the idea. Anything else is about the machinery (lessons.classify_failure).
            on_error(f"Unproven: the solver {report.reason}" if report.reason.startswith("gave up")
                     else f"Solver stopped: {report.reason}")
            return None, spent
        self.claim = report.claim
        changes = _as_code_changes(report.changes)
        if report.summary:
            changes[0].description = report.summary
        return changes, spent


def _as_code_changes(edits: List[Any]) -> List[CodeChange]:
    return [CodeChange(file_path=e.file_path, original_content=e.original_content, new_content=e.new_content,
                       description=e.description, existed_before=e.existed_before) for e in edits]


def _scope_context(config: SafetyConfig) -> str:
    """The limits a task has to fit, for the identify prompt.

    Without them the model proposed tasks that could never pass: a
    storage_helpers refactor naming 7-9 files against a 3-file cap was
    proposed ~60 times between 2026-09-24 and 09-28, and every attempt spent a
    plan and a generate call before failing.
    """
    return (
        "### Scope limits (a task outside them is rejected unattempted)\n"
        f"- target_files: at most {config.max_changed_files_per_pr} files, counting new ones\n"
        f"- at most {config.max_lines_changed_per_pr} changed lines in total\n"
        f"- never target: {', '.join(config.forbidden_modification_paths)}\n"
        "- a larger change must be split: propose only its first self-contained step"
    )


def _task_scope_violation(task: "ImprovementTask", config: SafetyConfig) -> Optional[str]:
    """Why a proposed task cannot pass _validate_changes, or None if it might."""
    from .policies import is_forbidden_modification_path

    files = list(dict.fromkeys(task.target_files or []))
    forbidden = [f for f in files
                 if is_forbidden_modification_path(f, config.forbidden_modification_paths)]
    if forbidden:
        return f"targets forbidden file(s): {', '.join(forbidden)}"
    if len(files) > config.max_changed_files_per_pr:
        return f"targets {len(files)} files, cap is {config.max_changed_files_per_pr}"
    return None


def _build_failed_attempts_context(history: List[EvaluationRecord], max_entries: int = 5) -> str:
    """Format recent failed/reverted attempts as negative examples for the LLM."""
    failed = [
        r for r in history
        if r.outcome in ("closed", "failed", "reverted")
    ]
    if not failed:
        return ""
    recent = failed[-max_entries:]
    lines = ["### Previously Failed Attempts (DO NOT repeat these)"]
    for r in recent:
        line = f"- [{r.task_type}] {r.description}"
        if r.feedback:
            line += f" -- feedback: {r.feedback[:120]}"
            # Lesson 4: a broken pipeline is not a bad idea. Say which it was,
            # so an edit mismatch is retried smaller instead of abandoned, and
            # a regression is abandoned instead of retried.
            hint = lessons.failure_hint(r.feedback)
            if hint:
                line += f" -- {hint}"
        lines.append(line)
    return "\n".join(lines)


def _build_success_rate_context(history: List[EvaluationRecord]) -> str:
    """Compute per-task_type success rates and format as LLM context."""
    from collections import Counter
    attempts: Counter = Counter()
    successes: Counter = Counter()
    for r in history:
        attempts[r.task_type] += 1
        if r.outcome in ("merged", "success"):
            successes[r.task_type] += 1
    if not attempts:
        return ""
    lines = ["### Task-Type Success Rates (prefer higher rates)"]
    for tt, total in attempts.most_common():
        wins = successes.get(tt, 0)
        pct = int(100 * wins / total)
        lines.append(f"- {tt}: {wins}/{total} ({pct}%)")
    return "\n".join(lines)


def _assemble_feed_context(
    client: Any, state: Dict[str, Any], model: Optional[str] = None, *, auto_merge: bool
) -> str:
    """Build additional context string from feed intelligence state keys.

    With auto-merge on, only the agent's own self-question answers are used.
    The rest derives from community posts, and nothing that ingests untrusted
    external text runs with auto-merge (docs/AGENT-BRIEF.md, #89). Checked here
    because turning a collector off leaves what it already stored in place.
    """
    parts = []

    # Comment mining suggestions
    suggestions = state.get("feed_improvement_suggestions", [])
    if auto_merge:
        suggestions = [s for s in suggestions if str(s.get("post_id", "")).startswith("sq-")]
    if suggestions:
        lines = ["### Feed Improvement Suggestions"]
        for s in suggestions[-10:]:  # last 10
            lines.append(f"- [{s.get('post_title', '')}] {s.get('insight', '')}")
        parts.append("\n".join(lines))
    if auto_merge:
        return "\n\n".join(parts)

    # Engagement scores / topic signals
    scores = state.get("engagement_scores", [])
    if scores:
        lines = [
            "### Community Engagement Signals",
            "HIGH-ENGAGEMENT topics below should be STRONGLY PREFERRED when choosing improvements.",
            "Topics with more replies and upvotes indicate real community interest.",
        ]
        for s in sorted(
            scores,
            key=lambda x: x.get("reply_count", 0) + x.get("upvotes", 0),
            reverse=True,
        )[:10]:
            votes = f"+{s.get('upvotes', 0)}/-{s.get('downvotes', 0)}"
            lines.append(
                f"- {s.get('post_title', '')} ({s.get('reply_count', 0)} replies, {votes}): "
                f"{s.get('topic_signal', '')}"
            )
        parts.append("\n".join(lines))

    # Knowledge base summary
    try:
        from .knowledge_base import load_kb, get_summary
        kb = load_kb()
        if kb.get("entries"):
            summary = get_summary(client, kb=kb, model=model)
            if summary:
                parts.append(f"### Knowledge Base Summary\n{summary}")
    except Exception:
        log.debug("Knowledge base not available for context assembly")

    return "\n\n".join(parts)


class ToolRunner:
    """Helper to execute tools called by the LLM."""
    def __init__(self, repo_root: Path):
        self.repo_root = repo_root
        # The cycle's own run of this same tree. Nothing writes to the tree
        # while tools are on offer, so run_tests need not repeat ~110 s of it.
        self.test_results: Optional[RunnerOutcome] = None

    def _inside_repo(self, file_path: str) -> Path:
        """Resolve a model-supplied read path, refusing anything outside repo_root.

        The path comes straight from the LLM. Joined unchecked, an absolute
        path replaces repo_root outright, ../ walks out of it, and a symlink
        inside the tree can point anywhere -- so the read tools would hand back
        any file the process can open. Resolving follows the symlinks; the
        containment check then judges where the path actually lands.
        """
        if Path(file_path).is_absolute():
            raise PermissionError(
                f"Path is outside the repository boundary: {file_path} is absolute"
            )
        root = self.repo_root.resolve()
        full_path = (self.repo_root / file_path).resolve()
        if full_path != root and root not in full_path.parents:
            raise PermissionError(
                f"Path is outside the repository boundary: {file_path} -> {full_path}"
            )
        return full_path

    def execute(self, name: str, args: dict) -> str:
        if name == "grep_codebase":
            pattern = args.get("pattern", "")
            try:
                import subprocess
                # grep exits 1 when it simply found nothing; only >=2 is a real error.
                proc = subprocess.run(
                    ["grep", "-r", "-n", "--include=*.py", pattern, str(self.repo_root / "src")],
                    text=True, capture_output=True
                )
                if proc.returncode == 0:
                    return proc.stdout or "No matches found."
                if proc.returncode == 1:
                    return "No matches found."
                return f"Error running grep: {proc.stderr.strip()}"
            except Exception as e:
                return f"Error running grep: {e}"
        elif name == "read_file_metadata":
            path = args.get("file_path", "")
            try:
                from .codebase import read_file_raw, extract_code_metadata
                full_path = self._inside_repo(path)
                content = read_file_raw(full_path)
                meta = extract_code_metadata(content, path)
                return str(meta)
            except Exception as e:
                return f"Error reading metadata: {e}"
        elif name == "read_file_content":
            path = args.get("file_path", "")
            try:
                from .codebase import read_file_raw
                return read_file_raw(self._inside_repo(path))
            except Exception as e:
                return f"Error reading file: {e}"
        elif name == "run_tests":
            try:
                from .test_runner import run_tests
                return _format_failure_details(self.test_results or run_tests(self.repo_root))
            except Exception as e:
                return f"Error running tests: {e}"
        elif name == "read_system_logs":
            try:
                from .system import get_service_logs
                return get_service_logs(args.get("lines", 50))
            except Exception as e:
                return f"Error reading logs: {e}"
        elif name == "check_system_health":
            try:
                from .system import get_system_summary
                return get_system_summary()
            except Exception as e:
                return f"Error checking health: {e}"
        return f"Unknown tool: {name}"


# How much a task must resemble the backlog item it was offered before the item
# is considered taken. Calibrated against real history: a genuine restatement of
# the same task scores ~0.83, while two different tasks on neighbouring modules
# ("unit tests for memory" vs "unit tests for backlog") score ~0.60.
# _finalize_backlog also accepts backlog.item_coverage at the same bar, so a
# verbose restatement of the item still counts; the neighbouring pair above
# covers 0.75.
_BACKLOG_MATCH_THRESHOLD = 0.8


# How close a proposed task must be to a COMPLETED one before it is treated as
# already done. Same scale and calibration as _BACKLOG_MATCH_THRESHOLD.
_DUPLICATE_THRESHOLD = 0.8


def _already_completed(task: Any, history: List[EvaluationRecord]) -> Optional[str]:
    """The description of a completed task this one duplicates, or None.

    Deliberately narrow. Broad FTS matching is not usable as this gate: two
    unrelated tasks sharing "test", "parser" and "memory" would score highly and
    real work would be suppressed -- a silent failure, and far worse than the
    duplication it prevents. Only an exact task id or >= 0.8 content-word
    overlap against SUCCEEDED history counts.

    Failed attempts deliberately do not count. A task that failed should be
    retried; discouraging it is the job of the "previously failed" context,
    which advises the model rather than overriding it.
    """
    description = getattr(task, "description", "") or ""
    if not description.strip():
        return None
    from . import backlog as _backlog

    task_id = getattr(task, "task_id", None)
    for record in history:
        if record.outcome not in ("merged", "success"):
            continue
        if task_id and getattr(record, "task_id", None) == task_id:
            return record.description
        if _backlog.content_overlap(description, record.description or "") >= _DUPLICATE_THRESHOLD:
            return record.description
    return None


def _record_cycle_memory(ctx: Dict[str, Any]) -> None:
    """Write the cycle's outcome into memory. Runs on EVERY path.

    This block used to sit at the bottom of the cycle, after PR creation. Four
    of the eleven exits -- no plan (~975), no code (~991), reviewer rejected
    (~1025), validation failed (~1058) -- return before reaching it, so a cycle
    that failed recorded nothing. Measured on production: 544 facts in
    categories `code` and `success` only, and **zero failure facts in five
    months**. The agent has never once recorded why something did not work,
    which is the category it most needs in order to stop retrying it.

    Note what is NOT moved here. `record_improvement` and `_append_learning`
    are already called at all five exits -- duplicated, but not bypassed, so
    hoisting them would be a reordering risk for no correctness gain. Only the
    memory write was actually unreachable, so only it moves.

    Called from a `finally`, so it must not raise: a failure to record must not
    turn a completed cycle into a crashed one.
    """
    task, result = ctx.get("task"), ctx.get("result")
    if task is None or result is None:
        return  # a legitimate skip -- rate limit, open PR, stale streak, dry run
    try:
        from .memory import IndexManager
        memory = IndexManager()
        if result.status == "success":
            for change in result.changes:
                memory.index_file(change.file_path, change.new_content)
            memory.index_success(task.task_id, task.description, result.details or "")
            memory.record_outcome_feedback(task.description, success=True)
        elif result.status in ("failed", "reverted"):
            memory.index_failure(task.task_id, task.description, result.details or "")
            memory.record_outcome_feedback(task.description, success=False)
    except Exception:
        # Warning, not debug: at debug this hid a dead feedback loop for two
        # days (2026-12-08..10, _rebuild_bank raising out of add_fact).
        log.warning("Memory indexing failed", exc_info=True)


_FAILING_TEST_RE = re.compile(r"(tests/[\w./-]+\.py)::(?:[\w.]+::)*(\w*)")


def _backlog_item_blocked(item: Dict[str, Any], config: SafetyConfig, repo_root: Path) -> Optional[str]:
    """Why the agent could never finish this item, or None: all the code it is
    about is in files it may not change."""
    from .policies import is_forbidden_modification_path

    desc = item.get("description", "")
    # The error text of a failing test may name another module (config.py in an
    # ImportError of test_config_schema.py), so there the test's file decides.
    test = _FAILING_TEST_RE.search(desc)
    paths = modules_under_test(test.group(1) if test else desc, [], repo_root)
    if paths and all(is_forbidden_modification_path(p, config.forbidden_modification_paths) for p in paths):
        return f"only the owner may change {', '.join(paths)}"
    return None


def _took_backlog_item(item: Dict[str, Any], task: Any) -> Optional[str]:
    """How sure it is that a task took the offered item: "sure", "likely" or None.

    An item filed for a failing test is mostly boilerplate, so no task restates
    enough of it. There, naming that test is taking the item, and working on
    its test file probably is.
    """
    from . import backlog as _backlog

    item_desc, task_desc = item.get("description", ""), getattr(task, "description", "")
    overlap = max(
        _backlog.content_overlap(item_desc, task_desc),
        _backlog.item_coverage(item_desc, task_desc),
    )
    if overlap >= _BACKLOG_MATCH_THRESHOLD:
        return "sure"
    test = _FAILING_TEST_RE.search(item_desc)
    if test:
        said = f"{task_desc}\n{getattr(task, 'evidence', '')}"
        file, name = test.groups()
        same_file = file in said or file in (getattr(task, "target_files", None) or [])
        if re.search(rf"\b{name}\b", said) if name else same_file:
            return "sure"
        if same_file:
            return "likely"
    return None


def _finalize_backlog(ctx: Dict[str, Any]) -> None:
    """Close out the backlog item this cycle was offered, if it took it.

    `mark_done` and `mark_failed` had zero production callers. An item was
    injected into the prompt as HIGH-PRIORITY and then never resolved, so the
    same head was re-offered every cycle indefinitely.

    The link between the offered item and the task the model came back with is
    not exact -- nothing round-trips an id through the prompt -- so it is
    established by content overlap, and a weak match resolves nothing. Marking
    the wrong item done would silently drop real work from the agenda, which is
    worse than leaving an item open one more cycle.

    `mark_failed` already counts attempts and abandons at three; it is called
    once per failed attempt, not gated on a count here. A proposal the gates
    refused is an attempt too: such a cycle ends with no task, so the item it
    was made for stayed at 0 attempts and was offered again (34 items, 0
    attempts between them, 2026-12-24).

    Runs from a `finally` and must not raise.
    """
    item = ctx.get("backlog_item")
    task, result = ctx.get("task"), ctx.get("result")
    repo_root = ctx.get("repo_root")
    if not item or not item.get("id") or repo_root is None:
        return
    try:
        from . import backlog as _backlog

        item_id = item["id"]
        took = _took_backlog_item(item, task) if task is not None and result is not None else None
        if not took:
            if any(_took_backlog_item(item, refused) for refused in ctx.get("refused", [])):
                _backlog.mark_failed(repo_root, item_id)
            else:
                log.debug("Cycle did not take the offered backlog item")
        elif result.status == "success":
            # Closing the wrong item would drop real work, so only when sure.
            if took == "sure":
                _backlog.mark_done(repo_root, item_id)
        elif result.status in ("failed", "reverted"):
            _backlog.mark_failed(repo_root, item_id)
        # Anything else -- "skipped" (a dry run, improvement.py:1121) or the
        # "pending" default (line 69, still set when an exception escapes the
        # body after the result exists) -- is NOT an attempt and must not count
        # as one. An `else` here meant three dry-run preflights, or three cycles
        # during a backend outage like the three-week agy one in August, would
        # silently abandon a live item. That is the failure this function's own
        # threshold exists to prevent, arriving through the back door.
    except Exception:
        log.debug("Backlog finalisation failed", exc_info=True)


def run_improvement_cycle(
    client: Any,
    state: Dict[str, Any],
    config: SafetyConfig | None = None,
    model: str = DEFAULT_OPENAI_MODEL,
    dry_run: bool = False,
    on_event: EventCallback = None,
) -> Optional[ImprovementResult]:
    """Run a full improvement cycle, and record its outcome whatever happens.

    A thin wrapper so that the memory write has exactly one call site reachable
    from every exit of `_run_improvement_cycle`, including the ones that return
    early and the ones that raise. Adding a twelfth exit to the body below
    cannot reintroduce the bypass; that is the whole point of the split.
    """
    ctx: Dict[str, Any] = {}
    try:
        return _run_improvement_cycle(
            ctx, client, state, config=config, model=model,
            dry_run=dry_run, on_event=on_event,
        )
    finally:
        if ctx.get("solver") is not None:
            ctx["solver"].engine.ws.close()
        _record_cycle_memory(ctx)
        _finalize_backlog(ctx)


_MAX_STALE_ATTEMPTS = 2
_MAX_IDENTIFY_ATTEMPTS = 3
_NAMED_NO_TASK = (
    "Your reply named no task. Reply with exactly one JSON object with keys "
    "task_type, description, target_files, evidence, priority."
)

def _parse_react_answer(content: Optional[str]) -> Optional[Dict[str, Any]]:
    """Parse a ReAct final answer, or None (logged) when there is none."""
    try:
        return llm.parse_json_reply(content)
    except (ValueError, TypeError) as exc:
        log.warning("[improve] ReAct final answer unparseable (%s); starts %r", exc, (content or "")[:200])
        return None


def _tool_args(tool_call: Any) -> Dict[str, Any]:
    """Tool-call arguments; a model may send "" or broken JSON for none."""
    try:
        args = json.loads(tool_call.function.arguments or "{}")
    except ValueError:
        log.warning("[improve] unparseable tool arguments for %s", tool_call.function.name)
        return {}
    return args if isinstance(args, dict) else {}


def _stale_task_type(history: List[Any], now: float) -> Optional[str]:
    """Return the newest task_type whose last attempts made no test progress.

    This used to skip the whole cycle. A skip records nothing, so the newest
    type never changed and the gate held every cycle until the attempts aged
    out of its 7-day window: on 2026-09-24 two fix_bug failures -- a Codex
    quota lockout and a 2500-token generate cap, neither about the task --
    idled every free-model cycle. Callers now steer away from the type.
    """
    # Only attempts that reached the test run count. One that failed before it
    # (no plan, no code, a backend outage) records all-zero before/after
    # counts, which compare equal and read as "no progress" -- which is how a
    # quota lockout and a token cap blocked fix_bug outright.
    def _ran_tests(r: Any) -> bool:
        before = r.test_delta.get("before")
        if not isinstance(before, dict):
            return before is not None and r.test_delta.get("after") is not None
        return sum(v for v in before.values() if isinstance(v, int)) > 0

    recent = [r for r in history if r.timestamp > now - 7 * 86400 and _ran_tests(r)]
    if not recent:
        return None
    last_type = recent[-1].task_type
    streak = [r for r in reversed(recent) if r.task_type == last_type]
    if len(streak) < _MAX_STALE_ATTEMPTS:
        return None
    if all(
        r.test_delta.get("before") == r.test_delta.get("after")
        for r in streak[:_MAX_STALE_ATTEMPTS]
    ):
        return last_type
    return None


def _run_improvement_cycle(
    ctx: Dict[str, Any],
    client: Any,
    state: Dict[str, Any],
    config: SafetyConfig | None = None,
    model: str = DEFAULT_OPENAI_MODEL,
    dry_run: bool = False,
    on_event: EventCallback = None,
) -> Optional[ImprovementResult]:
    """Run a full improvement cycle with tool-calling ReAct loop.

    Populates `ctx` with the task and result as soon as each exists, so the
    caller's `finally` can record the outcome no matter which exit is taken.
    """
    config = config or SafetyConfig()
    repo_root = get_repo_root()
    ctx["repo_root"] = repo_root
    tool_runner = ToolRunner(repo_root)

    # Per-role backend clients. identify/plan run as text/JSON completions; a
    # CLI client returns tool_calls=None so identify cleanly skips the OpenAI
    # ReAct tool-loop and uses the JSON path. generate/review route to their
    # own backends downstream (generate_changes / make_backend_client).
    identify_client = backends.make_backend_client(
        getattr(config, "identify_backend", "openai"), openai_client=client,
        model=getattr(config, "identify_model", None),
    )
    plan_client = backends.make_backend_client(
        getattr(config, "plan_backend", "openai"), openai_client=client,
        model=getattr(config, "plan_model", None),
    )

    def _fire(event_type: str, message: str, data: Dict[str, Any] | None = None) -> None:
        if on_event:
            on_event(event_type, message, data or {})

    _fire("cycle_start", "Starting improvement cycle")

    # Rate limiting
    today_count = improvements_today(repo_root)
    if today_count >= config.max_improvements_per_day:
        log.info("Rate limit reached: %d improvements today (max %d)", today_count, config.max_improvements_per_day)
        _fire("cycle_end", f"Rate limit reached: {today_count}/{config.max_improvements_per_day} today")
        return None

    # Check for open PRs
    open_prs = git_ops.has_open_improvement_prs(repo_root)
    if open_prs is not False:
        # None means the lookup failed; defer rather than risk a second PR for
        # work already in flight.
        reason = (
            "open improvement PRs exist" if open_prs
            else "could not determine whether an improvement PR is open"
        )
        log.info("Skipping improvement: %s", reason)
        _fire("cycle_end", f"Skipped: {reason}")
        return None

    # Stagnation: recent attempts at one task_type made no test progress.
    # Steer identification away from that type instead of skipping the cycle.
    history = load_history(repo_root)
    stale_type = _stale_task_type(history, time.time())
    if stale_type:
        log.info("[improve] Steering away from '%s': recent attempts made no test progress", stale_type)

    use_solver = config.enable_solver is True and not dry_run
    if use_solver and not (jail.available() or jail.inside()):
        # It runs tests the model wrote before the reviewer has seen them.
        log.warning("[improve] enable_solver is on but no jail can be made (install bubblewrap); "
                    "using the one-shot steps")
        use_solver = False
    if use_solver and config.solver_daily_requests - solver.requests_today() < _MIN_SOLVER_REQUESTS:
        log.info("[improve] The solver's requests for today are spent (%d)", config.solver_daily_requests)
        _fire("cycle_end", "Skipped: the solver's requests for today are spent")
        return None

    # Step 1: Understand the codebase
    log.info("[improve] Analyzing codebase...")
    codebase_summary = get_codebase_summary(repo_root)
    test_results = run_tests(repo_root)
    tool_runner.test_results = test_results

    # Step 2: Identify an improvement (with tool support)
    log.info("[improve] Identifying improvements...")
    history_summary = summarize_history(history)
    
    # Inject system awareness
    from .system import get_system_summary
    from .memory import IndexManager
    system_ctx = f"### System Environment\n{get_system_summary()}\n"

    # Inject semantic memory (local HRR -- no API calls)
    memory = IndexManager()
    memory_ctx = memory.retrieve_relevant_context(codebase_summary[:1000])

    additional_context = _assemble_feed_context(
        client, state, model=model, auto_merge=config.enable_auto_merge
    )
    final_ctx = f"{system_ctx}\n{memory_ctx}\n{additional_context}" if additional_context else f"{system_ctx}\n{memory_ctx}"

    # Failure-driven task prioritization
    if test_results.failed > 0 or test_results.errors > 0:
        n_failing = test_results.failed + test_results.errors
        failure_lines = describe_failures(test_results.failure_details or [])
        priority_ctx = (
            f"PRIORITY: There are currently {n_failing} failing tests. "
            f"Prioritize fixing them before any other task type.\n"
            f"Failing tests:\n{failure_lines}"
        )
        final_ctx = f"{priority_ctx}\n\n{final_ctx}"

    baseline_red = test_results.failed > 0 or test_results.errors > 0

    def _identify_gate(candidate: ImprovementTask) -> Optional[str]:
        if candidate.task_type == "fix_test" and not baseline_red:
            # hollow_reason reverts every such change at the end of the cycle:
            # 18 attempts in 2026-12-21..24, none merged.
            return ("no test is failing, so there is nothing for fix_test to fix; use add_test for "
                    "new tests, or fix_bug with a test that fails on the current code")
        if stale_type and candidate.task_type == stale_type:
            return (f"task type '{stale_type}' made no test progress in its last "
                    f"{_MAX_STALE_ATTEMPTS} attempts")
        duplicate_of = _already_completed(candidate, history)
        if duplicate_of is not None:
            return f"already completed: {duplicate_of[:80]}"
        # Lesson 2: done means done, keyed on (file, symbol) because rewording
        # got past _already_completed (content_overlap "fixed" five times,
        # #490..#501). Not while the suite is red, and never for fix_test: a
        # change that broke a function this week has to be fixable this week.
        if baseline_red or candidate.task_type == "fix_test":
            return None
        cooldown = lessons.task_cooldown(
            candidate.task_type, candidate.description, candidate.target_files, history, repo_root,
        )
        return f"cooldown: {cooldown}" if cooldown else None

    # Inject high-priority backlog item if present
    try:
        from . import backlog as _backlog
        for top in _backlog.get_pending(repo_root):
            if top.get("priority", 0) < 8:
                break
            # One item nobody can do used to hold the head: from 2026-12-10 it
            # was a test of a forbidden file, with 33 others behind it.
            blocked = _backlog_item_blocked(top, config, repo_root) or _identify_gate(ImprovementTask(
                task_id="", task_type=top.get("task_type", "fix_bug"),
                description=top.get("description", ""), target_files=[], evidence="",
            ))
            if blocked:
                log.info("[improve] Passing over backlog item %s: %s", top.get("id"), blocked)
                continue
            # Remembered so the epilogue can close it out. Without this the item
            # is offered as HIGH-PRIORITY every cycle forever -- nothing ever
            # called mark_done, which is why "code-aware indexing in MemoryStore"
            # was implemented on 2026-06-27 and again on 2026-08-22, the second
            # time re-implementing a method that already existed (tests 966->966).
            ctx["backlog_item"] = top
            backlog_ctx = (
                f"HIGH-PRIORITY BACKLOG ITEM: [{top.get('task_type', '?')}] "
                f"{top.get('description', '')} (priority={top.get('priority', '?')})"
            )
            final_ctx = f"{backlog_ctx}\n\n{final_ctx}"
            break
    except Exception:
        log.debug("Backlog context injection failed")

    # Inject recent learning history
    recent_learnings = _read_recent_learnings(repo_root)
    if recent_learnings:
        learnings_ctx = f"Recent improvement history (last 20):\n{recent_learnings}"
        final_ctx = f"{final_ctx}\n\n{learnings_ctx}"

    # Written, unit-tested, and never called until now. Without them the model
    # re-proposes work it has already failed at, with no idea it ever tried.
    failed_ctx = _build_failed_attempts_context(history)
    if failed_ctx:
        final_ctx = f"{final_ctx}\n\n{failed_ctx}"
    rates_ctx = _build_success_rate_context(history)
    if rates_ctx:
        final_ctx = f"{final_ctx}\n\n{rates_ctx}"
    # Lessons 2, 5, 6: what is cooling down, which follow-ups are still open,
    # and the numbers the cycle is meant to move. Open issues come from the
    # runner through state, so this module makes no extra gh call.
    open_issues = state.get("open_issues") if isinstance(state.get("open_issues"), list) else None
    owner_ctx = lessons.owner_requests_context(open_issues, config.github_issue_author_allowlist)
    if owner_ctx:
        final_ctx = f"{owner_ctx}\n\n{final_ctx}"
    for lesson_ctx in (
        lessons.cooling_targets_context(history, repo_root),
        lessons.open_followups_context(open_issues, config.github_issue_author_allowlist),
        lessons.scoreboard_context(history, state),
    ):
        if lesson_ctx:
            final_ctx = f"{final_ctx}\n\n{lesson_ctx}"
    final_ctx = f"{final_ctx}\n\n{_scope_context(config)}"
    if stale_type:
        final_ctx = (
            f"{final_ctx}\n\nDo NOT propose a '{stale_type}' task this cycle: the last "
            f"{_MAX_STALE_ATTEMPTS} '{stale_type}' attempts made no test progress. Pick another task type."
        )

    # Lesson 9: a rejected proposal ends the identify attempt, not the cycle.
    # On 2026-12-10 the first two supervised cycles under the cooldown both
    # proposed a cooling target and idled; one more ask, told why, is far
    # cheaper than a wasted 15-minute cycle.
    rejections: List[str] = []
    task: Optional[ImprovementTask] = None
    if use_solver and baseline_red:
        task = _failing_tests_task(test_results, history)
    for identify_attempt in range(1, (0 if task else _MAX_IDENTIFY_ATTEMPTS) + 1):
        ask_ctx = final_ctx
        if rejections:
            ask_ctx = (
                f"{final_ctx}\n\n### Rejected earlier in this cycle -- propose something DIFFERENT\n"
                + "\n".join(f"- {r}" for r in rejections)
            )
        task_data, id_err = llm.identify_improvements(
            identify_client, codebase_summary, test_results.summary(), history_summary,
            model=model, additional_context=ask_ctx
        )

        if id_err:
            log.warning("[improve] LLM error during identification: %s", id_err)
            _fire("failed", f"LLM error: {id_err}")
            if dry_run:
                return None
            # A failed call is not "nothing to do": 43 cycles from 2026-12-14
            # to 2026-12-21 were counted as idle this way. Not recorded in the
            # history, so no task or target is blamed for the gateway.
            return ImprovementResult(
                task=ImprovementTask(
                    task_id="identify", task_type="none",
                    description="(no task: the identify call failed)", target_files=[], evidence="",
                ),
                status="failed",
                details=f"LLM error during identification: {id_err}",
            )
        if not task_data:
            log.info("[improve] Identify attempt %d returned nothing", identify_attempt)
            rejections.append(_NAMED_NO_TASK)
            continue

        # Handle Tool Calls -- multi-step ReAct loop (up to 5 rounds)
        if "_tool_calls" in task_data:
            tool_calls = task_data["_tool_calls"]
            # Continue the conversation the model started. Restarting it from a
            # one-line system prompt dropped the task rules, the codebase summary
            # and the required JSON keys, which a weaker model cannot recover.
            messages = list(task_data.get("_messages") or [
                {"role": "system", "content": "You are a code quality analyst."},
            ]) + [
                {"role": "assistant", "tool_calls": tool_calls}
            ]
            tool_room = llm.MAX_CODE_CONTEXT_TOKENS

            def _run_tools(calls: List[Any]) -> None:
                """Answer each call, within what is left of the shared allowance."""
                nonlocal tool_room
                for tool_call in calls:
                    result = llm.truncate_to_tokens(
                        tool_runner.execute(tool_call.function.name, _tool_args(tool_call)),
                        max(min(tool_room, llm.MAX_CODE_CONTEXT_TOKENS // 2), 500), label="tool result",
                    )
                    tool_room -= llm.estimate_tokens(result)
                    messages.append({
                        "tool_call_id": tool_call.id,
                        "role": "tool",
                        "name": tool_call.function.name,
                        "content": result,
                    })

            _run_tools(tool_calls)

            _MAX_REACT_ROUNDS = 5
            for react_round in range(1, _MAX_REACT_ROUNDS + 2):
                can_look = react_round <= _MAX_REACT_ROUNDS and tool_room > 0
                if can_look:
                    log.info("[improve] ReAct round %d/%d", react_round, _MAX_REACT_ROUNDS)
                    # The tools go with every call: without them the model could
                    # never look twice, and in 945 investigations (2026-12-14..21)
                    # it never did. No JSON mode here, because some gateways
                    # refuse it together with tools; the parser accepts prose.
                    ask: Dict[str, Any] = {"tools": llm.get_tools_definition(), "tool_choice": "auto"}
                else:
                    log.info("[improve] ReAct loop spent its rounds or its reading allowance, forcing final answer")
                    # Force a final answer without tools. Say so: offered no tools,
                    # a model mid-investigation replied with empty content, and
                    # parsing that crashed the whole cycle (2026-09-25 00:29).
                    messages.append({"role": "user", "content": prompts.load_program_section("react_final")})
                    ask = {"response_format": {"type": "json_object"}}
                resp = llm.create_completion(identify_client, model=model, messages=messages, **ask)
                msg = resp.choices[0].message
                if can_look and msg.tool_calls:
                    # More tool calls -- execute and feed results back
                    messages.append({"role": "assistant", "tool_calls": msg.tool_calls})
                    _run_tools(msg.tool_calls)
                    continue
                task_data = _parse_react_answer(msg.content)
                if task_data is not None and resp.usage:
                    task_data["_usage"] = {
                        "prompt_tokens": resp.usage.prompt_tokens,
                        "completion_tokens": resp.usage.completion_tokens,
                        "total_tokens": resp.usage.total_tokens,
                    }
                break

            # Lesson 8: "{}" straight after a tool round is the model losing the
            # thread, not a verdict that nothing needs doing; 57 cycles in the week
            # to 2026-12-10 ended on it. Ask once more in the same conversation,
            # with the tool results still in view and the keys spelled out.
            if task_data is None or names_no_task(task_data):
                log.info("[improve] ReAct answer named no task; asking once more")
                messages.append({"role": "user", "content": prompts.load_program_section("react_final")})
                resp = llm.create_completion(
                    identify_client,
                    model=model,
                    messages=messages,
                    response_format={"type": "json_object"}
                )
                task_data = _parse_react_answer(resp.choices[0].message.content)

        if task_data is None or names_no_task(task_data):
            # A reply that parses but names no task -- "{}", which the attached
            # _usage makes truthy -- became a fix_bug task with no description
            # and no files (#213). It is never planned; it is asked again.
            log.info("[improve] Identify attempt %d named no task", identify_attempt)
            rejections.append(_NAMED_NO_TASK)
            continue
        candidate = ImprovementTask.from_llm_response(task_data)
        reason = _identify_gate(candidate)
        if reason is None:
            task = candidate
            break
        log.info("[improve] Rejected proposal (attempt %d/%d): %s",
                 identify_attempt, _MAX_IDENTIFY_ATTEMPTS, reason)
        _append_learning(
            repo_root,
            f"{_today()} | {candidate.task_type} | {candidate.description[:60]} | duplicate | {reason[:70]}",
        )
        rejections.append(f"[{candidate.task_type}] {candidate.description[:120]} -- rejected: {reason}")
        if not dry_run:
            ctx.setdefault("refused", []).append(candidate)

    if task is None:
        log.info("[improve] No improvements identified (%d proposals rejected)", len(rejections))
        _fire("cycle_end", f"No improvements identified ({len(rejections)} proposals rejected)")
        return None
    ctx["task"] = task

    scope_violation = _task_scope_violation(task, config)
    if scope_violation:
        # Rejected before planning: a task that cannot pass _validate_changes
        # would otherwise spend a plan call and a generate call first, then be
        # proposed again next cycle. Recorded as failed so the next identify
        # prompt lists it under "Previously Failed Attempts".
        log.warning("[improve] Rejected out-of-scope task: %s", scope_violation)
        improvement_result = ImprovementResult(task=task, status="failed",
                                               details=f"Out of scope: {scope_violation}")
        ctx["result"] = improvement_result
        _fire("failed", f"Out of scope: {scope_violation}")
        record_improvement(improvement_result, repo_root, model=model)
        _append_learning(
            repo_root,
            f"{_today()} | {task.task_type} | {task.description[:60]} | failed | "
            f"out of scope: {scope_violation[:60]}",
        )
        return improvement_result

    log.info("[improve] Identified: [%s] %s", task.task_type, task.description)
    _fire("task_identified", f"Task: [{task.task_type}] {task.description}", {
        "task_type": task.task_type,
        "description": task.description,
        "target_files": task.target_files,
    })

    improvement_result = ImprovementResult(task=task)
    ctx["result"] = improvement_result
    if task._usage:
        improvement_result.total_usage["prompt_tokens"] += task._usage.get("prompt_tokens", 0)
        improvement_result.total_usage["completion_tokens"] += task._usage.get("completion_tokens", 0)

    if dry_run:
        improvement_result.status = "skipped"
        log.info("[improve] Dry run -- would proceed with: %s", task.description)
        return improvement_result

    # Step 3: Read target files
    relevant_code = {}
    for file_path in task.target_files:
        full_path = repo_root / file_path
        relevant_code[file_path] = read_file_raw(full_path) if full_path.exists() else ""

    reference = _reference_code(task, relevant_code, repo_root)
    reference_text = _format_reference(reference)
    if reference:
        log.info("[improve] Showing read-only source: %s", ", ".join(reference))

    # Step 4: Plan the improvement
    log.info("[improve] Planning changes...")
    _fire("planning", f"Planning: {task.description[:100]}")
    plan_errors: List[str] = []
    solve: Optional[_SolverStep] = None
    if use_solver:
        # It plans as it goes: no separate call.
        plan, plan_usage = "(made step by step by the solver)", None
        solve = ctx["solver"] = _SolverStep(
            _make_solver(client, task, repo_root, config, model, red=baseline_red and not task.target_files),
            improvement_result)
    else:
        plan, plan_usage = plan_improvement(
            plan_client, task,
            {**relevant_code, **{f"{path} (read-only)": code for path, code in reference.items()}},
            model=model, on_error=plan_errors.append
        )
    if plan_usage:
        improvement_result.total_usage["prompt_tokens"] += plan_usage.get("prompt_tokens", 0)
        improvement_result.total_usage["completion_tokens"] += plan_usage.get("completion_tokens", 0)

    if not plan:
        # Say WHICH failure it was. "no plan generated" masked three weeks of
        # failed agy calls in August 2026 because the two were indistinguishable.
        cause = f" ({plan_errors[0]})" if plan_errors else ""
        log.warning("[improve] Failed to generate plan%s", cause)
        improvement_result.status = "failed"
        improvement_result.details = (
            f"Planning call failed: {plan_errors[0]}" if plan_errors
            else "Failed to generate a concrete implementation plan (model returned nothing)"
        )
        _fire("failed", f"Failed to plan: {task.description[:100]}")
        record_improvement(improvement_result, repo_root, model=model)
        _append_learning(repo_root, f"{_today()} | {task.task_type} | {task.description[:60]} | failed | " + (f"planning call failed: {plan_errors[0][:60]}" if plan_errors else "no plan generated"))
        return improvement_result

    # Step 5: Generate code changes
    log.info("[improve] Generating code changes...")
    _fire("generating", f"Generating code for: {task.description[:100]}")
    gen_errors: List[str] = []
    if solve:
        changes, gen_usage = solve.generate(gen_errors.append)
        if changes and solve.claim:
            # It disproved the claim it was given and proved another bug. That
            # one has to pass the same "done already, or cooling down" check.
            task.evidence = f"Found while checking another claim: {task.description[:300]}"
            task.description = solve.claim
            taken = _identify_gate(task)
            if taken:
                changes = None
                gen_errors.append(f"Unproven: the bug found instead is not to be worked on ({taken})")
    else:
        changes, gen_usage = generate_changes(
            client, task, plan + reference_text, relevant_code, config, model=model, on_error=gen_errors.append
        )
    if gen_usage:
        improvement_result.total_usage["prompt_tokens"] += gen_usage.get("prompt_tokens", 0)
        improvement_result.total_usage["completion_tokens"] += gen_usage.get("completion_tokens", 0)

    if not changes:
        # Same reason as for the plan: "no code generated" hid whether the call
        # failed, was truncated, or answered with nothing.
        cause = f" ({gen_errors[0]})" if gen_errors else ""
        log.warning("[improve] Failed to generate code changes%s", cause)
        improvement_result.status = "failed"
        improvement_result.details = (
            gen_errors[0] if solve and gen_errors
            else f"Generation failed: {gen_errors[0]}" if gen_errors
            else "Failed to generate code changes (model returned nothing)"
        )
        _fire("failed", f"Failed to generate code: {task.description[:100]}")
        record_improvement(improvement_result, repo_root, model=model)
        _append_learning(repo_root, f"{_today()} | {task.task_type} | {task.description[:60]} | failed | " + (f"generation failed: {gen_errors[0][:60]}" if gen_errors else "no code generated"))
        return improvement_result

    # Lesson 3: an edit that leaves every file as it was is not a change. It
    # passed review and the suite, then died at "git commit" with nothing to
    # commit -- five "PR creation failed" cycles on 2026-12-08..09.
    real_changes = lessons.drop_noop_changes(changes, repo_root)
    if not real_changes:
        log.warning("[improve] Generated edit changes nothing")
        improvement_result.status = "failed"
        improvement_result.details = "No-op: the generated edit leaves every file exactly as it was"
        _fire("failed", f"No-op edit: {task.description[:100]}")
        record_improvement(improvement_result, repo_root, model=model)
        _append_learning(repo_root, f"{_today()} | {task.task_type} | {task.description[:60]} | failed | no-op edit")
        return improvement_result
    changes = real_changes
    improvement_result.changes = changes

    # Step 5.5: Peer Review (Consensus)
    if config.reviewer_model:
        log.info("[improve] Requesting peer review from %s...", config.reviewer_model)
        _fire("reviewing", f"Reviewing changes with {config.reviewer_model}")
        
        review_client = backends.make_backend_client(
            getattr(config, "reviewer_backend", "openai"),
            openai_client=client,
            model=config.reviewer_model,
            base_url=getattr(config, "reviewer_base_url", None),
            api_key=getattr(config, "reviewer_api_key", None),
        )
        def _review(candidate_changes: List[CodeChange]) -> Tuple[bool, str]:
            ok, text, usage = llm.review_code_changes(
                review_client,
                {"description": task.description},
                [{"file_path": c.file_path, "new_content": c.new_content, "description": c.description}
                 for c in candidate_changes],
                model=config.reviewer_model
            )
            if usage:
                improvement_result.total_usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
                improvement_result.total_usage["completion_tokens"] += usage.get("completion_tokens", 0)
            return ok, text

        approved, feedback = _review(changes)

        # Lesson 10: a rejection names a concrete defect (program.md's review
        # bar), so one revision that addresses it is worth trying before the
        # whole cycle is thrown away -- 21 reviewer rejections in the week to
        # 2026-12-10, the largest merit failure. The revision is reviewed
        # again under the same bar; nothing about approval is loosened.
        if not approved and "not a rejection" not in (feedback or ""):
            log.info("[improve] Reviewer rejected; revising once with its feedback")
            _fire("revising", f"Revising after review: {(feedback or '')[:100]}")
            if solve:
                revised, revise_usage = solve.revise(feedback or "", gen_errors.append)
            else:
                revised, revise_usage = generate_changes(
                    client, task,
                    f"{plan}{reference_text}\n\n## Reviewer feedback on the previous attempt -- fix every point\n{feedback}",
                    relevant_code, config, model=model, on_error=gen_errors.append,
                )
            if revise_usage:
                improvement_result.total_usage["prompt_tokens"] += revise_usage.get("prompt_tokens", 0)
                improvement_result.total_usage["completion_tokens"] += revise_usage.get("completion_tokens", 0)
            revised = lessons.drop_noop_changes(revised or [], repo_root)
            if revised:
                approved, second = _review(revised)
                if approved:
                    changes = revised
                    improvement_result.changes = changes
                else:
                    feedback = f"{feedback} || after one revision: {second}"

        if not approved:
            log.warning("[improve] Reviewer REJECTED changes: %s", feedback)
            _fire("review_failed", f"Reviewer rejected changes: {feedback[:100]}")
            improvement_result.status = "failed"
            improvement_result.details = f"Reviewer rejection: {feedback}"
            record_improvement(improvement_result, repo_root, model=model)
            _append_learning(repo_root, f"{_today()} | {task.task_type} | {task.description[:60]} | failed | reviewer rejected")
            # For the follow-up only: set after recording, so the history does not
            # read as a run that went from N passing tests to none.
            improvement_result.test_before = test_results
            return improvement_result
        else:
            log.info("[improve] Reviewer approved changes.")
            _fire("review_passed", "Peer review approved changes.")

    # Step 6: Validate (apply, test, revert if needed, retry on regression)
    log.info("[improve] Validating changes...")
    _fire("validating", f"Validating: {task.description[:100]}")
    # Lesson 13: the analysis step already ran the suite on this same tree
    # (identify, plan, generate and review only read), so reuse it -- a third
    # of every cycle's time was a duplicate full-suite run.
    validation_result = validate_improvement(
        task, changes, repo_root,
        # The one-shot retry is for one-shot edits; the solver has had its say.
        client=None if solve else client, config=config, model=model,
        on_event=on_event, baseline=test_results,
    )
    # Merge validation result
    improvement_result.test_before = validation_result.test_before
    improvement_result.test_after = validation_result.test_after
    improvement_result.status = validation_result.status
    improvement_result.details = validation_result.details
    improvement_result.changes = validation_result.changes

    if improvement_result.status == "reverted":
        _fire("reverted", f"Reverted: {task.description[:80]}\n{improvement_result.details}")

    if improvement_result.status == "reverted" and task.task_type == "add_test":
        _offer_failing_test_as_bug(repo_root, improvement_result)

    if improvement_result.status != "success":
        log.warning("[improve] Improvement failed: %s", improvement_result.status)
        record_improvement(improvement_result, repo_root, model=model)
        before_str = improvement_result.test_before.summary() if improvement_result.test_before else "?"
        after_str = improvement_result.test_after.summary() if improvement_result.test_after else "?"
        reason = improvement_result.details[:80] if improvement_result.details else improvement_result.status
        _append_learning(
            repo_root,
            f"{_today()} | {task.task_type} | {task.description[:60]} | {improvement_result.status} | {reason}",
        )
        return improvement_result

    gate = _gain_failure(
        task, improvement_result.test_before, improvement_result.test_after,
        improvement_result.changes, repo_root,
    )
    if gate is not None:
        log.warning("[improve] %s", gate)
        refused = revert_changes(improvement_result.changes, repo_root)
        improvement_result.status = "failed" if refused else "reverted"
        improvement_result.details = gate + (f"; revert refused for: {', '.join(refused)}" if refused else "")
        _fire("reverted", f"Reverted: {task.description[:80]}\n{gate}")
        record_improvement(improvement_result, repo_root, model=model)
        _append_learning(
            repo_root,
            f"{_today()} | {task.task_type} | {task.description[:60]} | {improvement_result.status} | {gate[:80]}",
        )
        return improvement_result

    # Step 7: Create PR
    log.info("[improve] Creating PR...")
    branch_name = git_ops.make_branch_name(task.task_type)
    original_branch = git_ops.current_branch(repo_root)

    try:
        git_ops.create_branch(repo_root, branch_name)
        changed_files = [c.file_path for c in improvement_result.changes]
        commit_msg = f"ouroboros: {task.task_type} - {task.description}"
        git_ops.commit_changes(repo_root, commit_msg, changed_files)
        git_ops.push_branch(repo_root, branch_name)

        pr_body = _build_pr_body(task, improvement_result.changes, improvement_result)
        pr_url = git_ops.create_pr(
            repo_root,
            title=f"[ouroboros] {task.task_type}: {task.description[:60]}",
            body=pr_body,
            base="main",
        )
        improvement_result.pr_url = pr_url
        log.info("[improve] PR created: %s", pr_url)
        _fire("pr_created", f"PR created: {task.description[:80]}\n{pr_url}", {
            "pr_url": pr_url,
            "task_type": task.task_type,
        })

        if config.enable_auto_merge and pr_url:
            log.info("[improve] Attempting auto-merge...")
            if git_ops.auto_merge_pr(repo_root, pr_url):
                _fire("auto_merged", f"Auto-merged: {pr_url}")

    except Exception as exc:
        log.exception("[improve] Failed to create PR")
        improvement_result.status = "failed"
        # Keep git's own words. "PR creation failed" alone hid that the commit
        # had nothing in it, five times running.
        stderr = (getattr(exc, "stderr", "") or "").strip()
        improvement_result.details = "PR creation failed" + (
            f": {stderr.splitlines()[-1][:160]}" if stderr else ""
        )
        _fire("failed", "PR creation failed")
    finally:
        git_ops.checkout_branch(repo_root, original_branch)

    record_improvement(improvement_result, repo_root, model=model)

    # Append to learnings pattern library
    try:
        before_passed = improvement_result.test_before.passed if improvement_result.test_before else "?"
        after_passed = improvement_result.test_after.passed if improvement_result.test_after else "?"
        if improvement_result.status == "success":
            _append_learning(
                repo_root,
                f"{_today()} | {task.task_type} | {task.description[:60]} | success | tests: {before_passed} -> {after_passed}",
            )
        else:
            reason = improvement_result.details[:80] if improvement_result.details else improvement_result.status
            _append_learning(
                repo_root,
                f"{_today()} | {task.task_type} | {task.description[:60]} | {improvement_result.status} | {reason}",
            )
    except Exception:
        log.debug("Failed to append learning entry")

    _fire("cycle_end", f"Cycle complete: {improvement_result.status}")
    return improvement_result


def _offer_failing_test_as_bug(repo_root: Path, result: "ImprovementResult") -> None:
    """Lesson 14: a new test that fails is a bug report until shown otherwise.

    16 regressions in the week to 2026-12-10, 6 of them add_test: a new test
    asserted something the code does not do, and the cycle reverted it and
    forgot. Either the code is wrong -- a real bug, already reproduced -- or
    the test is. Put it on the backlog at the priority the next cycle is
    offered, so it gets decided instead of lost.

    Only when every new failure is in a test file this change wrote; a
    failure elsewhere means the change broke something, not that it found it.
    """
    try:
        after, before = result.test_after, result.test_before
        if after is None or not after.failure_details:
            return
        written = {c.file_path for c in result.changes if lessons._is_test_path(c.file_path)}
        if not written:
            return
        old = {(f.file, f.test_name) for f in (before.failure_details if before else [])}
        new = [f for f in after.failure_details if (f.file, f.test_name) not in old]
        if not new or not all(any(str(f.file or "").endswith(w) or w.endswith(str(f.file or "")) for w in written)
                              for f in new):
            return
        first = new[0]
        description = (
            f"Decide and act on a failing test the agent wrote: {first.file}::{first.test_name} fails with "
            f"{(first.message or '').strip()[:200]!r}. Read the code under test and its docstring. If the code "
            "is wrong, recreate this test and fix the code (the test is the reproduction). If the test's "
            "expectation is wrong, drop it and say why in evidence."
        )
        from . import backlog as _backlog
        _backlog.add_item(repo_root, "fix_bug", description, priority=8, source="failing-new-test")
        log.info("[improve] Failing new test offered as a bug candidate: %s", first.test_name)
    except Exception:
        log.warning("Could not offer the failing test as a bug candidate", exc_info=True)


def _today() -> str:
    """Return today's date as YYYY-MM-DD."""
    return datetime.date.today().isoformat()


def _append_learning(repo_root: Path, entry: str) -> None:
    """Append a one-line learning entry to config/learnings.md, capped at 100 lines."""
    learnings_path = repo_root / "config" / "learnings.md"
    learnings_path.parent.mkdir(parents=True, exist_ok=True)

    existing_lines: List[str] = []
    if learnings_path.exists():
        existing_lines = learnings_path.read_text(encoding="utf-8").splitlines()

    existing_lines.append(entry)

    # Cap at 100 lines (trim oldest from top)
    if len(existing_lines) > 100:
        existing_lines = existing_lines[-100:]

    learnings_path.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")


def _read_recent_learnings(repo_root: Path, n: int = 20) -> str:
    """Read the last n lines from config/learnings.md. Returns empty string if file absent."""
    learnings_path = repo_root / "config" / "learnings.md"
    if not learnings_path.exists():
        return ""
    lines = learnings_path.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[-n:]) if lines else ""


def _build_pr_body(
    task: ImprovementTask,
    changes: List[CodeChange],
    result: ImprovementResult,
) -> str:
    """Build the PR description."""
    lines = [
        "## Autonomous Self-Improvement",
        "",
        f"**Type**: {task.task_type}",
        f"**Task ID**: {task.task_id}",
        "",
        f"### Description",
        task.description,
        "",
        f"### Evidence",
        task.evidence,
        "",
        "### Changes",
    ]

    for change in changes:
        lines.append(f"- `{change.file_path}`: {change.description}")

    lines.extend([
        "",
        "### Test Results",
        f"- **Before**: {result.test_before.summary() if result.test_before else 'N/A'}",
        f"- **After**: {result.test_after.summary() if result.test_after else 'N/A'}",
        "",
        "---",
        "Generated autonomously by Ouroboros self-improvement engine.",
    ])

    return "\n".join(lines)
