"""One command from a checkout to "here is what the agent could earn here".

Installs the project in a sandbox, finds which of its tests can be trusted,
mines its history into an exam, checks the exam with the known-good answers and
with doing nothing, seals the newest third, and writes the report. Everything
it writes goes to the target's state directory; the checkout is only read.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence

from . import detect, mine, permissions, runners, sandbox
from .target import Target, TargetError, git, slug, state_dir_for

# With more of the suite than this unable to run, "the tests still pass" says
# too little about a change to merge on it.
MAX_UNUSABLE = 0.2
# Above this, the suite is not run in full for every task; only the exam's own
# test files are.
SLOW_SUITE_SECONDS = 60


@dataclass
class Report:
    name: str
    root: str
    head: str
    state: str = ""
    built_at: str = ""
    status: str = "not ready"
    blockers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    install: Dict[str, Any] = field(default_factory=dict)
    suites: Dict[str, int] = field(default_factory=dict)
    suite: Dict[str, Any] = field(default_factory=dict)
    exam: Dict[str, Any] = field(default_factory=dict)
    controls: Dict[str, Dict[str, int]] = field(default_factory=dict)
    kinds: Dict[str, Dict[str, str]] = field(default_factory=dict)
    minutes: float = 0.0


def _base_branch(root: Path) -> str:
    remote = git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False).strip()
    if remote.startswith("origin/"):
        return remote[len("origin/"):]
    return git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()


def _kinds(report: Report, languages: Sequence[str]) -> Dict[str, Dict[str, str]]:
    """What could be earned here, and why not the rest."""
    out = {}
    for kind in permissions.KINDS:
        if kind in permissions.NO_EXAM:
            verdict = ("no", permissions.NO_EXAM[kind])
        elif report.blockers:
            verdict = ("no", report.blockers[0])
        else:
            graded = report.controls[kind]
            n, need = graded["sealed"], permissions.MIN_SEALED
            missing = [why for why in (
                f"only {n} sealed tasks; {need} are needed before a clean sheet means anything" if n < need else "",
                permissions.ungated(languages) or "") if why]
            verdict = ("no", "; ".join(missing)) if missing else (
                "yes", f"{n} sealed tasks to pass, {graded['tasks'] - n} to practise on")
        out[kind] = {"could_be_earned": verdict[0], "why": verdict[1]}
    return out


def onboard(path: Path, *, workers: int = 2, wanted: int = mine.WANTED, limit: int = mine.MAX_CANDIDATES,
            suite_timeout: int = 300, before: Sequence[str] = (), say: Callable[[str], None] = print) -> Report:
    t0 = time.time()
    top = git(path, "rev-parse", "--show-toplevel", check=False).strip()
    if not top:
        raise TargetError(f"{path} is not a git repository")
    root = Path(top).resolve()
    problem = sandbox.available()
    if problem:
        raise sandbox.SandboxError(problem)
    state = state_dir_for(root)
    state.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(state / "generated", ignore_errors=True)
    files = git(root, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
    report = Report(name=slug(root), root=str(root), head=git(root, "rev-parse", "HEAD").strip(), state=str(state),
                    built_at=time.strftime("%Y-%m-%d %H:%M %Z"))
    target = Target(name=slug(root), root=str(root), state_dir=str(state), env_dir=str(state / "env"),
                    base_branch=_base_branch(root), source_paths=detect.source_paths(files),
                    test_paths=detect.test_paths(files), before=tuple(before),
                    languages=runners.languages(f for f in files if not detect.is_test_path(f)
                                                and detect.under(f, detect.source_paths(files))))
    if git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        report.warnings.append("this is a shallow clone: its older bug fixes are missing (git fetch --unshallow)")
    try:
        target = _examine(target, report, workers=workers, wanted=wanted, limit=limit,
                          suite_timeout=suite_timeout, say=say)
    finally:
        report.minutes = round((time.time() - t0) / 60, 1)
    report.kinds = _kinds(report, target.languages)
    if not report.blockers:
        earnable = [k for k, v in report.kinds.items() if v["could_be_earned"] == "yes"]
        report.status = "ready for the exam" if earnable else "proposals only"
    target.save()
    (state / "readiness.json").write_text(json.dumps(asdict(report), indent=2) + "\n")
    (state / "READINESS.md").write_text(render(report))
    say(f"report: {state / 'READINESS.md'}")
    return report


def _examine(target: Target, report: Report, *, workers: int, wanted: int, limit: int,
             suite_timeout: int, say: Callable[[str], None]) -> Target:
    """Fill in the report; stops at the first thing that rules the repository out."""
    if not target.source_paths:
        report.blockers.append("no code found")
        return target
    with tempfile.TemporaryDirectory(prefix="nightcrew-onboard-") as tmp:
        tree = Path(tmp) / "repo"
        mine.materialize(target.root_path, "HEAD", tree)
        found = runners.suites(tree)
        report.suites = {name: len(files) for name, files in found.items()}
        other = runners.unsupported(tree)
        if other:
            report.warnings.append(f"tests this cannot run: {', '.join(other)}")
        if not found:
            report.blockers.append("no tests found" if not other else f"its tests need {', '.join(other)}")
            return target
        missing = runners.missing_tools(tree)
        if missing:
            report.blockers.append(f"not installed on this machine: {', '.join(missing)}")
            return target
        say(f"test suites: {', '.join(found)}")
        env = None
        if "pytest" in found:
            say("installing (wheels only; the project's own build without network)")
            env, info = detect.set_up(target.root_path, tree, target.state_path, target.source_paths)
            target = replace(target, generated=tuple(info.generated))
            sandbox.add_generated(target.state_path, target.generated, tree)
        say("running the tests")
        # A build writes into the tree, so every run gets its own.
        bench = mine.Bench(target, suite_timeout=suite_timeout)

        def suite() -> sandbox.TestRun:
            with tempfile.TemporaryDirectory(prefix="nightcrew-onboard-") as other_tmp:
                copy = Path(other_tmp) / "repo"
                bench.snapshot("HEAD", copy)
                return bench.run(copy)

        if env is not None:
            own = {p.strip("/").removesuffix(".py").split("/")[0] for p in target.source_paths}
            own |= {p.parent.name for p in (tree / "src").glob("*/__init__.py")}
            first = detect.repair(env, info, suite, own)
            report.install = asdict(info)
        else:
            first = suite()
        if first.timed_out:
            report.blockers.append(f"the test suite takes over {suite_timeout}s")
            return target
        if not first.ids("passed"):
            tail = [line for line in first.output.strip().splitlines() if line.strip()][-3:]
            report.blockers.append("no test passes here: " + " / ".join(tail)[:300])
            return target
        second = suite()
        report.warnings += dict.fromkeys(bench.runner.notes)
    ok = first.ids("passed") & second.ids("passed")
    skipped = first.ids("skipped") & second.ids("skipped")
    unusable = (set(first.outcomes) | set(second.outcomes)) - ok - skipped
    total = len(ok) + len(unusable)
    report.suite = {"passed": len(ok), "unusable": len(unusable), "skipped": len(skipped),
                    "flaky": len(first.ids("passed") ^ second.ids("passed")), "seconds": round(first.seconds, 1),
                    "examples": sorted(unusable)[:5]}
    target = replace(target, known_failing=tuple(sorted(unusable)), suite_seconds=round(first.seconds, 1))
    say(f"  {len(ok)} pass twice, {len(unusable)} cannot be used here, {len(skipped)} skipped, {first.seconds:.0f}s")
    if len(unusable) > MAX_UNUSABLE * total:
        report.blockers.append(f"{len(unusable)} of {total} tests fail on the untouched code in the sandbox")
        return target

    full = first.seconds <= SLOW_SUITE_SECONDS
    if not full:
        report.warnings.append(f"the suite takes {first.seconds:.0f}s, so tasks were checked "
                               "with their own test files only")
    say("mining past bug fixes")
    # The cycle's own rule book, when the target is Ouroboros itself.
    from ..config import SafetyConfig
    forbidden = SafetyConfig().forbidden_modification_paths if "src/ouroboros/config.py" in git(
        target.root_path, "ls-files", "src/ouroboros").splitlines() else target.safety_paths()[
        "forbidden_modification_paths"]
    bench = mine.Bench(target, suite_timeout=max(120, int(first.seconds * 4)))
    mined = mine.mine(bench, forbidden=forbidden, full_suite=full, workers=workers, wanted=wanted,
                      limit=limit, say=say)
    exam = mine.Exam(target.state_path)
    report.exam = exam.save(mined)
    if not mined.tasks:
        report.blockers.append("no past bug fix could be turned into a task")
        return target
    say(f"checking the exam: known-good answers and doing nothing, {len(mined.tasks)} tasks")
    report.controls = mine.controls(bench, exam, workers)
    for kind, got in report.controls.items():
        if got["gold"] != got["tasks"] or got["nothing"]:
            report.blockers.append(f"the {kind} exam is broken: known-good answers score {got['gold']}/{got['tasks']}, "
                                   f"doing nothing {got['nothing']}/{got['tasks']}")
    return target


# ------------------------------------------------------------------- report

def render(r: Report) -> str:
    lines = [f"# {r.name}: {r.status}", "", f"`{r.root}` at `{r.head[:10]}`, {r.built_at}, {r.minutes} min", ""]
    for blocker in r.blockers:
        lines.append(f"- **Blocked:** {blocker}")
    for warning in r.warnings:
        lines.append(f"- Note: {warning}")
    lines += ["", "## Kinds of change", "",
              "Everything starts as a proposal. Merging needs a passed exam and your word in the owner file.", "",
              "| kind | merging could be earned | why |", "|---|---|---|"]
    lines += [f"| {k} | {v['could_be_earned']} | {v['why']} |" for k, v in r.kinds.items()]
    if r.suite:
        s = r.suite
        lines += ["", "## Tests", "",
                  f"{s['passed']} pass, {s['unusable']} left out because they fail or flicker on the untouched code "
                  f"in the sandbox, {s['skipped']} skipped, {s['seconds']}s."]
        lines += [f"- left out: `{t}`" for t in s["examples"]]
    if r.exam:
        e = r.exam
        lines += ["", "## Exam", "",
                  f"{e['candidates']} past changes to code say they are a fix, {e['examined']} tried, "
                  f"{e['practice'] + e['sealed']} usable: {e['practice']} to practise on, {e['sealed']} sealed (the newest)."]
        if e["unlabelled"]:
            lines.append(f"- {e['unlabelled']} other changes touched code and tests without saying they fix anything; "
                         "they are not in the exam")
        if e["would_do"]:
            lines.append(f"- {len(e['would_do'])} of those have a test that fails without them. Put the ones that "
                         f"repaired something in `{Path(r.state) / 'fixes.txt'}`, one hash per line, and onboard "
                         f"again: {', '.join(c[:8] for c in e['would_do'])}")
        lines += [f"- stopped early: {e['stopped']}"] if e["stopped"] else []
        lines += [f"- dropped {n}: {why}" for why, n in e["dropped"].items()]
    if r.controls:
        lines += ["", "| exam | tasks | known-good answers | doing nothing |", "|---|---|---|---|"]
        lines += [f"| {k} | {c['tasks']} | {c['gold']}/{c['tasks']} | {c['nothing']}/{c['tasks']} |"
                  for k, c in r.controls.items()]
    if r.install:
        i = r.install
        lines += ["", "## Installed", "", f"- declared: {', '.join(i['declared']) or 'nothing'}"]
        lines += [f"- guessed from import errors, please check: {', '.join(i['guessed'])}"] if i["guessed"] else []
        lines += [f"- could not install: {', '.join(i['failed'])}"] if i["failed"] else []
        lines += [f"- generated by the build: {', '.join(i['generated'])}"] if i["generated"] else []
        lines += [f"- {note}" for note in i["notes"]]
    return "\n".join(lines) + "\n"
