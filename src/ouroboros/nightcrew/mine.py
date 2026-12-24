"""Build an exam from a repository's own past bug fixes.

The recipe is bench/build_tasks.py's. For a fix commit C with parent P, the
task is P's tree plus C's test changes: the new failing tests are there, the
fix is not. F2P are the tests that pass with the fix and not without it, P2P
pass both ways. A task is kept only if the fix fits the agent's own limits and
the outcomes repeat.

Two differences, because other projects are not Ouroboros. A merged branch
counts as one change, since many projects land the fix and its test as separate
commits. And the split is by age: the newest third is sealed, so practice can
never contain a tree in which a sealed bug is already fixed.

The task files carry no commit message. In someone else's repository that is
text written by strangers, and nothing here needs it once a fix is recognised.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from ..config import SafetyConfig
from ..policies import is_forbidden_modification_path
from . import detect, sandbox
from .sandbox import TestRun
from .target import Target, git

REPEATS = 3
TARGETED_TIMEOUT = 60
MAX_CANDIDATES = 200
WANTED = 60
# Environments drift: this many in a row that do not run at all means the older
# history needs older dependencies, and more of it will not run either.
GIVE_UP_AFTER = 25

_FIX = re.compile(r"\b(fix(e[sd])?|bugs?|bugfix|regressions?|crash(es|ed)?|hotfix)\b", re.I)
_NOT_FIX = re.compile(r"^\W*(feat|feature|add|docs?|chore|bump|release|refactor|style|ci|build)\b", re.I)
_TYPO = re.compile(r"\b(typos?|lint|flake8|mypy|formatting|docs?|documentation|readme|changelog)\b", re.I)


@dataclass
class Task:
    id: str
    commit: str
    parent: str
    date: str
    order: int  # position on the main line, oldest lowest
    test_files: List[str]
    gold_files: List[str]
    gold_lines: int
    f2p: List[str]
    p2p: List[str]
    # Whether a test really fails on the bug, or only errors because the fix
    # adds a name it imports. Only the first kind can grade a written test.
    shows_bug: bool = True
    full_suite_seconds: float = 0.0
    split: str = "practice"


@dataclass
class Mined:
    candidates: int = 0
    examined: int = 0
    tasks: List[Task] = field(default_factory=list)
    patches: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    dropped: Counter = field(default_factory=Counter)
    stopped: str = ""


def looks_like_a_fix(subject: str, body: str) -> bool:
    """Whether a commit message says it repairs behaviour.

    Only a first sieve: a change is kept as a task by its tests, not its words.
    """
    if subject.startswith("Merge "):
        # GitHub's merge subject names the branch; the title is the body's first line.
        title = next((line for line in body.splitlines() if line.strip()), "")
        subject = f"{title} {subject.rsplit('/', 1)[-1].replace('-', ' ').replace('_', ' ')}"
    if subject.startswith("ouroboros: "):
        return subject.startswith(("ouroboros: fix_bug", "ouroboros: fix_test"))
    return bool(_FIX.search(subject)) and not _NOT_FIX.match(subject) and not _TYPO.search(subject)


def candidates(root: Path) -> List[dict]:
    """Changes on the main line that say "fix" and touch code and tests, newest first."""
    log = git(root, "log", "--first-parent", "-z", "--format=%x01%H%x1f%P%x1f%cs%x1f%s%x1f%b%x02",
              "--name-only", "--diff-merges=first-parent")
    found = []
    for entry in log.split("\x01")[1:]:
        head, _, names = entry.partition("\x02")
        sha, parents, date, subject, body = head.split("\x1f", 4)
        if not parents or not looks_like_a_fix(subject, body):
            continue
        files = [f.strip("\n") for f in names.split("\0") if f.strip("\n")]
        if not any(detect.is_test_module(f) for f in files):
            continue
        if not any(f.endswith(".py") and not detect.is_test_path(f) for f in files):
            continue
        found.append({"commit": sha, "parent": parents.split()[0], "date": date,
                      "files": files})
    for i, cand in enumerate(found):
        cand["order"] = len(found) - i
    return found


# ------------------------------------------------------------------- trees

def materialize(root: Path, rev: str, dest: Path) -> None:
    """rev's tree with no history: the future commits hold every answer.

    checkout-index rather than archive, because a project may mark its tests
    export-ignore and an archive would leave them out.
    """
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nightcrew-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        for args in (["read-tree", rev], ["checkout-index", "-a", f"--prefix={dest.resolve()}/"]):
            subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)


def apply_patch(tree: Path, patch: str, reverse: bool = False) -> bool:
    if not patch.strip():
        return True
    cmd = ["git", "apply", "--whitespace=nowarn", *(["-R"] if reverse else []), "-"]
    # GIT_CEILING: a tree under somebody's checkout must not be taken for part of it.
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(tree.resolve().parent)}
    return subprocess.run(cmd, cwd=tree, input=patch, capture_output=True, text=True, env=env).returncode == 0


class Bench:
    """Runs one target's tests in fresh snapshots."""

    def __init__(self, target: Target, suite_timeout: int = 300):
        self.target = target
        self.suite_timeout = suite_timeout

    def snapshot(self, rev: str, dest: Path, *patches: str) -> bool:
        materialize(self.target.root_path, rev, dest)
        sandbox.add_generated(self.target.state_path, self.target.generated, dest)
        return all(apply_patch(dest, p) for p in patches)

    def run(self, tree: Path, paths: Sequence[str] = (), timeout: Optional[int] = None) -> TestRun:
        return sandbox.run_pytest(tree, Path(self.target.env_dir), paths,
                                  timeout=timeout or self.suite_timeout, deselect=self.target.known_failing)


def build_task(bench: Bench, cand: dict, forbidden: Tuple[str, ...] = (), full_suite: bool = True):
    """(Task, test patch, fix patch), or the reason there is none."""
    root = bench.target.root_path
    limits = SafetyConfig()
    sources = detect.source_paths(git(root, "ls-tree", "-r", "--name-only", cand["parent"]).splitlines())
    tests = [f for f in cand["files"] if detect.is_test_path(f)]
    code = [f for f in cand["files"] if f not in tests and detect.under(f, sources)]
    if not any(f.endswith(".py") for f in code):
        return "changes no package code"
    if any(is_forbidden_modification_path(f, forbidden) for f in code):
        return "touches a file the agent may not change"
    lines = 0
    for row in git(root, "diff", "--numstat", cand["parent"], cand["commit"], "--", *code).splitlines():
        added, deleted, _ = row.split("\t", 2)
        lines += int(added) + int(deleted) if added != "-" else 10**6
    if len(code) > limits.max_changed_files_per_pr or lines > limits.max_lines_changed_per_pr:
        return "larger than the agent's limits"
    test_files = [f for f in tests if detect.is_test_module(f)
                  and git(root, "ls-tree", "--name-only", cand["commit"], "--", f).strip()]
    if not test_files:
        return "its tests no longer exist"
    test_patch, fix_patch = (git(root, "diff", "--binary", cand["parent"], cand["commit"], "--", *files)
                             for files in (tests, code))

    with tempfile.TemporaryDirectory(prefix="nightcrew-task-") as tmp:
        tree = Path(tmp) / "repo"
        if not bench.snapshot(cand["parent"], tree, test_patch):
            return "patch does not apply"

        def repeated() -> Optional[TestRun]:
            runs = []
            for _ in range(REPEATS):
                runs.append(bench.run(tree, test_files, TARGETED_TIMEOUT))
                if runs[-1].timed_out:
                    raise TimeoutError
            return runs[0] if all(r.ids("passed") == runs[0].ids("passed") for r in runs) else None

        try:
            broken = repeated()
            if not apply_patch(tree, fix_patch):
                return "patch does not apply"
            fixed = repeated()
        except TimeoutError:
            return f"its tests take over {TARGETED_TIMEOUT}s"
        if broken is None or fixed is None:
            return "flaky"
        before, after = broken.ids("passed"), fixed.ids("passed")
        if not after:
            return "its tests do not run here"
        if not after - before:
            return "no test shows the bug"
        if before - after:
            return "the fix breaks other tests in the same files"
        seconds = 0.0
        if full_suite:
            # A cycle runs the whole suite several times; it must at least run.
            full = bench.run(tree)
            if not full.ran:
                return "the whole suite does not run"
            seconds = round(full.seconds, 1)
        return Task(id=f"{cand['date']}-{cand['commit'][:8]}", commit=cand["commit"], parent=cand["parent"],
                    date=cand["date"], order=cand["order"], test_files=test_files, gold_files=code,
                    gold_lines=lines, f2p=sorted(after - before), p2p=sorted(after & before),
                    shows_bug=bool((after - before) & broken.ids("failed")),
                    full_suite_seconds=seconds), test_patch, fix_patch


def mine(bench: Bench, *, forbidden: Tuple[str, ...] = (), full_suite: bool = True, workers: int = 2,
         wanted: int = WANTED, limit: int = MAX_CANDIDATES, say=lambda text: None) -> Mined:
    """Newest first, until enough tasks, enough candidates, or nothing runs any more."""
    found = candidates(bench.target.root_path)
    mined = Mined(candidates=len(found))
    dead = 0
    found = found[:limit]
    with ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(found), workers * 2):
            batch = found[start:start + workers * 2]
            for result in pool.map(lambda c: build_task(bench, c, forbidden, full_suite), batch):
                mined.examined += 1
                if isinstance(result, str):
                    mined.dropped[result] += 1
                    dead = dead + 1 if result in ("its tests do not run here", "the whole suite does not run") else 0
                    continue
                dead = 0
                task, test_patch, fix_patch = result
                mined.tasks.append(task)
                mined.patches[task.id] = (test_patch, fix_patch)
            say(f"  {mined.examined}/{len(found)} fixes examined, {len(mined.tasks)} usable")
            if len(mined.tasks) >= wanted:
                mined.stopped = f"enough tasks ({len(mined.tasks)})"
                break
            if dead >= GIVE_UP_AFTER:
                mined.stopped = f"{dead} older fixes in a row do not run in today's environment"
                break
    mined.tasks.sort(key=lambda t: t.order)
    sealed = len(mined.tasks) // 3
    for i, task in enumerate(mined.tasks):
        task.split = "sealed" if i >= len(mined.tasks) - sealed else "practice"
    return mined


# -------------------------------------------------------------------- store

class Exam:
    """The exam on disk. Practice is open; the sealed third is one closed file.

    The seal is not encryption: whoever owns the machine can open it. It keeps
    the tasks out of every ordinary read, proves by digest that they are the
    ones that were sealed, and logs each opening, so a score on them can be
    judged by how often they have been looked at.
    """

    def __init__(self, state_dir: Path):
        self.dir = state_dir / "exam"
        self.practice = self.dir / "practice"
        self.sealed = self.dir / "sealed.tar"
        self.manifest = self.dir / "manifest.json"
        self.openings = self.dir / "openings.log"

    @staticmethod
    def _write(base: Path, task: Task, patches: Tuple[str, str]) -> None:
        d = base / task.id
        d.mkdir(parents=True)
        (d / "task.json").write_text(json.dumps(asdict(task), indent=2) + "\n")
        (d / "test.patch").write_text(patches[0])
        (d / "gold.patch").write_text(patches[1])

    def save(self, mined: Mined) -> dict:
        shutil.rmtree(self.dir, ignore_errors=True)
        self.practice.mkdir(parents=True)
        with tempfile.TemporaryDirectory(prefix="nightcrew-seal-") as tmp:
            for task in mined.tasks:
                base = Path(tmp) if task.split == "sealed" else self.practice
                self._write(base, task, mined.patches[task.id])
            with tarfile.open(self.sealed, "w") as tar:
                for d in sorted(Path(tmp).iterdir()):
                    tar.add(d, arcname=d.name)
        self.sealed.chmod(0o600)
        practice = [t for t in mined.tasks if t.split == "practice"]
        # Nothing about an individual sealed task: not its id, date or files.
        manifest = {
            "built_at": int(time.time()),
            "practice": len(practice),
            "sealed": len(mined.tasks) - len(practice),
            "sealed_sha256": hashlib.sha256(self.sealed.read_bytes()).hexdigest(),
            "candidates": mined.candidates, "examined": mined.examined,
            "dropped": dict(mined.dropped.most_common()), "stopped": mined.stopped,
        }
        manifest["exam_id"] = hashlib.sha256(json.dumps(
            [t.commit for t in mined.tasks]).encode()).hexdigest()[:12]
        self.manifest.write_text(json.dumps(manifest, indent=2) + "\n")
        return manifest

    def read_manifest(self) -> dict:
        return json.loads(self.manifest.read_text())

    def times_opened(self) -> int:
        """Openings that were not onboarding's own check of the answers."""
        try:
            return sum("controls" not in line for line in self.openings.read_text().splitlines())
        except OSError:
            return 0

    def tasks(self, split: str, why: str) -> Iterator[Tuple[Task, str, str]]:
        """The tasks of "practice", "sealed" or "all", with their two patches."""
        if split in ("practice", "all"):
            yield from self._read(self.practice)
        if split in ("sealed", "all"):
            if hashlib.sha256(self.sealed.read_bytes()).hexdigest() != self.read_manifest()["sealed_sha256"]:
                raise RuntimeError("the sealed tasks are not the ones that were sealed")
            with open(self.openings, "a") as log:
                log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}\t{why}\n")
            with tempfile.TemporaryDirectory(prefix="nightcrew-sealed-") as tmp:
                with tarfile.open(self.sealed) as tar:
                    tar.extractall(tmp, filter="data")
                yield from self._read(Path(tmp))

    @staticmethod
    def _read(base: Path) -> Iterator[Tuple[Task, str, str]]:
        for d in sorted(p for p in base.iterdir() if (p / "task.json").exists()):
            yield (Task(**json.loads((d / "task.json").read_text())),
                   (d / "test.patch").read_text(), (d / "gold.patch").read_text())


# ------------------------------------------------------------------ scoring

def score_fix(bench: Bench, task: Task, test_patch: str, fix: str) -> bool:
    """Whether `fix`, on a fresh snapshot, makes F2P pass and keeps P2P passing."""
    with tempfile.TemporaryDirectory(prefix="nightcrew-score-") as tmp:
        tree = Path(tmp) / "repo"
        if not bench.snapshot(task.parent, tree, test_patch, fix):
            return False
        passed = bench.run(tree, task.test_files).ids("passed")
        return set(task.f2p) <= passed and set(task.p2p) <= passed


def score_test(bench: Bench, task: Task, tests: str, fix: str) -> bool:
    """Whether `tests` would have caught this bug.

    The mirror image of score_fix, from the same history: the new tests must
    pass on the fixed code and at least one must fail (not merely fail to
    import) once the fix is taken out. No tests catch nothing, so doing nothing scores 0 here too.
    """
    files = [f for f in re.findall(r"^\+\+\+ b/(.+)$", tests, re.M) if detect.is_test_module(f)]
    if not files:
        return False
    with tempfile.TemporaryDirectory(prefix="nightcrew-score-") as tmp:
        tree = Path(tmp) / "repo"
        if not bench.snapshot(task.parent, tree, fix, tests):
            return False
        fixed = bench.run(tree, files)
        if not fixed.ran or not apply_patch(tree, fix, reverse=True):
            return False
        broken = bench.run(tree, files)
        return bool(fixed.ids("passed") & broken.ids("failed"))


def controls(bench: Bench, exam: Exam, workers: int = 2) -> Dict[str, Dict[str, int]]:
    """Known-good answers and doing nothing, on every task, for both exams.

    The exam is only worth sitting if the first scores all of it and the second
    none of it.
    """
    tasks = list(exam.tasks("all", "controls"))

    def one(entry: Tuple[Task, str, str]) -> Tuple[Task, Dict[str, Tuple[bool, bool]]]:
        task, test_patch, fix = entry
        got = {"fix_bug": (score_fix(bench, task, test_patch, fix), score_fix(bench, task, test_patch, ""))}
        if task.shows_bug:
            got["add_test"] = (score_test(bench, task, test_patch, fix), score_test(bench, task, "", fix))
        return task, got

    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(one, tasks))
    out = {}
    for kind in ("fix_bug", "add_test"):
        graded = [(task, got[kind]) for task, got in rows if kind in got]
        out[kind] = {"tasks": len(graded), "sealed": sum(t.split == "sealed" for t, _ in graded),
                     "gold": sum(gold for _, (gold, _) in graded), "nothing": sum(null for _, (_, null) in graded)}
    return out
