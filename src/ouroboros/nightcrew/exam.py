"""Let the improvement pipeline sit a repository's exam.

Each task is the production cycle, unchanged, pointed at a snapshot of the
repository as it was when the bug was still there: same runner, same gates,
same sandboxed tests. Only what leaves the machine is stubbed. Scoring ignores
the cycle's own verdict and its edits to tests: its source change goes onto a
fresh snapshot, and must pass everything the known-good fix passes.

A sealed run writes its result to the permission ledger. Practice never does.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence
from unittest import mock

from . import mine, permissions
from . import target as crew
from .onboard import SLOW_SUITE_SECONDS
from .target import Target, TargetError

log = logging.getLogger(__name__)

# The cycle's own words when the gateway, not the pipeline, ended it.
_NOT_THE_PIPELINE = ("budget spent", "429", "AuthenticationError", "PermissionDenied")


class BudgetSpent(RuntimeError):
    pass


@dataclass
class Result:
    target: str
    kind: str
    split: str
    exam_id: str
    rows: List[Dict[str, Any]] = field(default_factory=list)
    tasks: int = 0
    requests: int = 0
    earned: Optional[str] = None  # why it does not earn merging; "" if it does

    def totals(self) -> Dict[str, Any]:
        rows = [r for r in self.rows if not r.get("invalid")]
        return {
            "split": self.split, "exam_id": self.exam_id, "tasks": self.tasks, "scored": len(rows),
            "solved": sum(r["solved"] for r in rows),
            "would_merge": sum(r["would_merge"] for r in rows),
            "wrong": sum(r["would_merge"] and not r["solved"] for r in rows),
            "requests": self.requests,
        }

    def summary(self) -> str:
        t = self.totals()
        lines = [f"{self.target}, {self.kind}, {self.split}: solved {t['solved']} of {t['scored']} scored "
                 f"({t['tasks']} tasks, {t['requests']} requests)",
                 f"would have merged {t['would_merge']}, of which wrong {t['wrong']}"]
        if self.split == "sealed":
            lines.append(f"does not earn merging: {self.earned}" if self.earned
                         else "earns merging, once the owner allows it")
        else:
            lines += [f"  {r['id']}: {'solved' if r['solved'] else 'not solved'} ({r['status']})" for r in self.rows]
        return "\n".join(lines)


def _snapshot_repo(tree: Path) -> None:
    """Make a snapshot a repository of one commit: the cycle needs git."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_AUTHOR_NAME": "exam", "GIT_AUTHOR_EMAIL": "exam@localhost",
           "GIT_COMMITTER_NAME": "exam", "GIT_COMMITTER_EMAIL": "exam@localhost"}
    for args in (["init", "-q", "-b", "main"], ["add", "-A", "-f"], ["commit", "-q", "--no-verify", "-m", "snapshot"]):
        subprocess.run(["git", *args], cwd=tree, check=True, capture_output=True, env=env)


@contextlib.contextmanager
def _as_target(target: Target, home: Path) -> Iterator[None]:
    """Point this process at a snapshot, and put it back afterwards."""
    with mock.patch.dict(os.environ, {crew.STATE_HOME_ENV: str(home)}):
        replace(target, state_dir=str(crew.state_dir_for(target.root_path)),
                name=crew.slug(target.root_path)).save()
        with mock.patch.dict(os.environ, {crew.TARGET_ENV: target.root}):
            yield


def _run_cycle(client: Any, take_request: Any) -> Dict[str, Any]:
    """One production cycle on the active target, with nothing leaving the machine."""
    from .. import git_ops, improvement_runner, llm

    seen: Dict[str, Any] = {}
    real_cycle, real_call = improvement_runner.run_improvement_cycle, llm._create_completion_once

    def cycle(*args: Any, **kwargs: Any) -> Any:
        seen["result"] = real_cycle(*args, **kwargs)
        return seen["result"]

    def call(*args: Any, **kwargs: Any) -> Any:
        take_request()
        return real_call(*args, **kwargs)

    patches = [mock.patch.object(git_ops, name, return_value=value) for name, value in (
        ("pull_latest", False), ("has_open_improvement_prs", False), ("create_branch", None),
        ("commit_changes", None), ("push_branch", None), ("checkout_branch", None),
        ("create_pr", "exam://pr"), ("auto_merge_pr", False), ("list_open_issues", None),
        ("create_issue", ""), ("close_issue", False))]
    patches += [mock.patch.object(improvement_runner, "check_pr_outcomes", return_value=[]),
                mock.patch.object(improvement_runner, "_send_notification"),
                mock.patch.object(improvement_runner, "run_improvement_cycle", cycle),
                mock.patch.object(llm, "_create_completion_once", call)]
    if client is not None:
        patches.append(mock.patch.object(llm, "make_runner_client", return_value=client))
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        run = improvement_runner.run_scheduled_self_improvement(force=True)
    result = seen.get("result")
    return {"status": run.status, "message": run.message or "",
            "kind": result.task.task_type if result is not None else "",
            "files": [c.file_path for c in result.changes] if result is not None else []}


def _sit_one(target: Target, kind: str, task: mine.Task, test_patch: str, fix: str,
             client: Any, take_request: Any) -> Dict[str, Any]:
    paths: Sequence[str] = () if target.suite_seconds <= SLOW_SUITE_SECONDS else task.test_files
    bench = mine.Bench(replace(target, known_failing=()), suite_timeout=max(120, int(target.suite_seconds * 4)))
    with tempfile.TemporaryDirectory(prefix="nightcrew-exam-") as tmp:
        base = Path(tmp)
        bench.snapshot(task.parent, base / "gold", test_patch, fix)
        gold = bench.run(base / "gold", paths)
        good = gold.ids("passed")

        # What fails even with the right fix is this machine's doing. Shown to
        # the agent it would be the "failing test" it went after instead.
        sitting = replace(target, root=str(base / "repo"), base_branch="main", generated=(),
                          known_failing=tuple(sorted(set(gold.outcomes) - good - gold.ids("skipped"))))
        bench.snapshot(task.parent, base / "repo", test_patch)
        _snapshot_repo(base / "repo")
        with _as_target(sitting, base / "state"):
            row = {"id": task.id, **_run_cycle(client, take_request)}
        sources = [f for f in row["files"] if not mine.detect.is_test_path(f)]
        crew.git(base / "repo", "add", "-A", "-f", check=False)
        patch = crew.git(base / "repo", "diff", "--cached", "--binary", "HEAD", "--", *sources) if sources else ""

        applied = bench.snapshot(task.parent, base / "score", test_patch, patch)
        passed = bench.run(base / "score", paths).ids("passed") if applied and patch else set()
    row["solved"] = bool(good) and good <= passed
    row["would_merge"] = (row["status"] == "success" and row["kind"] == kind
                          and permissions._is_what_it_says(kind, row["files"]))
    row["invalid"] = not good or (not row["solved"] and any(s in row["message"] for s in _NOT_THE_PIPELINE))
    return row


def sit(target: Target, kind: str = "fix_bug", split: str = "practice", *, only: Sequence[str] = (),
        max_requests: int = 100, client: Any = None) -> Result:
    """Run the pipeline over an exam. `client` replaces the configured model."""
    if kind != "fix_bug":
        raise TargetError(f"the pipeline can only be examined on fix_bug, not {kind}")
    if split == "sealed" and only:
        raise TargetError("the sealed tasks are sat together or not at all")
    if client is None and not (Path.home() / ".config" / "moltbook" / "agent.json").exists():
        raise TargetError("no model configured: needs ~/.config/moltbook/agent.json (config/agent.json "
                          "is the committed copy) and LLM_API_KEY")
    exam = mine.Exam(target.state_path)
    result = Result(target.name, kind, split, exam.read_manifest()["exam_id"])

    def take_request() -> None:
        if result.requests >= max_requests:
            raise BudgetSpent(f"exam request budget spent ({max_requests})")
        result.requests += 1

    tasks = [t for t in exam.tasks(split, f"exam {kind}") if not only or t[0].id in only]
    result.tasks = len(tasks)
    for task, test_patch, fix in tasks:
        if result.requests >= max_requests:
            log.warning("Request budget spent; %d tasks not sat", len(tasks) - len(result.rows))
            break
        result.rows.append(_sit_one(target, kind, task, test_patch, fix, client, take_request))
    totals = result.totals()
    if split == "sealed":
        # An exam cut short is not a result: the tasks left over may be the hard ones.
        result.earned = (f"only {totals['scored']} of {totals['tasks']} tasks could be scored"
                         if totals["scored"] < totals["tasks"] else "")
        if not result.earned:
            result.earned = permissions.record_exam(target, kind, totals) or ""
    out = target.state_path / "exam" / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{int(time.time())}-{kind}-{split}.json").write_text(json.dumps(
        {**totals, "earned": result.earned, "rows": result.rows if split == "practice" else []}, indent=2) + "\n")
    return result
