"""The multi-step solver: look, change, test, repeat, and stop on proof.

The cycle's plan and generate steps each get one reply, written without seeing
the failing test or the effect of an edit. This loop gives the model dozens of
small steps on a copy of the repository (solver_tools), and is what improvement.py calls
in their place when `enable_solver` is on.

It never decides that a change is good. `gate`, passed in by the cycle, runs
the cycle's own checks; the loop only relays what they say while the model can
still act on it. What comes out goes through review and every gate again.

Three kinds of job:
  fix     tests fail now; make them pass without touching them.
  hunt    the suite is green and somebody claims a bug. The source stays locked
          until a new test has failed on it.
  change  anything else (tests, refactors, docs); done when the model says so
          and the gates agree.
"""

import ast
import datetime
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from . import lifecycle, llm, prompts
from .retry import is_daily_quota_exhausted, is_retryable
from .solver_protocol import (
    TOOLS, Action, Reply, Step, action_line, read_reply, render,
)
from .solver_tools import (
    FileEdit, TestRun, Workspace, clip, describe, is_test_path, rewritten_tests,
)

log = logging.getLogger(__name__)

MAX_ACTIONS_PER_REPLY = 8
MAX_REPLY_RESULT_CHARS = 40_000
MAX_IDLE_REPLIES = 5       # in a row with nothing that could be run
MAX_REPEAT_REPLIES = 3     # in a row that only repeat what was already done
MAX_FAILED_REQUESTS = 6    # in a row, over all models
LOOK_ONLY_NUDGE = 8        # replies without an edit
REPLY_TOKENS = 16_000
CONTEXT_TOKENS = 60_000    # weak models lose the thread long before their window ends
OPENING_CHARS = 60_000

# gate(changes, before, after, run_on_old_source) -> why the change is refused, or None
Gate = Callable[[List[FileEdit], Any, Any, Callable], Optional[str]]


@dataclass
class Settings:
    max_requests: int = 30
    max_tokens: int = 1_500_000
    max_seconds: int = field(  # a model on this machine needs longer
        default_factory=lambda: int(os.environ.get("SOLVER_MAX_SECONDS") or 1_500))
    tool_mode: str = "auto"  # auto | native | text
    fallback_models: Tuple[str, ...] = ()


@dataclass
class Job:
    kind: str
    description: str
    target_files: Sequence[str] = ()
    evidence: str = ""


@dataclass
class Report:
    solved: bool
    reason: str = ""  # why it stopped, for the record; empty when solved
    summary: str = ""
    claim: str = ""   # the bug actually proved, when it is not the one given
    changes: List[FileEdit] = field(default_factory=list)
    usage: Dict[str, int] = field(default_factory=dict)
    stats: Dict[str, Any] = field(default_factory=dict)


class Stop(Exception):
    """The loop cannot go on; the message says why."""


class Solver:
    def __init__(self, client: Any, model: str, job: Job, workspace: Workspace, gate: Gate,
                 settings: Optional[Settings] = None):
        self.client, self.job, self.ws, self.gate = client, job, workspace, gate
        self.settings = settings or Settings()
        self.models = list(dict.fromkeys([model, *self.settings.fallback_models]))
        self.native = self.settings.tool_mode != "text"
        self.context = min(CONTEXT_TOKENS, llm.model_input_budget(model))
        self.steps: List[Step] = []
        self.requests = 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        self.events: List[str] = []  # what went wrong on the way, for the record
        self.deadline = time.monotonic() + self.settings.max_seconds
        self.before: Optional[TestRun] = None
        self.goals: FrozenSet[str] = frozenset()
        self.red: Set[str] = set()  # hunt: new tests seen failing on the untouched source
        # Results for the current version of the code only.
        self._seen: Dict[str, str] = {}
        self._seen_version = 0
        self._passed: Set[str] = set()
        self._failed: Set[str] = set()
        self._ran_at = -1
        self._insisted_at = -1
        self._verdict: Tuple[int, Optional[str]] = (-1, None)
        self._last_edit = 0
        self._claim = ""
        self._summary = ""
        self._brief = ""

    # -- the loop ----------------------------------------------------------

    def run(self) -> Report:
        try:
            self._start()
        except Stop as stop:
            return self._report(str(stop))
        except Exception as exc:
            log.exception("[solver] could not start")
            return self._report(f"solver error: {type(exc).__name__}: {exc}"[:300])
        return self._loop()

    def resume(self, feedback: str) -> Report:
        """Go on after a reviewer or a gate said no, with what is left of the budget."""
        if not self.steps:
            return self._report("nothing to resume")
        self.steps[-1].note = "\n\n".join(filter(None, [self.steps[-1].note, feedback]))
        self._insisted_at, self._verdict = -1, (-1, None)
        self.events.append("resumed")
        return self._loop(after_edit=self.ws.version)

    def _loop(self, after_edit: int = -1) -> Report:
        idle = repeats = 0
        try:
            while True:
                self._check_budget()
                reply = self._ask()
                step, fresh = self._act(reply)
                self.steps.append(step)
                if not reply.actions:
                    idle += 1
                    self._no_action(step, idle)
                    continue
                idle = 0
                ended = next((a for a in reply.actions if a.name in ("done", "give_up") and not a.problem), None)
                if ended is not None and ended.name == "give_up":
                    raise Stop(f"gave up: {ended.args.get('reason') or 'no reason given'}"[:500])
                # After feedback the code has to change before it can pass again.
                if self.ws.version != after_edit and self._finished(step, ended):
                    return self._report("")
                repeats = 0 if fresh else repeats + 1
                if repeats >= MAX_REPEAT_REPLIES:
                    raise Stop("stuck: the model kept repeating what it had already done")
                if repeats:
                    self._say(step, "You have already done exactly this and the code has not changed since. "
                                    "Do something different: make an edit, or look somewhere else.")
                self._status(step)
        except Stop as stop:
            return self._report("" if self._good_part(after_edit) else str(stop))
        except Exception as exc:  # the cycle has to be told, not taken down
            log.exception("[solver] crashed")
            return self._report(f"solver error: {type(exc).__name__}: {exc}"[:300])

    def _check_budget(self) -> None:
        if lifecycle.is_shutting_down():
            raise Stop("shutdown requested")
        if self.requests >= self.settings.max_requests:
            raise Stop(f"out of requests ({self.requests} used)")
        if sum(self.usage.values()) >= self.settings.max_tokens:
            raise Stop(f"out of tokens ({sum(self.usage.values())} used)")
        if time.monotonic() > self.deadline:
            raise Stop(f"out of time ({self.settings.max_seconds}s)")

    def _report(self, reason: str) -> Report:
        solved = not reason
        log.info("[solver] %s after %d requests, %d steps%s", "solved" if solved else "stopped",
                 self.requests, len(self.steps), f": {reason}" if reason else "")
        return Report(
            solved=solved, reason=reason, summary=self._summary, claim=self._claim if solved else "",
            changes=self.ws.changes(), usage=dict(self.usage),
            stats={"requests": self.requests, "steps": len(self.steps), "kind": self.job.kind,
                   "native": self.native, "model": self.models[0] if self.models else "",
                   "proved": sorted(self.red)[:5], "events": self.events[-20:], "reason": reason[:300]})

    @staticmethod
    def _say(step: Step, text: str) -> None:
        step.note = "\n\n".join(filter(None, [step.note, text]))

    # -- opening -----------------------------------------------------------

    def _start(self) -> None:
        if self.job.kind == "fix":
            self.before = self.ws.test()
            if not self.before.outcome.total:
                raise Stop(f"the test suite does not run: {self.before.outcome.stdout.strip()[-300:]}")
            self.goals = self.before.failed_ids | self.before.error_ids
            if not self.goals:
                raise Stop("the failing tests do not fail here (no network, clean home)")
        self._brief = self._opening()

    def _opening(self) -> str:
        parts = [f"## Task\n{self.job.description}"]
        if self.job.evidence:
            parts.append(f"## Evidence given\n{self.job.evidence}")
        if self.job.kind == "fix":
            assert self.before is not None
            parts.append(f"## Failing tests\n{describe(self.before)}")
            parts.append(f"## Those tests\n{self._test_sources()}")
            files = self._modules_under_test()
        else:
            files = [p for p in self.job.target_files if self.ws.text(p) is not None]
        left = OPENING_CHARS - sum(map(len, parts))
        for path in files:
            text = self.ws.text(path) or ""
            shown = self.ws.read(path) if text.count("\n") <= 150 else f"{path}\n{self.ws.outline(path)}"
            if len(shown) > left:
                continue
            left -= len(shown)
            parts.append(f"## {path}\n{shown}")
        return "\n\n".join(parts)

    def _test_sources(self) -> str:
        """The failing tests' own code, so that nobody has to ask for it."""
        out, size = [], 0
        for test_id in sorted(self.goals):
            path, _, rest = test_id.partition("::")
            name = rest.split("::")[-1].split("[")[0]
            span = _function_span(self.ws.text(path) or "", name) if name else None
            if span is None:
                continue
            shown = self.ws.read(path, *span)
            if shown in out or size + len(shown) > 14_000:
                continue
            size += len(shown)
            out.append(shown)
        return "\n\n".join(out) or "(read them)"

    def _modules_under_test(self) -> List[str]:
        """Source files the failing test files import, most mentioned first."""
        known = {p.rsplit("/", 1)[-1][:-3]: p for p in self.ws.paths()
                 if p.startswith("src/ouroboros/") and p.endswith(".py")}
        shown = "\n".join(f"{d.traceback}\n{d.message}" for d in self.before.outcome.failure_details)
        counts: Dict[str, int] = {}
        for test_file in {g.split("::")[0] for g in self.goals}:
            text = self.ws.text(test_file) or ""
            for name, path in known.items():
                n = len(re.findall(rf"\b{re.escape(name)}\b", text))
                if n and re.search(rf"^\s*(?:from|import)\b.*\b{re.escape(name)}\b", text, re.M):
                    counts[path] = counts.get(path, 0) + n + 100 * shown.count(path)
        return sorted(counts, key=lambda p: -counts[p])[:4]

    def _messages(self) -> List[Dict[str, str]]:
        system = prompts.load_program_section("solve") + "\n\n" + prompts.load_program_section(
            {"fix": "solve_fix", "hunt": "solve_hunt"}.get(self.job.kind, "solve_change"))
        if not self.native:
            system += "\n\n" + prompts.load_program_section("solve_text")
        opening = [{"role": "system", "content": system}, {"role": "user", "content": self._brief}]
        folded = any(s.folded for s in self.steps)
        messages = render(opening, self.steps, self.context)
        if any(s.folded for s in self.steps) and self.ws.changes():
            if not folded:
                self.events.append(f"history folded at request {self.requests}")
            # The edits themselves may be folded away now; the result must not be.
            messages[-1] = {**messages[-1], "content":
                            f"{messages[-1]['content']}\n\nYour changes so far:\n{self.ws.diff()}"}
        return messages

    # -- asking ------------------------------------------------------------

    def _ask(self) -> Reply:
        """One usable reply, whatever it takes within the budget."""
        failures = 0
        while True:
            self._check_budget()
            if not self.models:
                raise Stop("LLM error: every configured model is gone")
            model = self.models[0]
            kwargs: Dict[str, Any] = {
                "model": model, "messages": self._messages(), "retry": False, "retry_empty": False,
                **llm._completion_token_kwargs(model, REPLY_TOKENS)}
            if self.native:
                kwargs.update(tools=TOOLS, tool_choice="auto")
            self.requests += 1
            try:
                resp = llm.create_completion(self.client, **kwargs)
                error = _error_in(resp)
                if error is not None:
                    raise error
            except Exception as exc:  # sorted by what can be done about it
                failures += 1
                self._recover(exc, failures)
                continue
            self._count(resp, kwargs["messages"])
            return read_reply(resp)

    def _count(self, resp: Any, messages: List[Dict[str, Any]]) -> None:
        usage = getattr(resp, "usage", None)
        for key in self.usage:
            value = getattr(usage, key, None)
            if isinstance(value, int):
                self.usage[key] += value
            elif key == "prompt_tokens":  # not reported: the budget still has to count
                self.usage[key] += llm._messages_tokens(messages)

    def _recover(self, exc: Exception, failures: int) -> None:
        """Make the next attempt different, or stop."""
        text = f"{type(exc).__name__}: {exc}"
        status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        log.warning("[solver] request %d failed: %s", self.requests, text[:300])
        self.events.append(f"request {self.requests}: {text[:160]}")
        if is_daily_quota_exhausted(exc):
            raise Stop(f"LLM error: daily quota spent ({text[:200]})")
        if self.native and _no_tools(status, text):
            self._use_text("the model takes no tools")
        elif _too_long(status, text) and self.context > 8_000:
            self.context //= 2
        elif _model_gone(status, text):
            self._next_model(text)
        elif not is_retryable(exc) and not isinstance(exc, ValueError):  # ValueError: a body that was not JSON
            raise Stop(f"LLM error: {text[:300]}")
        elif failures >= MAX_FAILED_REQUESTS:
            raise Stop(f"LLM error: {failures} requests in a row failed ({text[:200]})")
        else:
            if failures % 3 == 0 and len(self.models) > 1:
                self.models.append(self.models.pop(0))  # busy, not gone: it goes to the back
                self.events.append(f"model busy, trying {self.models[0]}")
            else:
                self._wait(_wait_seconds(exc, failures))

    def _next_model(self, text: str) -> None:
        gone = self.models.pop(0)
        suggested = llm._suggested_slug(text)
        # Never from a free model to a paid one (see llm.review_code_changes).
        if suggested and suggested != gone and (suggested.endswith(":free") or not gone.endswith(":free")):
            self.models.insert(0, suggested)
        if not self.models:
            raise Stop(f"LLM error: model {gone} is gone and there is no fallback ({text[:200]})")
        log.warning("[solver] model %s is gone; going on with %s", gone, self.models[0])
        self.events.append(f"model {gone} gone, using {self.models[0]}")
        self.context = min(self.context, llm.model_input_budget(self.models[0]))

    def _use_text(self, why: str) -> None:
        if self.settings.tool_mode == "native":
            raise Stop(f"LLM error: {why}, and solver_tool_mode is native")
        self.native = False
        self.events.append(f"switched to text commands: {why}")

    def _wait(self, seconds: float) -> None:
        if time.monotonic() + seconds > self.deadline:
            raise Stop("out of time while waiting for a busy model")
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > 0:
            if lifecycle.is_shutting_down():
                raise Stop("shutdown requested")
            time.sleep(min(left, 1.0))

    # -- acting ------------------------------------------------------------

    def _no_action(self, step: Step, idle: int) -> None:
        reply = step.reply
        kind = "empty" if reply.empty else ("cut off" if reply.truncated else "without an action")
        self.events.append(f"reply {self.requests}: {kind}")
        if idle >= MAX_IDLE_REPLIES:
            raise Stop(f"the model returned nothing usable {idle} times in a row (last: {kind})")
        if idle >= 2 and self.native and self.settings.tool_mode == "auto":
            self._use_text(f"{idle} replies without an action")
        elif idle >= 3 and len(self.models) > 1:
            self.models.append(self.models.pop(0))
            self.events.append(f"trying {self.models[0]}")
        how = ("Call one of the tools." if self.native else
               "Write a command on its own line, for example:\nREAD src/ouroboros/llm.py 1-80")
        if reply.truncated:
            self._say(step, "Your reply was cut off by the length limit before it held an action. "
                            f"Think less and keep it short. {how}")
        else:
            self._say(step, "\n".join([*reply.problems, f"That reply held no action I could run. {how}"]))

    def _act(self, reply: Reply) -> Tuple[Step, bool]:
        """Run a reply's actions in order. Also: did it do anything new?"""
        step = Step(reply, [])
        extra = len(reply.actions) - MAX_ACTIONS_PER_REPLY
        reply.actions = reply.actions[:MAX_ACTIONS_PER_REPLY]
        fresh = broken = False
        size = 0
        for action in reply.actions:
            if action.problem:
                result = f"error: {action.problem}"
                fresh = True
            elif broken and action.name in ("test", "done"):
                result = "not run, because an edit before it in this reply failed"
            elif (reply.truncated and reply.native and action is reply.actions[-1]
                  and action.name in ("edit", "create", "python")):
                # Some gateways close the JSON of a call the limit cut in half.
                result = "error: not run, because the reply was cut off inside it; send it again, smaller"
                fresh = True
            else:
                if self._seen_version != self.ws.version:
                    self._seen, self._seen_version = {}, self.ws.version
                key = json.dumps([action.name, action.args], sort_keys=True, default=str)
                if key in self._seen:
                    result = f"(the same as before; the code has not changed)\n{self._seen[key]}"
                else:
                    result = self._try(action)
                    fresh = True
                    if self._seen_version == self.ws.version and action.name not in ("done", "give_up"):
                        self._seen[key] = result
            if action.name in ("edit", "create", "undo"):
                broken = broken or result.startswith("error:")
            size += len(result)
            if size > MAX_REPLY_RESULT_CHARS:
                result = clip(result, 1_000) if len(result) > 1_000 else result
            step.results.append(result)
        if extra > 0:
            self._say(step, f"Only the first {MAX_ACTIONS_PER_REPLY} actions of a reply are run; {extra} were not.")
        if reply.problems and reply.actions:
            self._say(step, "Not run: " + "; ".join(reply.problems))
        if reply.truncated and reply.actions:
            self._say(step, "Your reply was cut off by the length limit; what came after the last action is lost.")
        log.info("[solver] step %d: %s", len(self.steps) + 1,
                 "; ".join(f"{action_line(a)[:80]} -> {r.splitlines()[0][:80] if r else ''}"
                           for a, r in zip(reply.actions, step.results)) or "no action")
        return step, fresh

    def _try(self, action: Action) -> str:
        try:
            return self._do(action)
        except Exception as exc:  # one odd action must not end the job
            log.warning("[solver] %s failed", action_line(action)[:200], exc_info=True)
            return f"error: {type(exc).__name__}: {exc}"[:500]

    def _do(self, action: Action) -> str:
        a, ws = action.args, self.ws
        if action.name == "read":
            return ws.read(a["path"], a.get("start"), a.get("end"))
        if action.name == "grep":
            return ws.grep(a["pattern"], a.get("path", ""))
        if action.name == "python":
            return ws.python(a["code"])
        if action.name == "test":
            targets, why = ws.targets(a.get("target", ""))
            return f"error: {why}" if why else self._test(targets)
        if action.name == "undo":
            return ws.undo(a.get("path", ""))
        if action.name in ("edit", "create"):
            why = self._locked(action)
            if why:
                return f"error: {why}"
            if action.name == "edit" and a["old"] in a["new"] and a["new"] in (
                    ws.text(ws.clean_path(a["path"])) or ""):
                return "error: that edit is already in the file; sent again it would only be there twice"
            if action.name == "edit":
                result = ws.edit(a["path"], a["old"], a["new"])
            else:
                result = ws.create(a["path"], a["content"])
            if not result.startswith("error:"):
                self._last_edit = self.requests
            return result
        if action.name == "done":
            self._summary = a.get("summary", "")[:1_000]
            self._claim = a.get("claim", "")[:500]
        return "noted"

    def _locked(self, action: Action) -> Optional[str]:
        """Why this job does not allow this edit now, or None."""
        path = self.ws.clean_path(action.args["path"])
        if self.job.kind == "change":
            return None
        if not is_test_path(path):
            if self.job.kind == "hunt" and not self.red:
                return ("the source is locked until a new test of yours has failed on it. Write that test first, "
                        "in a new file under tests/")
            return None
        old = self.ws.original(path)
        if old is None:
            return "tests/conftest.py changes every test; use another file" if path.endswith("conftest.py") else None
        now = self.ws.text(path) or ""
        if action.name == "edit":
            # Tried on the text alone: the rule is about the result, not the edit.
            new, errors = llm.apply_edit_blocks({path: now}, [(path, action.args["old"], action.args["new"])])
            if not errors and not rewritten_tests(old, new.get(path, now)):
                return None
            if errors:
                return None  # edit() reports the mismatch better
        return ("existing tests say what the code must do and may not be changed or removed here. Fix the code; "
                "put a new test in a new file")

    # -- testing -----------------------------------------------------------

    def _test(self, targets: Sequence[str]) -> str:
        run = self.ws.test(targets)
        self._take(run)
        known = (self.before.failed_ids | self.before.error_ids) - self.goals if self.before else frozenset()
        bad = run.failed_ids | run.error_ids
        text = describe(run, bad - known if known else None)
        return f"{text}{self._prove_red(run)}"

    def _take(self, run: TestRun) -> None:
        if self._ran_at != self.ws.version:
            self._passed, self._failed, self._ran_at = set(), set(), self.ws.version
        bad = run.failed_ids | run.error_ids
        self._passed = (self._passed | run.passed_ids) - bad
        self._failed = (self._failed - run.passed_ids) | bad

    def _prove_red(self, run: TestRun) -> str:
        """Hunt: note new tests that fail on the untouched source, and unlock it."""
        if self.job.kind != "hunt" or self.ws.changed(tests=False):
            return ""
        mine = set(self.ws.changed(tests=True))
        new = {t for t in run.failed_ids if t.split("::")[0] in mine and not self._existed(t)}
        if new and not new <= self.red:
            self.red |= new
            return ("\nThat is a new test failing on the current code, so the source is unlocked. First make sure it "
                    "fails for the reason you claim and that what it expects is really what the code promises; "
                    "then fix the source.")
        if mine and not self.red:
            if any(t.split("::")[0] in mine for t in run.error_ids):
                return "\nYour test file does not load, which shows no bug. Fix the test."
            if any(t.split("::")[0] in mine for t in run.passed_ids):
                return ("\nYour test passes on the current code, so it shows no bug. Test another input, find a real "
                        "bug nearby, or give up.")
        return ""

    def _existed(self, test_id: str) -> bool:
        path, _, rest = test_id.partition("::")
        return _function_span(self.ws.original(path) or "", rest.split("::")[-1].split("[")[0]) is not None

    def _auto_targets(self) -> List[str]:
        """What to run after an edit when the model did not ask: the tests that decide."""
        if self.job.kind == "fix":
            return sorted({g.split("::")[0] for g in self.goals})
        return self.ws.changed(tests=True)

    def _goals_met(self) -> bool:
        if self._ran_at != self.ws.version or not self.ws.changed(tests=False):
            return False
        if self.job.kind == "fix":
            return self.goals <= self._passed
        if self.job.kind == "hunt":
            files = set(self.ws.changed(tests=True))
            return bool(self.red & self._passed) and not any(t.split("::")[0] in files for t in self._failed)
        return False

    def _finished(self, step: Step, done: Optional[Action]) -> bool:
        """Run what decides, and hold the change against the cycle's gates."""
        edited = any(a.name in ("edit", "create", "undo") and not r.startswith("error:")
                     for a, r in zip(step.reply.actions, step.results))
        failed_edit = any(a.name in ("edit", "create") and r.startswith("error:")
                          for a, r in zip(step.reply.actions, step.results))
        if (edited or done) and self._ran_at != self.ws.version and self.ws.changes() and not failed_edit:
            targets = self._auto_targets()
            if targets:
                self._say(step, f"After your edit, {' '.join(targets)}:\n{self._test(targets)}")
        if done is not None and failed_edit:
            return False
        if not self._goals_met():
            if done is None:
                fixed = self._files_fixed()
                if edited and fixed:
                    self._say(step, f"All of {', '.join(fixed)} passes now. If what still fails is another problem "
                                    "that you cannot fix here, say you are done.")
                return False
            if self.job.kind == "fix" and self._insisted_at != self.ws.version:
                self._insisted_at = self.ws.version
                left = sorted(self.goals - self._passed)
                self._say(step, f"Not done: {len(left)} of the failing tests still fail: {', '.join(left[:5])}. Go on. "
                                "Only if the rest has a cause outside this repository, send done again.")
                return False
        if self._verdict[0] == self.ws.version:
            if done is None:  # said once already, and nothing has changed since
                return False
        else:
            self._verdict = (self.ws.version, self._refused())
        why = self._verdict[1]
        if why is None:
            return True
        self._say(step, f"Not finished yet: {why}")
        return False

    def _files_fixed(self) -> List[str]:
        """Fix: test files whose failing tests all pass now, while others still fail."""
        if self.job.kind != "fix" or self._ran_at != self.ws.version or not self.ws.changed(tests=False):
            return []
        left = {g.split("::")[0] for g in self.goals - self._passed}
        return sorted({g.split("::")[0] for g in self.goals} - left) if left else []

    def _good_part(self, after_edit: int) -> bool:
        """Stopped with one bug fixed and an unrelated one left: keep the fix if the
        gates take it. They refuse one that leaves failures in a file it touched."""
        fixed = self._files_fixed()
        if not fixed or self.ws.version == after_edit or lifecycle.is_shutting_down():
            return False
        try:
            why = self._verdict[1] if self._verdict[0] == self.ws.version else self._refused()
        except Exception:
            log.exception("[solver] could not check the part that was fixed")
            return False
        if why is None:
            self.events.append(f"kept a part: {', '.join(fixed)}"[:160])
        return why is None

    def _refused(self) -> Optional[str]:
        """What the cycle's gates say about the code as it is, or None."""
        changes = self.ws.changes()
        if not changes:
            return "you have changed nothing. Make the change, or give up and say why."
        if self.job.kind == "hunt" and not self.red:
            return "no new test has failed on the original code yet, so no bug has been shown."
        if self.before is None:
            self.before = self.ws.test(overrides={c.file_path: self.ws.original(c.file_path) for c in changes})
        after = self._settled(self.ws.test())
        self._take(after)
        why = self.gate(changes, self.before.outcome, after.outcome, self._on_old_source(changes))
        if why:
            new = (after.failed_ids | after.error_ids) - self.before.failed_ids - self.before.error_ids
            self.events.append(f"gate at request {self.requests}: {why[:120]}")
            if new:
                why += "\n" + describe(after, frozenset(new))
        return why

    def _settled(self, after: TestRun) -> TestRun:
        """Run newly failing tests once more alone: a flaky one is not the model's doing."""
        new = (after.failed_ids | after.error_ids) - self.before.failed_ids - self.before.error_ids
        if not new or len(new) > 10:
            return after
        again = self.ws.test(sorted(new))
        flaky = new & again.passed_ids
        if not flaky:
            return after
        self.events.append(f"flaky: {', '.join(sorted(flaky))[:160]}")
        o = after.outcome
        o.failed -= len(flaky & after.failed_ids)
        o.errors -= len(flaky & after.error_ids)
        o.passed += len(flaky)
        o.failure_details = [d for d in o.failure_details if f"{d.file}::{d.test_name}" not in flaky]
        if not o.failed and not o.errors and o.returncode == 1:
            o.returncode = 0
        return TestRun(o, after.passed_ids | flaky, after.failed_ids - flaky, after.error_ids - flaky)

    def _on_old_source(self, changes: List[FileEdit]) -> Callable[[Path, List[str]], Tuple[int, int, int, str]]:
        """lessons.reproduction_failure's runner: new tests, original source."""
        old = {c.file_path: (c.original_content if c.existed_before else None)
               for c in changes if not is_test_path(c.file_path)}

        def run(_root: Path, paths: List[str]) -> Tuple[int, int, int, str]:
            o = self.ws.test(paths, overrides=old).outcome
            return o.returncode, o.failed, o.errors, o.stdout
        return run

    def _status(self, step: Step) -> None:
        left = self.settings.max_requests - self.requests
        changed = ", ".join(c.file_path for c in self.ws.changes()) or "nothing"
        line = f"[{left} replies left; changed so far: {changed}]"
        if self.requests - self._last_edit >= LOOK_ONLY_NUDGE and not self.ws.changes():
            line += " You have only been looking. Make your best edit now; the tests will tell if it is wrong."
        elif left <= 4:
            line += " Nearly out of replies: make the edit you believe in most."
        self._say(step, line)


def _function_span(source: str, name: str) -> Optional[Tuple[int, int]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            return first, node.end_lineno or node.lineno
    return None


# -- sorting errors ----------------------------------------------------------

class GatewayError(RuntimeError):
    """An error a gateway sent as a 200, with an `error` where the reply should be."""

    def __init__(self, message: str, code: Optional[int]):
        super().__init__(message)
        self.status_code = code


def _error_in(resp: Any) -> Optional[GatewayError]:
    if getattr(resp, "choices", None):
        return None
    error = getattr(resp, "error", None)
    if not isinstance(error, dict):
        return None
    code = error.get("code")
    return GatewayError(str(error.get("message") or error)[:500], code if isinstance(code, int) else 502)


def _no_tools(status: Any, text: str) -> bool:
    return status in (400, 404, 405, 422, 501) and re.search(r"\btools?\b|function.?call", text, re.I) is not None


def _too_long(status: Any, text: str) -> bool:
    return status == 413 or (status in (400, 422) and re.search(
        r"context.{0,20}(length|window)|too (long|large|many tokens)|maximum.{0,30}tokens|exceed.{0,30}tokens",
        text, re.I) is not None)


def _model_gone(status: Any, text: str) -> bool:
    if status in (402, 403, 404, 410):
        return True
    return status == 400 and re.search(r"model.{0,60}(not |no longer|invalid|unknown|unavailable|deprecated)"
                                       r"|(not a valid|invalid|unknown) model", text, re.I) is not None


def _wait_seconds(exc: BaseException, failures: int) -> float:
    """What the gateway asked for, else longer every time. A minute is the most a
    per-minute limit can need."""
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        after = float(headers.get("retry-after") or 0)
    except (TypeError, ValueError):
        after = 0.0
    if not after:
        found = re.search(r"X-RateLimit-Reset'?\"?:\s*'?\"?(\d{13})", str(exc))
        reset = headers.get("x-ratelimit-reset") or (found.group(1) if found else "")
        if str(reset).isdigit() and len(str(reset)) == 13:
            after = int(reset) / 1000 - time.time()
    return min(max(after, 5.0 * 2 ** (failures - 1) if not after else 1.0), 65.0)


# -- the daily ledger --------------------------------------------------------

_LEDGER = Path.home() / ".cache" / "ouroboros" / "solver-requests.json"


def _today() -> str:
    # UTC: that is when the gateway's daily quota starts over.
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def requests_today() -> int:
    try:
        return int(json.loads(_LEDGER.read_text(encoding="utf-8")).get(_today(), 0))
    except (OSError, ValueError, AttributeError):
        return 0


def add_requests(count: int) -> None:
    try:
        _LEDGER.parent.mkdir(parents=True, exist_ok=True)
        _LEDGER.write_text(json.dumps({_today(): requests_today() + count}), encoding="utf-8")
    except OSError as exc:
        log.warning("[solver] could not write %s: %s", _LEDGER, exc)
