"""Outcome tracking for self-improvement attempts."""

import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import git_ops
from .codebase import get_repo_root
from .model_defaults import DEFAULT_OPENAI_MODEL
from .nightcrew.target import for_repo, state_root
from .storage import (
    CycleRecord,
    MetricRecord,
    OuroborosStorage,
    load_json_file,
    update_json_file,
)

log = logging.getLogger(__name__)

# Approximate pricing per 1M tokens (input, output).
MODEL_PRICING: Dict[str, Tuple[float, float]] = {
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-5.4-nano-2026-03-17": (0.20, 1.25),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-3.5-turbo": (0.50, 1.50),
}
_DEFAULT_PRICING = (2.50, 10.00)

HISTORY_FILE = "config/improvement_history.json"
TERMINAL_OUTCOMES = frozenset({"closed", "failed", "merged", "reverted", "skipped"})

# An open improvement PR blocks every later cycle by design, so one that never
# merges stops the agent indefinitely rather than slowing it down: PR #86 sat
# open from 2026-08-27 to 2026-09-11 and cost 224 [skipped_open_pr] cycles with
# nothing in the log to say why. Warn first so a PR waiting on a human review is
# visible, and only close once it is clear nobody is coming.
STALE_PR_WARN_HOURS = 24.0
STALE_PR_CLOSE_HOURS = 72.0


@dataclass
class EvaluationRecord:
    task_id: str
    task_type: str
    description: str
    test_delta: dict = field(default_factory=dict)  # {before: {passed, failed}, after: {passed, failed}}
    pr_url: str = ""
    outcome: str = "pending"  # pending | merged | closed | reverted
    feedback: str = ""
    timestamp: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "EvaluationRecord":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def _history_path(repo_root: Optional[Path] = None) -> Path:
    root = repo_root or get_repo_root()
    return state_root(root) / HISTORY_FILE


def record_improvement(result: "ImprovementResult", repo_root: Optional[Path] = None, model: str = DEFAULT_OPENAI_MODEL) -> None:
    """Append an improvement result to the history file and SQLite storage."""
    from .improvement import ImprovementResult  # avoid circular import

    path = _history_path(repo_root)
    path.parent.mkdir(parents=True, exist_ok=True)

    record = EvaluationRecord(
        task_id=result.task.task_id,
        task_type=result.task.task_type,
        description=result.task.description,
        test_delta={
            "before": {
                "passed": result.test_before.passed if result.test_before else 0,
                "failed": result.test_before.failed if result.test_before else 0,
                "errors": result.test_before.errors if result.test_before else 0,
            },
            "after": {
                "passed": result.test_after.passed if result.test_after else 0,
                "failed": result.test_after.failed if result.test_after else 0,
                "errors": result.test_after.errors if result.test_after else 0,
            },
        },
        pr_url=result.pr_url or "",
        outcome=result.status,
        feedback=result.details or "",
        timestamp=time.time(),
    )
    # Append, rather than load-modify-write the whole file. That read-rewrite
    # was O(total history) per improvement and is what made these files grow
    # into something worth capping.
    #
    # The PR already exists by the time this runs, so a database failure must
    # not lose the record: fall back to the legacy JSON file, which
    # _backfill_history_once will pick up once the database is writable again.
    try:
        _history_storage(repo_root).append_improvement(record.to_dict())
    except Exception:
        log.warning("Could not persist improvement to storage; keeping JSON copy",
                    exc_info=True)
        # Transactional: this is the durability fallback, so a concurrent
        # writer must not drop the record it is meant to be preserving.
        def _append(history: Any) -> None:
            # _load_legacy_history tolerates {}, null, a string or a number as
            # "no history". Appending to one of those raises, and this is the
            # path that exists to keep the record when the database cannot.
            if not isinstance(history, list):
                history = []
            history.append(record.to_dict())
            return history

        update_json_file(path, _append, default=[], replace=True)
        _history_storage(repo_root).mark_migration_pending(_HISTORY_MIGRATION)

    # Persist to SQLite, in the same repo's database as the history record
    try:
        storage = _history_storage(repo_root)
        cycle_id = storage.record_cycle(CycleRecord(
            ts=record.timestamp,
            task_type=record.task_type,
            model=model,
            status=record.outcome,
            description=record.description,
        ))
        
        prompt_tokens = result.total_usage.get("prompt_tokens", 0)
        completion_tokens = result.total_usage.get("completion_tokens", 0)
        if model.endswith(":free"):  # OpenRouter free tier
            input_rate, output_rate = 0.0, 0.0
        else:
            input_rate, output_rate = MODEL_PRICING.get(model, _DEFAULT_PRICING)
        cost = (prompt_tokens / 1_000_000 * input_rate) + (completion_tokens / 1_000_000 * output_rate)
        
        storage.record_metrics(MetricRecord(
            cycle_id=cycle_id,
            tokens_in=prompt_tokens,
            tokens_out=completion_tokens,
            cost=cost
        ))
    except Exception:
        log.exception("Failed to persist metrics to SQLite")


_HISTORY_MIGRATION = "improvement_history_v1"


def _history_storage(repo_root: Optional[Path] = None) -> OuroborosStorage:
    """Storage for the given repo, not just whichever one we started in.

    load_history(tmp_path) has to read tmp_path's database, or a caller
    pointing at another checkout silently gets this one's history.
    """
    if repo_root is None:
        return OuroborosStorage()
    return OuroborosStorage(db_path=state_root(repo_root) / "config" / "ouroboros.db")


def load_history(repo_root: Optional[Path] = None) -> List[EvaluationRecord]:
    """Load improvement history, oldest first.

    Reads SQLite. On the first call after upgrading, the JSON file is
    backfilled into the database; that is idempotent and leaves the file in
    place, so rolling back to the previous version still finds it.
    """
    storage = _history_storage(repo_root)
    if not storage.migration_done(_HISTORY_MIGRATION):
        _backfill_history_once(repo_root)

    return [
        EvaluationRecord.from_dict(d)
        for d in storage.get_improvement_history()
        if isinstance(d, dict)
    ]


def _backfill_history_once(repo_root: Optional[Path]) -> None:
    """Import the legacy JSON history, marking completion only when it all lands.

    A count-based check would treat a partial import as finished: one
    successful insert makes the table non-empty, and the next run would skip
    the records that never made it.
    """
    storage = _history_storage(repo_root)
    data = _load_legacy_history(repo_root)
    if not data:
        storage.mark_migration_done(_HISTORY_MIGRATION)
        return

    imported = 0
    failed = 0
    for record in data:
        if not isinstance(record, dict):
            continue
        try:
            imported += bool(storage.append_improvement(record))
        except Exception:
            failed += 1

    if failed:
        log.warning(
            "Improvement history import incomplete: %d of %d records failed; "
            "will retry", failed, len(data),
        )
        return

    storage.mark_migration_done(_HISTORY_MIGRATION)
    if imported:
        log.info("Imported %d improvement records from JSON into SQLite", imported)


def _load_legacy_history(repo_root: Optional[Path] = None) -> List[dict]:
    """Read the pre-SQLite JSON history file, if it still exists."""
    data = load_json_file(
        _history_path(repo_root),
        default=[],
        error_msg="Corrupt improvement history file, returning empty",
        logger=log,
    )
    if not isinstance(data, list):
        log.warning("Improvement history is not a list, returning empty")
        return []
    return data


def check_pr_outcomes(
    repo_root: Optional[Path] = None,
    enable_auto_merge: bool = False,
) -> List[EvaluationRecord]:
    """Poll open PRs and update their outcomes in history."""
    root = repo_root or get_repo_root()
    target = for_repo(root)
    history = load_history(root)
    updated = False

    for record in history:
        if not record.pr_url or record.outcome in TERMINAL_OUTCOMES:
            continue

        # Extract branch name from PR URL or use task info
        # gh pr view can take a URL directly
        try:
            import subprocess
            result = subprocess.run(
                ["gh", "pr", "view", record.pr_url, "--json", "state", "-q", ".state"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
            state = result.stdout.strip()
            if state == "OPEN" and enable_auto_merge:
                checks_status = git_ops.get_pr_checks_status(root, record.pr_url)
                if checks_status == "pass":
                    log.info("PR %s checks passed; attempting auto-merge", record.pr_url)
                    if git_ops.auto_merge_pr(root, record.pr_url, kind=record.task_type):
                        res = subprocess.run(
                            ["gh", "pr", "view", record.pr_url, "--json", "state", "-q", ".state"],
                            cwd=root,
                            capture_output=True,
                            text=True,
                            check=False,
                            timeout=10,
                        )
                        state = res.stdout.strip()

            # In a repository the agent only looks after, an open PR is a
            # proposal waiting for the owner. It is not closed for waiting.
            if state == "OPEN" and target is None:
                # A PR that never merges does not slow the agent down, it stops
                # it: has_open_improvement_prs gates every later cycle on this
                # one staying open. Warn while a human might still be coming,
                # then close so the agent can make progress again. The branch is
                # left behind, so closing costs nothing that cannot be recovered.
                age_hours = git_ops.get_pr_age_hours(root, record.pr_url)
                if age_hours is not None and age_hours >= STALE_PR_CLOSE_HOURS:
                    if git_ops.close_pr(
                        root,
                        record.pr_url,
                        "Closed automatically: this improvement PR has been open for "
                        f"{age_hours:.0f}h (threshold {STALE_PR_CLOSE_HOURS:.0f}h) and is "
                        "blocking every later self-improvement cycle. The branch is kept "
                        "-- reopen or re-push if this work is still wanted.",
                    ):
                        log.warning(
                            "Closed stale improvement PR %s after %.0fh to unblock "
                            "the improvement cycle", record.pr_url, age_hours,
                        )
                        state = "CLOSED"
                elif age_hours is not None and age_hours >= STALE_PR_WARN_HOURS:
                    log.error(
                        "Improvement PR %s has been open %.0fh and is blocking every "
                        "self-improvement cycle; it will be closed automatically at %.0fh",
                        record.pr_url, age_hours, STALE_PR_CLOSE_HOURS,
                    )

            if state in ("MERGED", "CLOSED"):
                feedback = git_ops.get_pr_feedback(root, record.pr_url)
                if feedback is None:
                    # Marking the record terminal now would stop it ever being
                    # polled again, permanently losing the review text. Leave
                    # it open and pick it up on the next pass.
                    log.info(
                        "PR %s is %s but its feedback could not be fetched; "
                        "leaving it open to retry",
                        record.pr_url,
                        state.lower(),
                    )
                    continue
                if target is not None and state == "MERGED":
                    from .nightcrew import permissions
                    sha = git_ops.get_merge_commit(root, record.pr_url)
                    if not sha:
                        continue  # without it an undo could not be noticed; retry
                    permissions.record_merged(target, record.task_type, record.pr_url, sha)
                record.outcome = state.lower()
                record.feedback = feedback
                # Update the one row rather than rewriting every record.
                _history_storage(root).update_improvement(
                    record.task_id, record.timestamp, record.to_dict()
                )
                updated = True
                log.info("PR %s outcome updated: %s", record.pr_url, record.outcome)
        except Exception:
            log.debug("Could not check PR status for %s", record.pr_url)

    if updated:
        log.debug("PR outcomes updated in storage")

    return history


def improvements_today(repo_root: Optional[Path] = None) -> int:
    """Count improvements attempted in the last 24 hours."""
    history = load_history(repo_root)
    cutoff = time.time() - 86400
    return sum(1 for r in history if r.timestamp > cutoff)


def summarize_history(history: List[EvaluationRecord]) -> str:
    """Produce an LLM-consumable summary of past improvement attempts."""
    if not history:
        return "No previous improvement attempts."

    recent = history[-10:]
    lines = ["# Recent Improvement History\n"]
    for r in recent:
        delta = ""
        if r.test_delta:
            before = r.test_delta.get("before", {})
            after = r.test_delta.get("after", {})
            delta = f" (tests: {before.get('passed', 0)}p/{before.get('failed', 0)}f -> {after.get('passed', 0)}p/{after.get('failed', 0)}f)"
        lines.append(
            f"- [{r.outcome}] {r.task_type}: {r.description}{delta}"
        )
        if r.feedback:
            lines.append(f"  Feedback: {r.feedback}")

    return "\n".join(lines)
