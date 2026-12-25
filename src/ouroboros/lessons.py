"""What the improvement cycle has learned about its own work.

Lessons written down after reading 100 cycles of production history
(2026-12-08..10: 24 successes, 55 failures, 18 reverts):

1. Prove a bug before fixing it. `content_overlap` was "fixed" five times for a
   ZeroDivisionError that an early return already prevented (#490..#501). A
   fix_bug change must carry a test that fails without the fix.
2. Know when something is done. Rewording a task got it past the 0.8
   description-overlap dedup, so the same function was targeted again and
   again. Work is keyed on (file, symbol) and cools down for a week.
3. Count only real gains. #499, "Create tests/test_holographic.py with correct
   unit tests ...", merged as one line: `import logging`. 15 of 24 "successes"
   left the test count where it was. An add_test change that adds no passing
   test, or a change that changes nothing, is not a success.
4. Tell a broken pipeline from a bad idea. EditMismatch, truncated replies and
   a commit with nothing in it are failures of the machinery, not of the task.
5. Close your own loop: follow-up issues are closed when the work lands, and
   no longer filed for failures that track nothing.
6. Aim at numbers that matter (cycle success rate, mechanical failure share,
   Moltbook reception) instead of only adding tests.

(7, the silence watchdog, lives in .github/workflows/watchdog.yml: an agent
that has stopped cannot report that it has stopped.)

This module is in `forbidden_modification_paths`: these gates decide what
counts as a success, so the agent must not be the one to edit them.
"""

from __future__ import annotations

import ast
import logging
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .nightcrew import target as crew

log = logging.getLogger(__name__)

COOLDOWN_SECONDS = 7 * 86400
MAX_FAILURES_PER_TARGET = 3
REPRO_TIMEOUT_SECONDS = 120

SUCCESS_OUTCOMES = ("success", "merged")
FAILURE_OUTCOMES = ("failed", "reverted", "closed")

# ---------------------------------------------------------------------------
# Lesson 4: failure taxonomy
# ---------------------------------------------------------------------------

# (label, kind, pattern). First match wins. "mechanical" means the pipeline
# broke, not the idea; "merit" means the change itself was wrong or worthless.
_FAILURE_RULES: Tuple[Tuple[str, str, "re.Pattern[str]"], ...] = tuple(
    (label, kind, re.compile(pattern, re.IGNORECASE))
    for label, kind, pattern in (
        ("no-op", "merit", r"^No-op\b"),
        ("unproven", "merit", r"^Unproven\b"),
        ("hollow", "merit", r"^Hollow\b"),
        ("partial", "mechanical", r"^Partial fix\b"),
        ("moved-goalposts", "merit", r"^Moved the goalposts\b"),
        ("deleted-tests", "merit", r"^Deleted tests\b"),
        ("edit-mismatch", "mechanical", r"EditMismatch|SEARCH block"),
        ("empty-reply", "mechanical", r"EmptyChanges|model returned nothing|no code generated|no plan generated"),
        ("truncated", "mechanical", r"TruncatedResponse|max_tokens|finish_reason=length"),
        ("llm-error", "mechanical", r"Planning call failed|Generation failed|rate.?limit|\b429\b|timed? ?out|APIError|LLM error"),
        ("pr-creation", "mechanical", r"PR creation failed"),
        ("review-unread", "mechanical", r"not a rejection"),
        ("too-big", "mechanical", r"Too many lines changed|Too many files|targets \d+ files, cap"),
        ("out-of-scope", "merit", r"Out of scope|forbidden"),
        ("reviewer", "merit", r"Reviewer rejection|reviewer rejected"),
        ("regression", "merit", r"Test regression|New test errors|Coverage regression|Cannot validate"),
    )
)


def classify_failure(details: Optional[str]) -> Tuple[str, str]:
    """(label, kind) for a failure's details; kind is mechanical|merit|unknown."""
    text = (details or "").strip()
    for label, kind, pattern in _FAILURE_RULES:
        if pattern.search(text):
            return label, kind
    return "other", "unknown"


_MECHANICAL_ADVICE = {
    "edit-mismatch": "the edit did not apply; retry only as a smaller edit to fewer, shorter regions",
    "empty-reply": "the model returned no edit; retry only with a narrower, more concrete description",
    "truncated": "the reply hit the token cap; retry only as a much smaller change",
    "llm-error": "the backend failed; the idea itself was never tested",
    "pr-creation": "the commit or PR step failed; usually the change was empty",
    "too-big": "split it: propose only the first self-contained step",
    "partial": "it fixed only some of the failing tests in scope; retry with every one of them in scope",
}


def failure_hint(details: Optional[str]) -> str:
    """One line telling the identify step how to read a past failure."""
    label, kind = classify_failure(details)
    if kind == "mechanical":
        return f"mechanical failure ({label}): {_MECHANICAL_ADVICE.get(label, 'the pipeline broke, not the idea')}"
    if kind == "merit":
        return f"failed on merit ({label}): do not retry the same approach"
    return ""


# ---------------------------------------------------------------------------
# Lesson 2: what a task targets, and when that target is cooling down
# ---------------------------------------------------------------------------

_PATH_RE = re.compile(r"\b((?:src|tests)/[\w./-]+?\.py)\b")
_IDENT_PATTERNS = (
    re.compile(r"`([A-Za-z_][\w.]*)(?:\(\))?`"),
    re.compile(r"\b([A-Za-z_]\w*)\("),
    re.compile(r"\b(?:function|method|class)\s+`?([A-Za-z_]\w*)"),
    re.compile(r"\b([A-Za-z_]\w*)`?\s+(?:function|method)\b"),
)

Target = Tuple[str, Optional[str]]


def _paths_in(text: str) -> Set[str]:
    return set(_PATH_RE.findall(text or ""))


def _identifiers_in(text: str) -> Set[str]:
    found: Set[str] = set()
    for pattern in _IDENT_PATTERNS:
        for raw in pattern.findall(text or ""):
            name = raw.rsplit(".", 1)[-1]
            if len(name) >= 3 and name != "py":
                found.add(name)
    return found


def _defines(source: str, name: str) -> bool:
    pattern = rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(name)}\b"
    return re.search(pattern, source, re.MULTILINE) is not None


def task_targets(description: str, target_files: Iterable[str], repo_root: Path) -> Set[Target]:
    """The (file, symbol) pairs a task is about.

    A symbol counts only if it is defined in one of the task's files, so prose
    words never become targets. A test-file task naming no symbol is keyed on
    the file alone: "add tests to tests/test_holographic.py" reworded eight
    ways is still one target.

    Only when the task has no symbol target, though. A fix that names its
    function and lists the test file it must change (as a fix_bug has to) is
    about the function: keyed on the bare test file too, it matched every
    change to that file in the last week, and 225 proposals in 2026-12-14..21
    were rejected that way (tests/test_backends.py alone 41 times).
    """
    files = set(target_files or []) | _paths_in(description)
    names = _identifiers_in(description)
    targets: Set[Target] = set()
    bare_test_files: List[str] = []
    for f in sorted(files):
        path = repo_root / f
        try:
            source = path.read_text(encoding="utf-8") if path.is_file() else ""
        except OSError:
            source = ""
        hits = {n for n in names if source and _defines(source, n)}
        if hits:
            targets.update((f, n) for n in hits)
        elif f.startswith("tests/"):
            bare_test_files.append(f)
    if not targets:
        targets.update((f, None) for f in bare_test_files)
    return targets


# More ways a description writes a name: path.py::name, name in path.py, and
# anything shaped like code (snake_case, _private, CamelCase).
_CODE_NAME_PATTERNS = (
    re.compile(r"::([A-Za-z_]\w*)"),
    re.compile(r"\b([A-Za-z_]\w*)`? in `?src/"),
    re.compile(r"\b(_\w+|[A-Za-z]\w*_\w+|[A-Z]\w*[a-z][A-Z]\w*|[A-Z]{2,}[a-z]\w*)\b"),
)
# Where a description stops saying what it changes and starts saying how or why.
_CLAUSE_END = re.compile(
    r"\b(?:so|when|where|whose|which|that|because|since|instead|to|by|if|after|before|while|with|using|from|via|"
    r"into|mirroring|currently|today|asserting)\b|[.;:](?=\s|$)|\s--\s|\u2014", re.IGNORECASE)
_EXCEPTION_NAME = re.compile(r"(?:Error|Exception|Warning)$")

Definitions = Callable[[str], Set[str]]


def _definitions(repo_root: Path) -> Definitions:
    """A reader of the names each file defines; every file is read once."""
    cache: Dict[str, Set[str]] = {}

    def of(file: str) -> Set[str]:
        if file not in cache:
            path = repo_root / file
            try:
                source = path.read_text(encoding="utf-8") if path.is_file() else ""
            except OSError:
                source = ""
            cache[file] = set(re.findall(r"^\s*(?:async\s+)?(?:def|class)\s+(\w+)", source, re.MULTILINE))
        return cache[file]

    return of


def task_subjects(description: str, target_files: Iterable[str], defined_in: Definitions) -> Set[Target]:
    """The (file, symbol) pairs a task is about, as opposed to those it mentions.

    They are the names from the first one up to the end of its clause: "Fix
    `_run_agy` in src/... so its log is deleted when `CLIBackendError` is
    raised" is about _run_agy. An exception class is the subject only when
    nothing else is named. Against the functions 63 merged changes really
    edited (2026-11-20..12-24) this finds one in 46; task_targets finds 25.
    """
    text = description or ""
    names = _identifiers_in(text)
    for pattern in _CODE_NAME_PATTERNS:
        names.update(n for n in pattern.findall(text) if len(n) >= 3)
    where = {n: [f for f in sorted(set(target_files or []) | _paths_in(text)) if n in defined_in(f)] for n in names}
    known = [n for n in names if where[n]]
    known = [n for n in known if not _EXCEPTION_NAME.search(n)] or known
    # A module's own name (backlog.py) is not a mention of a function.
    found = sorted((m.start(), m.end(), n) for n in known
                   for m in re.finditer(rf"\b{re.escape(n)}\b(?!\.py)", text))
    if not found:
        return set()
    end = _CLAUSE_END.search(text, found[0][1])
    return {(f, n) for start, _, n in found if end is None or start < end.start() for f in where[n]}


def _mentions(text: str, target: Target) -> bool:
    file, symbol = target
    text = text or ""
    if file not in text:
        return False
    if symbol is None:
        return True
    return re.search(rf"\b{re.escape(symbol)}\b", text) is not None


def _label(target: Target) -> str:
    return f"{target[0]}::{target[1]}" if target[1] else target[0]


def _recent(history: Sequence[Any], now: float) -> List[Any]:
    return [r for r in history if (getattr(r, "timestamp", 0) or 0) > now - COOLDOWN_SECONDS]


def target_cooldown(
    targets: Set[Target], history: Sequence[Any], now: Optional[float] = None,
) -> Optional[str]:
    """Why these targets must be left alone this week, or None.

    Changed successfully in the last 7 days: done. Failed
    MAX_FAILURES_PER_TARGET times: stop for a week. Mechanical failures count
    too; three edit mismatches on one function say the task is the wrong
    size, which is still a reason to move on.
    """
    if not targets:
        return None
    now = time.time() if now is None else now
    recent = _recent(history, now)
    for target in sorted(targets, key=_label):
        reason = _used_up(target, [r for r in recent if _mentions(getattr(r, "description", ""), target)])
        if reason:
            return reason
    return None


def _used_up(target: Target, attempts: Sequence[Any]) -> Optional[str]:
    """Why a week's attempts at a target rule out another, or None."""
    if any(r.outcome in SUCCESS_OUTCOMES for r in attempts):
        return f"{_label(target)} was already changed successfully in the last 7 days"
    failed = [r for r in attempts if r.outcome in FAILURE_OUTCOMES]
    if len(failed) >= MAX_FAILURES_PER_TARGET:
        return f"{_label(target)} failed {len(failed)} times in the last 7 days"
    return None


# Work that never claimed to fix the function's behaviour, so a bug fix to the
# same function does not repeat it.
_NOT_A_FIX = {"add_test", "refactor", "improve_docs"}


def _attempts_by_subject(recent: Sequence[Any], defined_in: Definitions) -> Dict[Target, List[Any]]:
    out: Dict[Target, List[Any]] = {}
    for r in recent:
        for target in task_subjects(getattr(r, "description", ""), (), defined_in):
            out.setdefault(target, []).append(r)
    return out


def task_cooldown(
    task_type: str, description: str, target_files: Iterable[str], history: Sequence[Any],
    repo_root: Path, now: Optional[float] = None,
) -> Optional[str]:
    """Why a proposed task repeats this week's work, or None.

    Any name in a task that is cooling down blocks it (target_cooldown), with
    one exception. A bug fix is blocked only if the function it is about is
    cooling as well, from work that could have fixed it. At least 18 fixes
    were turned away in 2026-12-18..24 without that: 12 because they mentioned
    CLIBackendError, 6 because the function had just been tested or
    refactored. The exception only lets fixes through, so nothing is blocked
    now that was not before, and a fix still has to prove its bug
    (reproduction_failure).
    """
    files = list(target_files or [])
    now = time.time() if now is None else now
    named = target_cooldown(task_targets(description, files, repo_root), history, now)
    # A task that changes only tests is not a fix, whatever its label (#727).
    if named is None or task_type != "fix_bug" or all(_is_test_path(f) for f in files or _paths_in(description)):
        return named
    defined_in = _definitions(repo_root)
    subjects = task_subjects(description, files, defined_in)
    if not subjects:
        return named
    attempts = _attempts_by_subject(_recent(history, now), defined_in)
    for target in sorted(subjects, key=_label):
        reason = _used_up(target, [r for r in attempts.get(target, []) if r.task_type not in _NOT_A_FIX])
        if reason:
            return reason
    return None


def cooling_targets_context(
    history: Sequence[Any], repo_root: Path, now: Optional[float] = None,
) -> str:
    """Every target task_cooldown refuses, for the identify prompt.

    All of them: the list used to stop at 40, and of the 127 refusals of
    2026-12-18..21 the journal can reproduce, 78 were for a target it left out. Grouped
    by file to stay short: 4,800 characters for that week, against 3,600 for 40.
    """
    now = time.time() if now is None else now
    recent = _recent(history, now)
    defined_in = _definitions(repo_root)
    attempts: Dict[Target, List[Any]] = {}
    for r in recent:
        text = getattr(r, "description", "") or ""
        words = {w for w in re.findall(r"\w+", text) if len(w) >= 3}
        for file in _paths_in(text):
            # A test file is listed whole: whatever cools a name in it cools it too.
            for name in (None,) if file.startswith("tests/") else words & defined_in(file):
                attempts.setdefault((file, name), []).append(r)
    cooling = {t for t, tried in attempts.items() if _used_up(t, tried)}
    if not cooling:
        return ""
    fixes = _attempts_by_subject([r for r in recent if r.task_type not in _NOT_A_FIX], defined_in)
    fixable = {t for t in cooling if t[1] and not _used_up(t, fixes.get(t, []))}

    def grouped(targets: Set[Target]) -> List[str]:
        by_file: Dict[str, List[str]] = {}
        for file, name in sorted((t for t in targets if t[1]), key=_label):
            by_file.setdefault(file, []).append(name)
        return [f"- {file}::{', '.join(names)}" for file, names in by_file.items()]

    lines = ["### Cooling down (do NOT target these; a task on them is skipped unattempted)"]
    lines += grouped(cooling - fixable)
    if fixable:
        lines.append("Cooling down for everything but a fix_bug, which may still target these:")
        lines += grouped(fixable)
    files = sorted(file for file, name in cooling if name is None)
    if files:
        lines.append("Test files cooling down (add no more tests to them; a fix_bug that names its function may list them):")
        lines.append(f"- {', '.join(files)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Lesson 3: real gains only
# ---------------------------------------------------------------------------

def drop_noop_changes(changes: List[Any], repo_root: Path) -> List[Any]:
    """The changes that would actually change a file on disk."""
    real = []
    for change in changes:
        path = repo_root / change.file_path
        try:
            current = path.read_text(encoding="utf-8") if path.is_file() else None
        except OSError:
            current = None
        if current is None or current != change.new_content:
            real.append(change)
    return real


def _count(outcome: Any, attr: str) -> int:
    return int(getattr(outcome, attr, 0) or 0) if outcome is not None else 0


def hollow_reason(task_type: str, before: Any, after: Any) -> Optional[str]:
    """Why a validated change gained nothing, or None if it gained something.

    Only for the types whose gain is countable. refactor and improve_docs
    legitimately keep the test count; fix_bug is judged by reproduction.
    """
    b_pass, a_pass = _count(before, "passed"), _count(after, "passed")
    if task_type in ("add_test", "add_feature") and a_pass <= b_pass:
        what = "adds no passing test" if task_type == "add_test" else "ships without a test that exercises it"
        return f"Hollow {task_type}: the change {what} ({b_pass} -> {a_pass} passed)"
    if task_type == "fix_test":
        b_bad = _count(before, "failed") + _count(before, "errors")
        a_bad = _count(after, "failed") + _count(after, "errors")
        if b_bad == 0:
            return "Hollow fix_test: no test was failing"
        if a_bad >= b_bad:
            return f"Hollow fix_test: failing tests {b_bad} -> {a_bad}"
    return None


# ---------------------------------------------------------------------------
# Lesson 16: judge tests by name, not by count
# ---------------------------------------------------------------------------
# Bench 2026-12-10: 5 of 28 tasks ended "success" without fixing the bug.
# Four fixed one of two failing tests in a file (2 failed -> 1 failed); one
# fixed both and broke a test that used to pass, which the count also hid.

def _failing_ids(outcome: Any) -> Set[str]:
    """file::test of every failure and error the run named."""
    ids = set()
    for d in getattr(outcome, "failure_details", None) or []:
        ids.add(f"{d.file}::{d.test_name}" if d.test_name else d.file)
    return ids


def newly_failing(before: Any, after: Any) -> List[str]:
    """Tests failing after a change that were not failing before it.

    Empty when the after-run named no failures: then only its counts are
    known, and the count check is all there is.
    """
    return sorted(_failing_ids(after) - _failing_ids(before))


def partial_fix_reason(task_type: str, before: Any, after: Any,
                       description: str = "") -> Optional[str]:
    """Why a fix left part of the bug in place, or None.

    In scope are the failures in a test file where the change made something
    pass, and failures the task names. Any other failure is left alone: it is
    not this task's.
    """
    if task_type not in ("fix_test", "fix_bug"):
        return None
    b_ids, a_ids = _failing_ids(before), _failing_ids(after)
    fixed_files = {t.split("::")[0] for t in b_ids - a_ids}
    left = sorted(t for t in b_ids & a_ids
                  if t.split("::")[0] in fixed_files or _func_name(t) in (description or ""))
    if not left:
        return None
    names = ", ".join(t.split("::")[-1] for t in left[:3])
    return f"Partial fix: {len(left)} failing test(s) in scope still fail: {names}"


def _func_name(test_id: str) -> str:
    """tests/x.py::TestC::test_y[0] -> test_y"""
    return test_id.split("::")[-1].split("[")[0]


def _function_ast(source: str, name: str) -> Optional[str]:
    """The named test function's AST (decorators included, formatting not), or None."""
    try:
        tree = ast.parse(source or "")
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.dump(node)
    return None


def _test_names(source: str) -> Set[str]:
    """Names of the test functions and methods in a test module's source."""
    try:
        tree = ast.parse(source or "")
    except SyntaxError:
        return set()
    return {node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")}


def deleted_tests(changes: Sequence[Any]) -> Optional[str]:
    """Why a change is refused for deleting existing tests, or None.

    Lesson 17. #527 (2026-12-13), a fix_bug to _repo_relative, rewrote
    tests/test_improvement_runner.py without 10 of its tests; review and the
    suite passed, it merged, and one of the deleted tests was the one its
    change broke. A test moved to another file in the same change is kept.
    """
    tests = [c for c in changes or [] if _is_test_path(c.file_path)]
    kept: Set[str] = set()
    for c in tests:
        kept |= _test_names(c.new_content)
    gone = sorted({name for c in tests for name in _test_names(c.original_content)} - kept)
    if not gone:
        return None
    shown = ", ".join(gone[:3]) + (f" and {len(gone) - 3} more" if len(gone) > 3 else "")
    return f"Deleted tests: the change removes {len(gone)} existing test(s): {shown}"


def moved_goalposts(task_type: str, before: Any, after: Any, changes: Sequence[Any]) -> Optional[str]:
    """Why a failing test stopped failing because the change edited it, or None.

    Bench 2026-12-10: a fix_bug rewrote tests/test_holographic.py and dropped
    the two tests it was meant to make pass. Deleting a failing test is never a
    fix. Editing one is, for fix_test only, whose job can be a wrong test.
    """
    by_path = {c.file_path: c for c in changes or []}
    deleted, edited = [], []
    for test_id in sorted(_failing_ids(before) - _failing_ids(after)):
        change = by_path.get(test_id.split("::")[0])
        if change is None or "::" not in test_id:
            continue
        name = _func_name(test_id)
        old = _function_ast(change.original_content, name)
        if old is None:
            continue
        new = _function_ast(change.new_content, name)
        if new is None:
            deleted.append(name)
        elif new != old and task_type != "fix_test":
            edited.append(name)
    if deleted:
        return f"Moved the goalposts: the change deleted failing test(s) {', '.join(sorted(set(deleted))[:3])} instead of making them pass"
    if edited:
        return f"Moved the goalposts: the change edited failing test(s) {', '.join(sorted(set(edited))[:3])} instead of the code under test"
    return None


# ---------------------------------------------------------------------------
# Lesson 1: prove the bug
# ---------------------------------------------------------------------------

def _is_test_path(path: str) -> bool:
    if crew.current() is not None:
        from .nightcrew.detect import is_test_path

        return is_test_path(path)
    return path.startswith("tests/") or Path(path).name.startswith("test_")


def _run_test_files(repo_root: Path, test_paths: List[str]) -> Tuple[int, int, int, str]:
    """(returncode, failed, errors, output) of pytest on just these files."""
    from .test_runner import _parse_pytest_output

    target = crew.for_repo(repo_root)
    if target is not None:
        from .nightcrew.sandbox import run_target_tests

        ran = run_target_tests(target, test_paths, timeout=REPRO_TIMEOUT_SECONDS)
        counts = ran.counts()
        return ran.returncode, counts["failed"], counts["error"], ran.output
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", *test_paths]
    try:
        proc = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True,
                              timeout=REPRO_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return -1, 0, 0, "timed out"
    output = proc.stdout + "\n" + proc.stderr
    parsed = _parse_pytest_output(output)
    return proc.returncode, int(parsed.get("failed", 0)), int(parsed.get("errors", 0)), output


RunTestFiles = Callable[[Path, List[str]], Tuple[int, int, int, str]]


def _failure_count(outcome: Any) -> int:
    return int(getattr(outcome, "failed", 0) or 0) + int(getattr(outcome, "errors", 0) or 0)


def reproduction_failure(
    changes: List[Any], repo_root: Path, run: Optional[RunTestFiles] = None,
    before: Any = None, after: Any = None,
) -> Optional[str]:
    """Why a fix_bug change does not prove its bug, or None if it does.

    Expects the changes to be applied. Puts the pre-change source back with the
    new tests kept, runs only those tests, and requires at least one to fail;
    then restores the change whatever happened. The full suite has already
    shown the tests pass with the fix.

    Only a failing test counts, not a collection error. A test that imports a
    function the change adds errors on the old code without showing any bug,
    so "add a helper and test it" cannot pass as a fix.

    A change that touches no test can still prove itself: if tests that failed
    in `before` pass in `after`, their files are run on the old source the same
    way. Bench 2026-12-20: correct fixes for tests that were already failing
    were reverted here because the model had added no test of its own.
    """
    run = run or _run_test_files
    tests = [c for c in changes if _is_test_path(c.file_path)]
    source = [c for c in changes if not _is_test_path(c.file_path)]
    test_paths = [c.file_path for c in tests]
    if not tests:
        fixed = {t.split("::")[0] for t in _failing_ids(before) - _failing_ids(after)} - {""}
        if not (source and fixed and _failure_count(after) < _failure_count(before)):
            return ("Unproven fix: a fix_bug change must add or change a test that fails "
                    "without the fix, or make a failing test pass; it did neither")
        test_paths = sorted(fixed)
    if not source:
        return "Unproven fix: the change touched only tests, so it fixed nothing (that is add_test)"

    saved: List[Tuple[Path, str]] = []
    try:
        for change in source:
            path = repo_root / change.file_path
            saved.append((path, change.new_content))
            if getattr(change, "existed_before", True) is False:
                path.unlink(missing_ok=True)
            else:
                path.write_text(change.original_content, encoding="utf-8")
        code, failed, errors, output = run(repo_root, test_paths)
    finally:
        for path, new_content in saved:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new_content, encoding="utf-8")

    if failed > 0 and code == 1:
        return None
    last = (output.strip().splitlines() or [""])[-1][:120]
    if errors > 0:
        return ("Unproven fix: the new tests cannot even load without the fix (they use "
                f"something the change adds), so no existing bug was shown ({last})")
    return ("Unproven fix: the new tests already pass without the fix, so the bug was "
            f"never shown to exist ({last})")


# ---------------------------------------------------------------------------
# Lesson 6: a scoreboard
# ---------------------------------------------------------------------------

def scoreboard_context(history: Sequence[Any], state: Optional[Dict[str, Any]] = None,
                       now: Optional[float] = None) -> str:
    """The numbers the cycle should be moving, for the identify prompt."""
    now = time.time() if now is None else now
    week = _recent(history, now)
    lines = ["### Scoreboard (last 7 days) -- pick work that moves these numbers"]
    if week:
        wins = sum(1 for r in week if r.outcome in SUCCESS_OUTCOMES)
        fails = [r for r in week if r.outcome in FAILURE_OUTCOMES]
        lines.append(f"- cycles that shipped: {wins}/{len(week)} ({int(100 * wins / len(week))}%)")
        if fails:
            kinds = Counter(classify_failure(r.feedback)[1] for r in fails)
            labels = Counter(classify_failure(r.feedback)[0] for r in fails)
            mech = kinds.get("mechanical", 0)
            lines.append(f"- failures that were the pipeline's fault, not the idea's: {mech}/{len(fails)}")
            lines.append("- top failure reasons: " + ", ".join(f"{k} {v}" for k, v in labels.most_common(5)))
            if mech * 3 >= len(fails):
                lines.append(
                    "- Your own pipeline is a bottleneck. A fix to how edits are generated or "
                    "applied (llm.py, backends.py) is worth more than another edge-case test."
                )
    state = state or {}
    scored = [p for p in (state.get("my_posts") or []) if isinstance(p, dict) and "up" in p]
    if scored:
        recent = scored[-10:]
        avg = sum(int(p.get("up") or 0) for p in recent) / len(recent)
        best = max(recent, key=lambda p: int(p.get("up") or 0))
        lines.append(f"- Moltbook: last {len(recent)} posts average {avg:.1f} upvotes; best "
                     f"{best.get('up')} ({str(best.get('title', ''))[:60]!r})")
    if state.get("verification_failures"):
        lines.append(f"- Moltbook verification challenges failed in a row: "
                     f"{state['verification_failures']} (ten suspends the account)")
    return "\n".join(lines) if len(lines) > 1 else ""


# ---------------------------------------------------------------------------
# Lesson 5: follow-up issues
# ---------------------------------------------------------------------------

_AUTO_ISSUE_MARK = "<!-- ouroboros:auto-issue:"
_NOT_WORTH_TRACKING = {"no-op", "unproven", "hollow", "out-of-scope"}


def worth_a_followup(details: Optional[str], task_type: str = "") -> bool:
    """File a follow-up issue only for a failure that tracks a real, open problem.

    A mechanical failure says nothing about the problem; an unproven or hollow
    change says the problem may not exist. 40 follow-ups were open, read by
    nothing, when this was written.

    A failed add_test never qualifies: nothing is broken, the attempt is already
    in the history, and most of those filed on 2026-12-23 asked for tests that
    existed. fix_test still does, because a failing test is a real problem.
    """
    if task_type == "add_test":
        return False
    label, kind = classify_failure(details)
    return kind != "mechanical" and label not in _NOT_WORTH_TRACKING


def _statements(source: str) -> Counter:
    """A module's statements without its imports, class bodies one by one."""
    out: Counter = Counter()

    def walk(body: Sequence[ast.stmt], owner: str) -> None:
        for node in body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.ClassDef):
                head = [ast.dump(n) for n in (*node.bases, *node.keywords, *node.decorator_list)]
                out[f"{owner}{node.name} {head}"] += 1
                walk(node.body, f"{owner}{node.name}.")
            else:
                out[f"{owner}{ast.dump(node)}"] += 1

    walk(ast.parse(source).body, "")
    return out


def only_adds_tests(target_files: Iterable[str], changes: Sequence[Any], before: Any) -> bool:
    """Whether a task only wrote new tests, whatever its label says.

    #727 (fix_bug) and #747 (fix_test) were test-writing tasks, so the add_test
    rule in worth_a_followup missed them. True only when all of this is known:
    the suite was green before, the task aimed at test files alone, and the
    change adds tests while leaving every existing statement as it was. A repair
    has to edit something that exists, or starts from a red suite; in any doubt
    the answer is False and the follow-up is filed.
    """
    targets = list(target_files or [])
    if not targets or not changes or before is None or not before.success or _failure_count(before):
        return False
    if not all(_is_test_path(p) for p in [*targets, *(c.file_path for c in changes)]):
        return False
    added = False
    for c in changes:
        old = c.original_content or ""
        if not old.strip():
            # A new file has nothing to repair, even when it does not parse.
            added = added or Path(c.file_path).name.startswith("test_")
            continue
        try:
            if _statements(old) - _statements(c.new_content or ""):
                return False
        except SyntaxError:
            return False
        added = added or bool(_test_names(c.new_content) - _test_names(old))
    return added


_TEST_TASK_TYPES = {"add_test", "fix_test"}
_ISSUE_TASK_TYPE = re.compile(r"^\*\*Task type\*\*: *(\w+)", re.MULTILINE)


def followups_to_close(
    issues: Sequence[Dict[str, str]], description: str, target_files: Iterable[str], repo_root: Path,
    task_type: str = "",
) -> List[Tuple[str, str]]:
    """(url, target) for open auto follow-ups that a successful task has settled.

    Matched on (file, symbol), never on wording, and only for auto issues. A
    test task settles only test follow-ups: #670 added tests for config_schema.py
    and closed the open bug report on it (#528) with the bug still there.
    """
    done = task_targets(description, target_files, repo_root)
    if not done:
        return []
    out: List[Tuple[str, str]] = []
    for issue in issues:
        body = issue.get("body") or ""
        url = issue.get("url") or ""
        if _AUTO_ISSUE_MARK not in body or not url:
            continue
        if task_type in _TEST_TASK_TYPES:
            asked = _ISSUE_TASK_TYPE.search(body)
            if not asked or asked.group(1) not in _TEST_TASK_TYPES:
                continue
        text = f"{issue.get('title') or ''}\n{body}"
        for target in sorted(done, key=_label):
            if _mentions(text, target):
                out.append((url, _label(target)))
                break
    return out


OWNER_TASK_LABEL = "ouroboros-task"


def _login(author: Any) -> str:
    return str((author.get("login") if isinstance(author, dict) else author) or "").lower()


def owner_requests(issues: Optional[Sequence[Dict[str, Any]]], allowlist: Iterable[str]) -> List[Dict[str, Any]]:
    """Open issues the owner asked the agent to do: labelled AND by an allowlisted author.

    Two gates on purpose. The repository is public; the label can only be set
    by someone with triage rights, and the author check re-verifies who wrote
    the text that reaches a code-editing, auto-merging agent.
    """
    allowed = {a.lower() for a in allowlist if a}
    out = []
    for issue in issues or []:
        labels = {(l.get("name") if isinstance(l, dict) else str(l)) for l in (issue.get("labels") or [])}
        if OWNER_TASK_LABEL in labels and _login(issue.get("author")) in allowed:
            out.append(issue)
    return sorted(out, key=lambda i: int(i.get("number") or 0))


def owner_requests_context(issues: Optional[Sequence[Dict[str, Any]]], allowlist: Iterable[str],
                           limit: int = 3) -> str:
    """Lesson 15: work the owner asked for comes first."""
    asked = owner_requests(issues, allowlist)
    if not asked:
        return ""
    lines = ["### Requested by the owner -- do the first one that fits the scope limits",
             "Put its number, like (#12), in your description so it closes when your PR merges. "
             "If it is too big, propose only its first self-contained step."]
    for issue in asked[:limit]:
        body = " ".join((issue.get("body") or "").split())[:500]
        lines.append(f"- #{issue.get('number')} {issue.get('title', '')}: {body}")
    return "\n".join(lines)


def owner_requests_done(issues: Optional[Sequence[Dict[str, Any]]], allowlist: Iterable[str],
                        description: str) -> List[Dict[str, Any]]:
    """The owner requests a merged task names by number, e.g. "(#12)"."""
    return [i for i in owner_requests(issues, allowlist)
            if re.search(rf"#{int(i.get('number') or 0)}\b", description or "")]


def open_followups_context(issues: Optional[Sequence[Dict[str, Any]]], allowlist: Iterable[str],
                           limit: int = 5) -> str:
    """The oldest open follow-ups, offered as candidate work so they get done.

    The author is checked as in owner_requests: the marker is plain text, so it
    does not say who wrote the issue.
    """
    allowed = {a.lower() for a in allowlist if a}
    auto = [i for i in (issues or [])
            if _AUTO_ISSUE_MARK in (i.get("body") or "") and _login(i.get("author")) in allowed]
    if not auto:
        return ""
    lines = ["### Open follow-up issues (prefer one of these if it still applies; it closes when done)"]
    for issue in auto[-limit:]:
        title = (issue.get("title") or "").replace("[ouroboros] follow-up: ", "")
        lines.append(f"- {title[:140]}")
    return "\n".join(lines)
