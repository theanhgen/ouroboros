"""Run the check: gather evidence, turn it into findings, turn findings into one of a few answers."""
from __future__ import annotations

import ast
import gzip
import pickle
import re
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .change import Change, callers_of, git, read_change
from .compare import Compared, Difference, compare, show, show_input, show_out
from .runs import Bench, Seen, related_tests, source_files, test_functions

STRONG, WEAK, NOTE = "strong", "weak", "note"


@dataclass
class Finding:
    code: str
    weight: str
    text: str
    example: Optional[dict] = None      # {"call", "input", "before", "after"}


@dataclass
class Report:
    answer: str = "unclear"             # helps / does nothing / breaks something / unclear / nothing to check
    block: bool = False
    title: str = ""
    kind: str = ""
    why: str = ""
    findings: List[Finding] = field(default_factory=list)
    proof: Optional[dict] = None        # the example that shows the change helping
    counts: Dict[str, int] = field(default_factory=dict)
    functions: List[str] = field(default_factory=list)
    isolated: bool = True
    seconds: float = 0.0
    base: str = ""
    head: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def example_of(d: Difference) -> dict:
    how = "a real call made by the test suite" if d.recorded else f"a real call, with {d.where} changed to {d.how}"
    if d.test == "(called directly)":
        how = "the function called directly" + ("" if d.recorded else f", with {d.where} changed to {d.how}")
    return {"call": d.function.split("::")[1], "file": d.function.split("::")[0], "from": how, "test": "" if d.test.startswith("(") else d.test,
            "varied": show(d.varied, 200) if d.varied is not None else "", "input": show_input(d.input), "before": show_out(d.old, d.part, d.new), "after": show_out(d.new, d.part, d.old)}


def _new_api_failure(change: Change, message: str) -> bool:
    """The test fails on the old code only because it asks for something the change itself adds."""
    if "mergecheck: the old code has no" in message:
        return True
    head = message[:600]
    for pattern in (r"unexpected keyword argument '(\w+)'", r"has no attribute '(\w+)'", r"cannot import name '(\w+)'",
                    r"No module named '([\w.]+)'", r"name '(\w+)' is not defined", r"does not have the attribute '(\w+)'"):
        for word in re.findall(pattern, head):
            if word.split(".")[-1] in change.new_words or any(word.split(".")[-1] in f for f in change.added):
                return True
            if "No module" in pattern and any(s == "A" and p.endswith(word.replace(".", "/") + ".py") for p, s in change.files.items()):
                return True
    if re.search(r"takes (from )?\d+ (to \d+ )?positional arguments? but \d+", head):
        return any(change.old_functions[f].node.args and _params(change.old_functions[f]) != _params(change.new_functions[f])
                   for f in change.changed)
    return False


def _params(fn) -> List[str]:
    a = fn.node.args
    return [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]


@dataclass
class Evidence:
    change: Change
    related: List[str]
    base: Seen                  # old code, old tests
    after: Seen                 # new code, old tests
    proof_new: Seen             # new code, new tests
    proof_old: Seen             # old code, new tests
    compared: Compared
    proof: Compared
    settled: Seen               # the failing old tests again, new code, nothing watched
    settled_old: Seen
    settled_head: Seen          # the same tests as the change leaves them, new code
    removed_tests: List[str] = field(default_factory=list)
    callers: Dict[str, object] = field(default_factory=dict)


def gather(repo: Path, change: Change, bench: Bench, *, limit: int = 30, tests: Optional[List[str]] = None) -> Evidence:
    bench.build()
    old_tree, new_tree = bench.trees["old-old"], bench.trees["new-new"]
    files = source_files(new_tree)
    callers = {fid: callers_of(new_tree, change.new_functions[fid], files) for fid in change.changed} if len(files) < 2500 else {}
    bench.settings = {**bench.settings, "called_with": {fid: _fixed_values(c) for fid, c in callers.items() if _private(fid) and _fixed_values(c)}}
    related = tests if tests is not None else related_tests(change, old_tree, limit)
    is_test = lambda p: re.search(r"(^|/)(test_[^/]*|[^/]*_tests?|tests?)\.py$", p)  # noqa: E731
    was = [p for p in change.tests if is_test(p) and (old_tree / p).is_file()]
    now = [p for p in change.tests if is_test(p) and (new_tree / p).is_file()]
    before = list(dict.fromkeys(was + [t for t in related if (bench.trees["new-old"] / t).is_file()]))
    empty = Seen()
    jobs, slots = [], []
    if before:
        jobs += [(("old-old", before), {}), (("new-old", before), {})]
        slots += ["base", "after"]
    if now:
        jobs += [(("new-new", now), {}), (("old-new", now), {})]
        slots += ["proof_new", "proof_old"]
    got = dict(zip(slots, bench.together(jobs)))
    base, after = got.get("base", empty), got.get("after", empty)
    proof_new, proof_old = got.get("proof_new", empty), got.get("proof_old", empty)

    # Old tests that fail on the new code: ask again with nothing watched, to rule out the watching and luck.
    newly = sorted(t for t in base.passed() if after.outcome.get(t) == "failed" or (
        t not in after.outcome and t.split("::")[0] in after.broken_files))
    settled = settled_old = settled_head = empty
    if newly:
        files = sorted({t.split("::")[0] for t in newly})
        head_files = [f for f in files if (new_tree / f).is_file()]
        again = [(("new-old", files), {"light": True}), (("old-old", files), {"light": True})]
        if head_files:
            again.append((("new-new", head_files), {"light": True}))
        rows = bench.together(again)
        settled, settled_old = rows[0], rows[1]
        settled_head = rows[2] if head_files else empty

    removed = []
    if change.tests:
        def names(tree):
            out = {}
            for p in change.tests:
                if p.endswith(".py") and (tree / p).is_file():
                    for n in test_functions((tree / p).read_text(encoding="utf-8", errors="replace")):
                        out.setdefault(n.split("::")[-1], p)
            return out
        gone = names(old_tree)
        kept = names(new_tree)
        removed = [n for n in gone if n.startswith("test") and n not in kept]

    ev = Evidence(change, related, base, after, proof_new, proof_old, compare(base.calls, after.calls),
                  compare(proof_old.calls, proof_new.calls), settled, settled_old, settled_head, removed, callers)
    return ev


def _fixed_values(callers) -> List[dict]:
    """The literal values the project passes, one set per distinct value (at most three)."""
    fixed = {p: sorted(v) for p, v in callers.constants.items() if p not in callers.open_params and p not in ("self", "cls")}
    if not fixed:
        return []
    return [{p: ast.literal_eval(v[min(i, len(v) - 1)]) for p, v in fixed.items()} for i in range(min(3, max(map(len, fixed.values()))))]


def _name(fid: str) -> str:
    return fid.split("::")[1]


def _private(fid: str) -> bool:
    last = _name(fid).split(".")[-1]
    return last.startswith("_") and not last.endswith("__")


def weigh(ev: Evidence, application: bool = False) -> Report:
    c = ev.change
    r = Report(title=c.title[:200], kind=c.kind, functions=[_name(f) for f in c.changed], base=c.base, head=c.head)
    found = r.findings
    add = lambda *a, **k: found.append(Finding(*a, **k))  # noqa: E731
    fix = c.kind == "fix"

    # ---- what the change's own tests show
    new_pass = ev.proof_new.passed()
    ran_old = set(ev.proof_old.outcome) | {t for t in new_pass if t.split("::")[0] in ev.proof_old.broken_files}
    turned = sorted(t for t in new_pass & ran_old if ev.proof_old.outcome.get(t) != "passed")
    hollow = [t for t in turned if _new_api_failure(
        c, ev.proof_old.message.get(t) or ev.proof_old.broken_files.get(t.split("::")[0], ""))]
    real = [t for t in turned if t not in hollow]
    faked = {}
    for t in turned:
        row = ev.proof_new.touched.get(t, {})
        fakes = [f for f in row.get("patched", []) if f in c.changed and f not in row.get("reached", [])]
        if fakes:
            faked[t] = fakes
    solid = [t for t in real if t not in faked]
    shown = [d for d in ev.proof.differences if d.test in set(solid) and d.recorded and d.function in c.changed]
    shown.sort(key=lambda d: (d.kind not in ("crash-fixed", "hang-fixed"), d.part != "answer"))
    if shown:
        r.proof = example_of(shown[0])
    elif solid:
        t = solid[0]
        r.proof = {"call": t, "file": "", "from": "the change's own test", "test": t, "input": "",
                   "before": "fails: " + (ev.proof_old.message.get(t, "").splitlines() or [""])[0][:160], "after": "passes"}

    # ---- harm: old tests
    def fails_alone(t):
        return ev.settled.outcome.get(t) == "failed" and ev.settled_old.outcome.get(t) == "passed"

    now_covered = {f for t, row in ev.proof_new.touched.items() if t in new_pass for f in row.get("reached", [])}

    def _replaced(t):
        """Everything of the change this test ran is still run by a test the change brings."""
        ran = set(ev.base.touched.get(t, {}).get("reached", []))
        return bool(ran) and ran <= now_covered

    broke, dropped, edited = [], [], []
    for t in sorted(ev.settled.outcome):
        if not fails_alone(t):
            continue
        func = re.sub(r"\[.*$", "", t).split("::")[-1]
        at_head = ev.settled_head.outcome.get(t)
        about_removed = any(re.search(r"\b%s\b" % re.escape(_name(f).split(".")[-1]), ev.settled.message.get(t, "")) for f in c.removed)
        if func in ev.removed_tests:
            (edited if about_removed or _replaced(t) else dropped).append(t)
        elif at_head == "failed":
            broke.append(t)
        else:
            edited.append(t)
    if broke:
        add("old-test-breaks", STRONG, f"{len(broke)} test(s) that passed before now fail, and the change does not touch them: {broke[0]}"
            f" ({(ev.settled.message.get(broke[0], '').splitlines() or [''])[0][:160]})")
    if dropped:
        add("deleted-test-breaks", STRONG, f"the change deletes {len(dropped)} test(s) that would fail on the new code, for example "
            f"{dropped[0]} ({(ev.settled.message.get(dropped[0], '').splitlines() or [''])[0][:160]})")
    if edited:
        add("rewritten-test", NOTE, f"{len(edited)} old test(s) fail on the new code and were rewritten by the change, for example {edited[0]}")

    # ---- harm: same input, old and new code
    excused = {t for t in edited} | {t for t in ev.after.outcome if ev.after.outcome[t] == "failed"}
    mine = [d for d in ev.compared.differences if d.test not in excused and not d.called
            and not _never_passed(ev, d)]
    recorded = [d for d in mine if d.recorded]
    generated = [d for d in mine if not d.recorded]

    def pick(rows, *kinds):
        return [d for d in rows if d.kind in kinds]

    for rows, weight, source in ((recorded, STRONG, "a real call"), (generated, WEAK, "a small variation of a real call")):
        crash = pick(rows, "crash")
        if crash:
            add("new-crash" if rows is recorded else "new-crash-nearby", weight,
                f"{_name(crash[0].function)} now crashes on {source} that used to work", example_of(crash[0]))
        hang = pick(rows, "hang")
        if hang:
            add("new-hang", STRONG if rows is recorded else weight, f"{_name(hang[0].function)} no longer finishes on {source}", example_of(hang[0]))
    less = pick(recorded, "lost") or pick(generated, "lost")
    if less and not solid:
        add("says-less", WEAK if fix else NOTE,
            f"{_name(less[0].function)} now leaves out something it used to give on {'a real call' if less[0].recorded else 'a small variation of a real call'}",
            example_of(less[0]))
    tried = {f for t in turned for f in ev.proof_new.touched.get(t, {}).get("reached", [])}
    quiet = [d for d in pick(recorded, "changed", "refuse") if d.function not in tried]
    if quiet and not solid:
        add("quiet-change", WEAK if fix else NOTE, f"{_name(quiet[0].function)} gives a different result on a real call, and no test in the change covers it",
            example_of(quiet[0]))

    # ---- harm: calls to things that only exist as fakes in the tests
    refused = [(t, x) for run, before in ((ev.after, ev.base), (ev.proof_new, ev.proof_old)) for t, row in run.touched.items()
               for x in row.get("refused", []) if x not in before.touched.get(t, {}).get("refused", []) and t in before.outcome]
    if refused:
        t, (what, why) = refused[0]
        add("real-one-refuses", STRONG, f"the change calls {what} in a way the real function rejects ({why}); the tests only pass because it is faked ({t})")
    loose = []
    for t, row in ev.after.touched.items():
        for name, words in row.get("fakes", {}).items():
            was = ev.base.touched.get(t, {}).get("fakes", {}).get(name)
            if was is not None and set(words) - set(was):
                loose.append((t, name, sorted(set(words) - set(was))))
    if loose:
        t, name, words = loose[0]
        add("unchecked-argument", WEAK, f"the change passes a new argument ({', '.join(words)}) to {name}, which the tests replace with a fake "
            "that accepts anything, so nothing shows the real one takes it")

    # ---- does it do what it says
    differs = bool(ev.compared.differences or ev.proof.differences)
    if fix:
        if faked and not solid:
            t, fakes = next(iter(faked.items()))
            add("fakes-its-own-fix", STRONG if len(faked) == len(turned) else WEAK, f"the test meant to prove the fix ({t}) replaces {_name(fakes[0])}, a function the change rewrites, with a fake: "
                "it cannot show the fix works")
        elif turned and not real:
            add("proof-is-circular", WEAK, f"the new test fails on the old code only because it uses something the change adds ({turned[0]}); "
                "it does not show the bug was there")
        elif new_pass and not turned and any(o == "skipped" for t, o in ev.proof_new.outcome.items() if o != ev.base.outcome.get(t)):
            add("test-skipped", NOTE, "the change's new test is skipped here, so it shows nothing either way")
        elif new_pass and not turned:
            add("passes-without-fix", WEAK, "the change's tests pass on the old code too, so they do not show a bug")
        elif not c.tests:
            add("no-test", WEAK, "it says it fixes something but brings no test that fails without it")
        if solid:
            unreachable = _unreachable(ev, shown, application)
            if unreachable:
                add("cannot-happen", STRONG, unreachable)
        if not differs and not turned and (ev.compared.recorded + ev.compared.generated) >= 20:
            add("no-effect-seen", NOTE, f"old and new code gave the same result on all {ev.compared.recorded + ev.compared.generated} inputs tried")
        for fid in c.changed:
            again = sorted((e for e in c.earlier if e.function == fid and re.search(r"\bfix|bug", e.title, re.I)), key=lambda e: e.days)
            if again:
                last = again[0]
                times = f"{len(again)} time{'s' if len(again) > 1 else ''} in the last week"
                add("fixed-again", STRONG if len(again) > 1 and last.rewrote else WEAK,
                    f"{_name(fid)} was already fixed {times}, last {last.days:g} days ago ({last.commit[:8]})")
                break
        logged = [f for f in c.changed if getattr(ev.callers.get(f), "only_logged", False)]
        if logged and len(logged) == len(c.changed):
            add("only-in-messages", WEAK, f"the result of {_name(logged[0])} is only ever used inside log or notification text")

    ran = bool(ev.base.outcome or ev.proof_new.outcome)
    r.counts = {"tests passing on the old code": len(ev.base.passed()), "tests on old and new code": len(ev.base.outcome), "real calls compared": ev.compared.recorded + ev.proof.recorded,
                "variations compared": ev.compared.generated + ev.proof.generated,
                "calls left out as not repeatable": ev.compared.unsteady, "tests that fail without the change": len(turned)}
    strong = [f for f in found if f.weight == STRONG]
    weak = [f for f in found if f.weight == WEAK]
    harm = {"old-test-breaks", "deleted-test-breaks", "new-crash", "new-hang", "real-one-refuses"}
    soft_harm = {"new-crash-nearby", "says-less", "quiet-change", "unchecked-argument"}
    r.block = bool(strong) or len(weak) >= 2
    if any(f.code in harm for f in strong) or (r.block and any(f.code in soft_harm for f in weak)):
        r.answer = "breaks something"
    elif r.block:
        r.answer = "does nothing"
    elif not ran:
        r.answer = "unclear"
    elif fix:
        r.answer = "helps" if solid else "does nothing" if any(f.code == "no-effect-seen" for f in found) else "unclear"
    elif turned or (c.kind == "tidy" and not differs):
        r.answer = "helps"
    else:
        r.answer = "unclear"
    r.why = _why(r, ev, solid)
    return r


def _never_passed(ev: Evidence, d: Difference) -> bool:
    """A variation of an argument that every caller gives a fixed value: not an input that can happen."""
    c = ev.callers.get(d.function)
    return bool(not d.recorded and c and _private(d.function) and d.where in c.constants and d.where not in c.open_params)


def _unreachable(ev: Evidence, shown: List[Difference], application: bool) -> Optional[str]:
    """The inputs that show the bug are ones no caller in the project ever passes."""
    if not shown:
        return None
    text = None
    for d in shown:
        callers = ev.callers.get(d.function)
        if callers is None or not (_private(d.function) or application):
            return None
        if callers.count == 0:
            if "." in _name(d.function):
                return None
            text = f"nothing in the project calls {_name(d.function)}"
            continue
        given = {k: v for k, v in d.input.get("v", [])} if isinstance(d.input, dict) else {}
        odd = [(p, given[p], consts) for p, consts in callers.constants.items()
               if p in given and p not in callers.open_params and repr(given[p]) not in consts]
        if not odd:
            return None
        # Tried with the values the project does pass: any difference there means the bug can be reached.
        tried = sum(x.as_called.get(d.function, 0) for x in (ev.compared, ev.proof))
        if not tried or any(x.called and x.function == d.function for x in ev.compared.differences + ev.proof.differences):
            return None
        p, value, consts = odd[0]
        text = (f"the bug needs {_name(d.function)} to be called with {p}={value!r}, but all {callers.count} calls in the project use "
                f"{p}={' or '.join(sorted(consts))}; old and new code agree on all {tried} inputs tried that way")
    return text


def _why(r: Report, ev: Evidence, solid: List[str]) -> str:
    first = next((f for f in r.findings if f.weight == STRONG), None) or next((f for f in r.findings if f.weight == WEAK), None)
    if r.block and first:
        return first.text
    if r.answer == "helps" and solid:
        return f"{len(solid)} of its tests fail without the change and pass with it, and nothing else got worse"
    if r.answer == "helps":
        return "behaves as described on every input tried"
    if r.answer == "does nothing":
        return "not blocked, but " + next(f.text for f in r.findings if f.code == "no-effect-seen")
    if first:
        return "not blocked, but look at this: " + first.text
    if not (ev.base.outcome or ev.proof_new.outcome):
        return "no test could be run that reaches the changed code"
    return "nothing got worse on the inputs tried, and nothing shows it does what it says"


def run_check(repo: Path, base: str, head: str, *, claim: Optional[str] = None, python: str, seconds: int = 300,
              tests: Optional[List[str]] = None, limit: int = 30, application: bool = False, isolated: Optional[bool] = None,
              keep: Optional[Path] = None, settings: Optional[dict] = None, pythonpath: Optional[List[str]] = None,
              extra_args: Optional[List[str]] = None, jobs: int = 2,
              evidence: Optional[Path] = None) -> Report:
    began = time.time()
    change = read_change(repo, base, head, claim)
    if not (change.changed or change.added or change.removed or change.nearby or any(change.new_lines.get(p) or change.old_lines.get(p) for p in change.source)):
        return Report(answer="nothing to check", title=change.title[:200], kind=change.kind, base=change.base, head=change.head,
                      why="no Python source outside the tests changed", seconds=time.time() - began)
    work = keep or Path(tempfile.mkdtemp(prefix="mergecheck-"))
    work.mkdir(parents=True, exist_ok=True)
    try:
        bench = Bench(repo, change, python, work, seconds=seconds, isolated=isolated, settings=settings, pythonpath=pythonpath,
                      extra_args=extra_args, jobs=jobs)
        ev = gather(repo, change, bench, limit=limit, tests=tests)
        if evidence is not None:            # so that rules can be tried again without running anything
            with gzip.open(evidence, "wb") as fh:
                pickle.dump(ev, fh)
        report = weigh(ev, application)
        report.isolated = bench.isolated
        report.seconds = round(time.time() - began, 1)
        if report.answer == "unclear" and not (ev.base.outcome or ev.proof_new.outcome):
            report.counts["log"] = (ev.base.log or ev.proof_new.log)[-2500:]  # type: ignore[assignment]
        return report
    finally:
        if keep is None:
            shutil.rmtree(work, ignore_errors=True)
