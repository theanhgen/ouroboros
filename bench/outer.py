"""The outer loop: edit program.md for the top habit, keep the edit only if the score rises.

  python bench/outer.py --nightly [--open-pr]   # the scheduled job: every step that is due,
                                                # on the paid allowance, until it or the night ends

By hand, one step per invocation on the live agent's OpenRouter key and inside
the bench's daily cap (common.DAILY_CAP, shared with every run.py run):

  python bench/outer.py                     # screen one new edit on smoke
  python bench/outer.py --confirm <exp-id>  # one paired replicate on confirm
  python bench/outer.py --heldout <exp-id>  # heldout check of a kept edit [--open-pr]

Screening only filters: a candidate that beats main's mean on the 10 smoke
tasks by a task goes on to confirmation. Keeping is decided on the other 19 dev
tasks, with fresh main and candidate runs side by side (order alternating), up
to MAX_REPLICATES days, by an exact one-sided McNemar test on the
(task, replicate) pairs where the two disagree. A kept edit still needs a
heldout check before --open-pr will open a PR.

Every step is a row in bench/experiments.tsv, so the next edit can see what was
already tried. The editor model gets no tools and never sees bench/tasks: only
program.md, the code that sends it, failure signatures with scrubbed log lines,
and past experiments.

The level above (the recursion): the editor's own instructions are a file too,
seeded from bench/editor.md. Once an editor has produced META_N screens, the
same model rewrites those instructions from the edits they led to and how each
scored. The rewrite is tried on alternate screens against the incumbent, and is
adopted only if its edits score higher on smoke (one-sided exact permutation
test, p <= KEEP_P). The prompt that rewrites editors (META_SYSTEM) is fixed: the
recursion stops there, by design.

  python bench/outer.py --auto [--open-pr]  # whatever step is due next
  python bench/outer.py --report            # trend: main's score, editors, experiments

Why --nightly exists: on the shared free quota no experiment ever ran. An idea
takes two reference runs of main, a screen, up to three paired replicates and a
held-out check, about 1,300 requests, and one invocation did one step inside
300 requests a day that other bench runs also drew on. The first step found 89
left and stopped. The nightly job has its own key and its own cap in dollars
(allowance.py, zero until the owner sets it), and does step after step.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import fcntl
import hashlib
import itertools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import allowance  # noqa: E402
import common  # noqa: E402
import habits  # noqa: E402
import paid_gateway  # noqa: E402
import run as bench_run  # noqa: E402

OPENROUTER = "https://openrouter.ai/api/v1"
EDITOR_BASE_URL = os.environ.get("BENCH_EDITOR_BASE_URL") or os.environ.get("BENCH_LLM_BASE_URL") or OPENROUTER
EDITOR_MODEL = os.environ.get("BENCH_EDITOR_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b:free"
PROGRAM_REL = "src/ouroboros/program.md"
EXPERIMENTS = common.BENCH / "experiments.tsv"
EXP_FIELDS = ("exp_id", "date", "step", "base_sha", "cand_sha", "branch", "editor_model", "editor", "habit",
              "hypothesis", "split", "main", "cand", "runs", "wins", "losses", "p", "harm",
              "decision", "requests", "usd", "note")
SECTION_RE = re.compile(r"<!-- section: (\w+) -->\n(.*?)\n<!-- end: \1 -->", re.S)
MIN_MAIN_RUNS = 2       # cached main smoke runs a screen compares against
MAX_REPLICATES = 3      # paired confirm replicates before giving up
KEEP_P = 0.1            # one-sided p-value to keep an edit (McNemar) or adopt an editor (permutation)
META_N = 4              # screens each editor needs in a trial before the trial is judged
REPIN_DAYS = 7          # how long one base is held before the loop moves to current main
STATE = common.RESULTS_DIR / "outer-state.json"
EDITORS = common.RESULTS_DIR / "editors"
EDITOR_SEED = common.BENCH / "editor.md"
# Requests a step needs to finish (observed ~7 per task; confirm and heldout
# run main and candidate). A step that can't is not started: a run cut short
# is thrown away, so starting it would waste what it spent.
NEED = {"smoke": 100, "confirm": 280, "heldout": 210}
# The nightly job. The port is fixed because run.py hashes the base URL into
# model_cfg: on a random port no run would ever match an earlier one.
PAID_MODEL = os.environ.get("BENCH_PAID_MODEL") or "z-ai/glm-5.3-flash"
PAID_EDITOR_MODEL = os.environ.get("BENCH_PAID_EDITOR_MODEL") or PAID_MODEL
PAID_PORT = int(os.environ.get("BENCH_PAID_PORT") or 8377)
EDITOR_TOKENS = 16_000
# Tokens per request in the two complete dev runs of December, for the estimate
# a step needs before it may start. MARGIN covers a bad night.
TOKENS_PER_REQUEST = (6_800, 1_500)
MARGIN = 1.5


class BudgetExhausted(RuntimeError):
    pass


# --------------------------------------------------------------------------- bookkeeping

def tsv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    head = lines[0].split("\t")
    return [dict(zip(head, line.split("\t"))) for line in lines[1:] if line.strip()]


def append_experiment(row: dict) -> None:
    if EXPERIMENTS.exists():
        head = EXPERIMENTS.read_text().splitlines()[0].split("\t")
        if tuple(head) != EXP_FIELDS:  # a column was added: rewrite under the new header
            old = tsv_rows(EXPERIMENTS)
            EXPERIMENTS.write_text("\t".join(EXP_FIELDS) + "\n" + "".join(
                "\t".join(r.get(k, "") for k in EXP_FIELDS) + "\n" for r in old))
    new = not EXPERIMENTS.exists()
    with open(EXPERIMENTS, "a") as f:
        if new:
            f.write("\t".join(EXP_FIELDS) + "\n")
        f.write("\t".join(str(row.get(k, "")).replace("\t", " ").replace("\n", " ")
                          for k in EXP_FIELDS) + "\n")


def history(exp_id: str) -> list[dict]:
    return [e for e in tsv_rows(EXPERIMENTS) if e["exp_id"] == exp_id]


def git(*args: str, cwd: Path = common.REPO) -> str:
    return common.git(cwd, *args)


def agent_tree(rev: str) -> str | None:
    """The agent's code at rev. Runs are matched on this, not the commit, so a
    commit that touches only bench/ or docs doesn't throw away main's runs."""
    proc = subprocess.run(["git", "-C", str(common.REPO), "rev-parse", f"{rev}:src/ouroboros"],
                          capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def run_ref(split: str) -> dict:
    """What a results.tsv row must match to be comparable: tasks and models."""
    tasks = bench_run.load_tasks(split, [])
    with tempfile.TemporaryDirectory() as tmp:
        cfg = bench_run.bench_agent_json(Path(tmp))
    return {"task_set": bench_run.task_set_hash(tasks), "model_cfg": bench_run.model_cfg_hash(cfg),
            "split": split}


def with_outcomes(row: dict) -> dict:
    rows = json.loads((common.RESULTS_DIR / row["run_id"] / "rows.json").read_text())
    return {**row, "resolved_ids": {x["id"] for x in rows if x.get("resolved")}}


def complete(row: dict) -> bool:
    """Every task scored: a run cut short by budget or quota is not a sample."""
    return row["n"] == row["scored"] and int(row["n"]) > 0


def scored_runs(tree: str, ref: dict) -> list[dict]:
    """Complete cycle runs of the agent code `tree` on ref's tasks."""
    out = []
    for r in tsv_rows(common.BENCH / "results.tsv"):
        if (r["mode"], r["split"]) != ("cycle", ref["split"]) or not complete(r):
            continue
        if (r["task_set"], r["model_cfg"]) != (ref["task_set"], ref["model_cfg"]):
            continue
        if agent_tree(r["agent_sha"]) != tree:
            continue
        if (common.RESULTS_DIR / r["run_id"] / "rows.json").exists():
            out.append(with_outcomes(r))
    return out


# --------------------------------------------------------------------------- decisions

def screen(main_runs: list[dict], cand: dict) -> tuple[str, dict]:
    """A filter, not a verdict: beat main's mean by a task, with no new harm."""
    mean = statistics.mean(int(r["resolved"]) for r in main_runs)
    stats = {"main": round(mean, 2), "cand": cand["resolved"], "runs": len(main_runs)}
    if not complete(cand):
        return "incomplete", stats
    harm = (int(cand["false_merge"]) > max(int(r["false_merge"]) for r in main_runs)
            or int(cand["broke_other"]) > max(int(r["broke_other"]) for r in main_runs))
    stats["harm"] = "yes" if harm else ""
    if harm or int(cand["resolved"]) < mean + 1:
        return "discard", stats
    return "screen_pass", stats


def mcnemar_p(wins: int, losses: int) -> float:
    """One-sided exact McNemar: P(>= wins of wins+losses discordant pairs | no effect)."""
    n = wins + losses
    if n == 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / 2 ** n


def paired_verdict(pairs: list[tuple[dict, dict]]) -> tuple[str, dict]:
    """Decide on (main, cand) replicate pairs of the same tasks.

    A win is a (task, replicate) the candidate resolved and main didn't; a loss
    the reverse. Keep needs p <= KEEP_P over all MAX_REPLICATES replicates and
    no more false merges or broken tests than main. The test runs once, at the
    end: testing after every replicate and stopping at the first p <= KEEP_P
    lets more than KEEP_P of no-effect edits through. Stopping early to discard
    is fine, since it can only lose keeps, never add false ones.
    """
    wins = sum(len(c["resolved_ids"] - m["resolved_ids"]) for m, c in pairs)
    losses = sum(len(m["resolved_ids"] - c["resolved_ids"]) for m, c in pairs)
    harm = any(sum(int(c[k]) for _, c in pairs) > sum(int(m[k]) for m, _ in pairs)
               for k in ("false_merge", "broke_other"))
    p = mcnemar_p(wins, losses)
    stats = {"main": sum(int(m["resolved"]) for m, _ in pairs),
             "cand": sum(int(c["resolved"]) for _, c in pairs), "runs": len(pairs),
             "wins": wins, "losses": losses, "p": round(p, 3), "harm": "yes" if harm else ""}
    if harm:
        return "discard", stats
    if len(pairs) >= MAX_REPLICATES:
        return ("keep" if p <= KEEP_P else "discard"), stats
    best_case = wins + (MAX_REPLICATES - len(pairs)) * int(pairs[0][0]["n"])
    if mcnemar_p(best_case, losses) > KEEP_P:
        return "discard", stats
    return "confirming", stats


def heldout_ok(main: dict, cand: dict, stats: dict) -> bool:
    """A kept edit must also win on tasks the loop never saw: more wins than losses."""
    return complete(main) and complete(cand) and not stats["harm"] and stats["wins"] > stats["losses"]


def pending(rows: list[dict]) -> tuple[str, str] | None:
    """The step an undecided experiment needs next: ("heldout"|"confirm", exp_id), or None."""
    last: dict = {}
    for e in rows:
        if e["exp_id"] != "-" and e["decision"] != "out_of_budget" and e["step"] != "meta":
            last[e["exp_id"]] = e
    for want, step in (("keep", "heldout"), ("screen_pass", "confirm"), ("confirming", "confirm")):
        for exp_id, e in last.items():
            if e["decision"] == want:
                return step, exp_id
    return None


# --------------------------------------------------------------------------- state

def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def pinned_base(state: dict, head: str, now: float, busy: bool) -> str:
    """The commit main's side of every comparison runs at.

    The agent merges code most days, and every new agent tree needs
    MIN_MAIN_RUNS fresh smoke runs (~200 requests, most of a day's cap) before
    anything can be screened against it. Following HEAD, the loop would only
    ever calibrate. So one base is held while an experiment is in flight and
    for REPIN_DAYS, then the loop moves to current main.
    """
    pin = state.get("base")
    if pin and (busy or now - state.get("pinned_at", 0) < REPIN_DAYS * 86400):
        return pin
    state["base"], state["pinned_at"] = head, now
    return head


# --------------------------------------------------------------------------- editors (the recursion)

def store_editor(text: str) -> str:
    h = hashlib.sha256(text.encode()).hexdigest()[:10]
    EDITORS.mkdir(parents=True, exist_ok=True)
    path = EDITORS / f"{h}.md"
    if not path.exists():
        path.write_text(text)
    return h


def editor_text(h: str) -> str:
    return (EDITORS / f"{h}.md").read_text()


def editor_deltas(rows: list[dict], h: str, since: str = "") -> list[float]:
    """How much each screen editor h produced beat main's smoke mean, from `since` on.

    An invalid edit counts as 0: nothing was tried, so nothing was gained.
    """
    out = []
    for e in rows:
        if e["step"] != "screen" or e.get("editor") != h or e["exp_id"] < since:
            continue
        if e["decision"] == "invalid_edit":
            out.append(0.0)
        elif e["decision"] in ("screen_pass", "discard") and e.get("main") and e.get("cand"):
            out.append(float(e["cand"]) - float(e["main"]))
    return out


def permutation_p(cand: list[float], inc: list[float]) -> float:
    """One-sided exact permutation test: P(mean gap >= observed | editor makes no difference)."""
    pooled, k = cand + inc, len(cand)
    observed = statistics.mean(cand) - statistics.mean(inc)
    hits = total = 0
    for idx in itertools.combinations(range(len(pooled)), k):
        chosen = set(idx)
        a = [pooled[i] for i in idx]
        b = [pooled[i] for i in range(len(pooled)) if i not in chosen]
        total += 1
        hits += statistics.mean(a) - statistics.mean(b) >= observed - 1e-9
    return hits / total


def editor_verdict(cand: list[float], inc: list[float]) -> tuple[str | None, float]:
    """adopt / reject once each side has META_N screens in the trial; None until then."""
    if len(cand) < META_N or len(inc) < META_N:
        return None, 1.0
    p = permutation_p(cand[:META_N], inc[:META_N])
    better = statistics.mean(cand[:META_N]) > statistics.mean(inc[:META_N])
    return ("adopt" if better and p <= KEEP_P else "reject"), p


def editor_state(state: dict) -> dict:
    """{"incumbent", "since", "candidate", "trial_from", "trials"}; seeded from bench/editor.md."""
    ed = state.setdefault("editor", {})
    if not ed.get("incumbent"):
        ed.update(incumbent=store_editor(EDITOR_SEED.read_text()), since="", candidate=None,
                  trial_from="", trials=[])
    return ed


def choose_editor(ed: dict, rows: list[dict]) -> str:
    """During a trial, whichever side has fewer trial screens goes next (interleaved,
    so both meet the same base and the same days); otherwise the incumbent."""
    if not ed.get("candidate"):
        return ed["incumbent"]
    inc = editor_deltas(rows, ed["incumbent"], ed["trial_from"])
    cand = editor_deltas(rows, ed["candidate"], ed["trial_from"])
    return ed["candidate"] if len(cand) <= len(inc) else ed["incumbent"]


def settle_trial(ed: dict, rows: list[dict], now_id: str) -> dict | None:
    """Judge a running trial; returns its experiments row once decided."""
    if not ed.get("candidate"):
        return None
    inc = editor_deltas(rows, ed["incumbent"], ed["trial_from"])
    cand = editor_deltas(rows, ed["candidate"], ed["trial_from"])
    verdict, p = editor_verdict(cand, inc)
    if verdict is None:
        return None
    trial = {"candidate": ed["candidate"], "incumbent": ed["incumbent"], "verdict": verdict,
             "p": round(p, 3), "cand_mean": round(statistics.mean(cand[:META_N]), 2),
             "inc_mean": round(statistics.mean(inc[:META_N]), 2),
             "hypothesis": ed.get("hypothesis", "")}
    ed["trials"].append(trial)
    if verdict == "adopt":
        ed["incumbent"] = ed["candidate"]
    ed.update(candidate=None, since=now_id, trial_from="", hypothesis="")
    return {"exp_id": now_id, "step": "meta", "editor": trial["candidate"],
            "hypothesis": trial["hypothesis"], "main": trial["inc_mean"], "cand": trial["cand_mean"],
            "p": trial["p"], "decision": f"editor_{verdict}"}


META_SYSTEM = """You improve editor.md: the instructions given to a model whose job is to edit \
program.md, the system prompts of an autonomous code-fixing agent. Every program.md edit that \
editor.md leads to is benchmarked: delta = tasks the agent solves with the edit minus without it \
(mean of main's runs). Positive is good; most edits score 0 or below.

You get the current editor.md, the edits it led to with their deltas, and past editor trials. \
Write a better editor.md: instructions that lead to edits with higher deltas. Rules:
- Keep the reply contract editor.md gives the editor exactly: a line "HYPOTHESIS: ..." and then \
the complete new program.md between <<<PROGRAM and PROGRAM>>>.
- Keep its rules against task-specific content (files, functions, tests, bugs) and its rule about \
section markers.
- At most twice the current length. Change what the evidence says is not working.

Reply in exactly this format and nothing else:
HYPOTHESIS: <one line: what you change in editor.md and why edits should score higher>
<<<EDITOR
<the complete new editor.md>
EDITOR>>>"""


def meta_prompt(editor: str, rows: list[dict], ed: dict) -> str:
    lines = [f"## Current editor.md\n{editor}\n", "## Edits it led to (newest last)"]
    mine = [e for e in rows if e["step"] == "screen" and e.get("editor") == ed["incumbent"]]
    for e, d in zip(mine, editor_deltas(rows, ed["incumbent"])):
        lines.append(f"- delta {d:+.1f} [{e['decision']}] habit={e.get('habit')}: {e.get('hypothesis')}")
    lines.append("\n## Past editor trials")
    lines += [f"- [{t['verdict']}] {t['hypothesis']} (its edits {t['cand_mean']:+} vs {t['inc_mean']:+}, "
              f"p={t['p']})" for t in ed.get("trials", [])] or ["none yet"]
    return "\n".join(lines)


def parse_meta_reply(text: str) -> tuple[str, str]:
    m = re.search(r"HYPOTHESIS:\s*(.+)", text or "")
    p = re.search(r"<<<EDITOR\n(.*?)\n?EDITOR>>>", text or "", re.S)
    if not (m and p):
        raise ValueError("reply is not HYPOTHESIS + <<<EDITOR ... EDITOR>>>")
    return m.group(1).strip()[:300], p.group(1).replace("\r\n", "\n").rstrip("\n") + "\n"


def validate_editor(old: str, new: str, leaks: set[str]) -> list[str]:
    errors = []
    if new == old:
        errors.append("no change")
    for must in ("HYPOTHESIS:", "<<<PROGRAM", "PROGRAM>>>", "<!-- section:"):
        if must not in new:
            errors.append(f"drops the reply contract ({must})")
    if len(new) > 2 * max(len(old), 500):
        errors.append("grew more than 2x")
    named = sorted(t for t in leaks if t in new and t not in old)
    if named:
        errors.append(f"names benchmark tests: {named[:3]}")
    return errors


def propose_editor(ed: dict, rows: list[dict], editor: "Editor", leaks: set[str], now_id: str) -> dict:
    """Ask for a rewrite of the incumbent editor; start a trial if it is valid."""
    old = editor_text(ed["incumbent"])
    user = meta_prompt(old, rows, ed)
    errors, hyp, new = ["no reply"], "", ""
    for attempt in range(2):
        reply = editor.ask(META_SYSTEM, user if attempt == 0 else
                           f"{user}\n\n## Your previous reply was rejected\n- " + "\n- ".join(errors)
                           + "\nReply again in the exact format.")
        try:
            hyp, new = parse_meta_reply(reply)
            errors = validate_editor(old, new, leaks)
        except ValueError as exc:
            errors = [str(exc)]
        if not errors:
            break
    row = {"exp_id": now_id, "step": "meta", "hypothesis": hyp, "editor_model": editor.model}
    if errors:
        ed["since"] = now_id  # wait another META_N screens before asking again
        return {**row, "decision": "invalid_editor", "note": "; ".join(errors)[:300]}
    ed.update(candidate=store_editor(new), trial_from=now_id, hypothesis=hyp)
    return {**row, "editor": ed["candidate"], "decision": "editor_trial"}


# --------------------------------------------------------------------------- editor

def code_context(src: Path) -> str:
    """The cycle code each program.md section feeds, so the editor knows its effect."""
    llm_src = (src / "ouroboros" / "llm.py").read_text()
    parts = [ast.get_source_segment(llm_src, node) for node in ast.parse(llm_src).body
             if isinstance(node, ast.FunctionDef) and node.name in (
                 "identify_improvements", "plan_code_change", "generate_code",
                 "review_code_changes", "get_tools_definition")]
    imp = (src / "ouroboros" / "improvement.py").read_text()
    a, b = imp.find("# Handle Tool Calls"), imp.find("    # Step 3: Read target files")
    if 0 <= a < b:
        parts.append("# improvement._run_improvement_cycle, the ReAct loop after identify:\n"
                     + imp[a:b])
    return "\n\n".join(parts)


_SCRUB = (
    (re.compile(r"starts .*$"), "starts <reply>"),           # the model's own words
    (re.compile(r"(['\"]).*?\1"), "<quoted>"),
    (re.compile(r"[\w./-]+\.py\b(::[\w\[\]-]+)?"), "<file>"),
    (re.compile(r"\btest_\w+"), "<test>"),
    (re.compile(r"(Reviewer rejection|Out of scope):.*"), r"\1: <details>"),
)


def scrub(line: str) -> str:
    """An evidence line with nothing task-specific left: no files, tests or quotes."""
    for pattern, repl in _SCRUB:
        line = pattern.sub(repl, line)
    return line[:160]


# The incumbent editor prompt lives in bench/results/editors/ (outer-state.json
# names it); bench/editor.md is the seed it starts from.
EDITOR_SYSTEM = EDITOR_SEED.read_text()


def editor_prompt(program: str, table: dict, past: list[dict], context: str) -> str:
    lines = ["## Failure habits (most common first)"]
    for sig, v in table.items():
        if sig == "resolved":
            lines.append(f"- resolved: {v['count']} tasks fixed")
            continue
        lines.append(f"- {sig}: {v['count']} tasks -- {v['meaning']}")
        for ev in sorted({scrub(t["evidence"]) for t in v["tasks"] if t["evidence"]})[:3]:
            lines.append(f"    log: {ev}")
    lines.append("\n## Past experiments (newest last)")
    if not past:
        lines.append("none yet")
    for e in past:
        lines.append(f"- [{e.get('decision')}] habit={e.get('habit')}: {e.get('hypothesis')}")
    return (f"## Current program.md\n{program}\n\n" + "\n".join(lines)
            + f"\n\n## Cycle code that sends each section (read-only)\n```python\n{context}\n```")


def parse_reply(text: str) -> tuple[str, str]:
    m = re.search(r"HYPOTHESIS:\s*(.+)", text or "")
    p = re.search(r"<<<PROGRAM\n(.*?)\n?PROGRAM>>>", text or "", re.S)
    if not (m and p):
        raise ValueError("reply is not HYPOTHESIS + <<<PROGRAM ... PROGRAM>>>")
    return m.group(1).strip()[:300], p.group(1).replace("\r\n", "\n").rstrip("\n") + "\n"


def leak_terms() -> set[str]:
    """Names a task-specific edit would mention: the F2P test functions."""
    terms = set()
    for d in common.TASKS_DIR.iterdir():
        if (d / "task.json").exists():
            for node in json.loads((d / "task.json").read_text())["f2p"]:
                name = node.split("::")[-1].split("[")[0]
                if len(name) >= 8:
                    terms.add(name)
    return terms


def validate(old: str, new: str, leaks: set[str]) -> list[str]:
    errors = []
    before, after = dict(SECTION_RE.findall(old)), dict(SECTION_RE.findall(new))
    if set(before) != set(after):
        errors.append(f"sections changed: {sorted(before)} -> {sorted(after)}")
    if new == old:
        errors.append("no change")
    for name, text in after.items():
        if not text.strip():
            errors.append(f"section {name} is empty")
        if name in before and len(text) > 2 * max(len(before[name]), 200):
            errors.append(f"section {name} grew more than 2x")
    named = sorted(t for t in leaks if t in new and t not in old)
    if named:
        errors.append(f"names benchmark tests: {named[:3]}")
    return errors


class Budget:
    """This invocation's requests, inside what the daily cap has left."""

    def __init__(self, total: int):
        self.total, self.used = min(total, common.daily_left()), 0

    @property
    def left(self) -> int:
        return self.total - self.used

    def charge(self, source: str, n: int) -> None:
        self.used += n
        common.ledger_add(source, n)

    def check(self, split: str) -> None:
        """Raise unless a run on this split can finish."""
        if self.left < NEED[split]:
            raise BudgetExhausted(f"{split} needs ~{NEED[split]} requests, {self.left} left "
                                  f"(daily cap {common.DAILY_CAP}, {common.ledger_used()} spent today)")


class PaidBudget(Budget):
    """The paid allowance. Requests are free to grow; dollars are not: a step starts
    only if what it should cost is left, and the gateway stops any request past the cap."""

    def __init__(self, price: paid_gateway.Price):
        self.total, self.used, self.price = 10 ** 6, 0, price

    def cost(self, split: str) -> float:
        tin, tout = TOKENS_PER_REQUEST
        return MARGIN * NEED[split] * (tin * self.price.prompt + tout * self.price.completion)

    def check(self, split: str) -> None:
        left = allowance.left()
        if left < self.cost(split):
            raise BudgetExhausted(f"{split} needs about ${self.cost(split):.2f}, ${left:.2f} of the paid "
                                  "allowance is left (bench/allowance.py)")


class Editor:
    def __init__(self, model: str, budget: Budget):
        from openai import OpenAI
        base_url = os.environ.get("BENCH_EDITOR_BASE_URL") or os.environ.get("BENCH_LLM_BASE_URL") or EDITOR_BASE_URL
        api_key = os.environ.get("BENCH_EDITOR_API_KEY") or os.environ["BENCH_LLM_API_KEY"]
        self.client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0)
        self.model, self.budget = model, budget

    def ask(self, system: str, user: str) -> str:
        from ouroboros.retry import is_daily_quota_exhausted
        if self.budget.left < 1:
            raise BudgetExhausted("no requests left for the editor")
        self.budget.charge("outer-editor", 1)
        try:
            resp = self.client.chat.completions.create(
                model=self.model, max_tokens=16000,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        except Exception as exc:
            if is_daily_quota_exhausted(exc):
                raise BudgetExhausted("daily quota 429 (editor)") from exc
            raise
        return resp.choices[0].message.content or ""


# --------------------------------------------------------------------------- runs

def bench(agent_src: Path, split: str, budget: Budget, note: str) -> dict:
    """One run.py cycle run (it charges the ledger itself); its results.tsv row."""
    cmd = [sys.executable, str(common.BENCH / "run.py"), "--mode", "cycle", "--split", split,
           "--agent-src", str(agent_src), "--max-requests", str(budget.left), "--note", note]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    m = re.search(r"^(\S+-cycle-\w+):", proc.stdout, re.M)
    if proc.returncode != 0 or not m:
        raise RuntimeError(f"run.py failed ({proc.returncode}): {proc.stderr[-500:]}")
    row = next(r for r in tsv_rows(common.BENCH / "results.tsv") if r["run_id"] == m.group(1))
    budget.used += int(row["llm_requests"])
    print(f"  {split} {note}: resolved {row['resolved']}/{row['scored']} (n={row['n']}), "
          f"{row['llm_requests']} requests", flush=True)
    return with_outcomes(row)


class Worktree:
    def __init__(self, ref: str):
        self.path = Path(tempfile.mkdtemp(prefix="bench-outer-")) / "wt"
        git("worktree", "add", "-q", "--detach", str(self.path), ref)

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *exc) -> None:
        subprocess.run(["git", "-C", str(common.REPO), "worktree", "remove", "--force",
                        str(self.path)], capture_output=True)
        shutil.rmtree(self.path.parent, ignore_errors=True)


# --------------------------------------------------------------------------- steps

def new_experiment(args, budget: Budget, base: str, state: dict) -> dict:
    exp = {"exp_id": f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}", "step": "screen",
           "base_sha": base, "split": "smoke", "editor_model": args.editor_model}
    ref, tree = run_ref("smoke"), agent_tree(base)
    main_runs = scored_runs(tree, ref)
    if len(main_runs) < MIN_MAIN_RUNS:
        budget.check("smoke")
        with Worktree(base) as bwt:
            bench(bwt / "src", "smoke", budget, "outer: main reference")
        return {**exp, "step": "calibrate", "decision": "calibrating",
                "note": f"main smoke runs: {len(scored_runs(tree, ref))}/{MIN_MAIN_RUNS}"}
    table = habits.habits(common.RESULTS_DIR / max(r["run_id"] for r in main_runs))
    exp["habit"] = habits.top_habit(table)
    if exp["habit"] is None:
        return {**exp, "decision": "nothing_to_fix"}
    budget.check("smoke")

    rows = tsv_rows(EXPERIMENTS)
    editor, leaks = Editor(args.editor_model, budget), leak_terms()
    # The recursion: judge a running editor trial, or start one once the
    # incumbent has META_N screens of evidence. Costs one or two requests.
    ed = editor_state(state)
    meta = settle_trial(ed, rows, exp["exp_id"])
    if not meta and not ed.get("candidate") and len(
            editor_deltas(rows, ed["incumbent"], ed["since"])) >= META_N:
        meta = propose_editor(ed, rows, editor, leaks, exp["exp_id"])
    if meta:  # exp_id marks where the new period starts; this screen is its first
        append_experiment({**meta, "exp_id": exp["exp_id"] + "-meta", "base_sha": base,
                           "date": time.strftime("%Y-%m-%d")})
    save_state(state)
    exp["editor"] = choose_editor(ed, rows)
    system = editor_text(exp["editor"])

    program = git("show", f"{base}:{PROGRAM_REL}")
    past = [e for e in rows if e["step"] == "screen"][-20:]
    with Worktree(base) as bwt:
        context = code_context(bwt / "src")
    user = editor_prompt(program, table, past, context)
    new, errors = "", ["no reply"]
    for attempt in range(2):
        reply = editor.ask(system, user if attempt == 0 else
                           f"{user}\n\n## Your previous reply was rejected\n- " + "\n- ".join(errors)
                           + "\nReply again in the exact format.")
        try:
            exp["hypothesis"], new = parse_reply(reply)
            errors = validate(program, new, leaks)
        except ValueError as exc:
            errors = [str(exc)]
        if not errors:
            break
    if errors:
        return {**exp, "decision": "invalid_edit", "note": "; ".join(errors)[:300]}

    out = common.RESULTS_DIR / f"outer-{exp['exp_id']}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "editor_prompt.md").write_text(user)
    branch = f"bench/program-{exp['exp_id']}"
    with Worktree(base) as wt:
        (wt / PROGRAM_REL).write_text(new)
        git("switch", "-q", "-c", branch, cwd=wt)
        git("-c", "user.name=bench-outer", "-c", "user.email=bench@localhost", "commit", "-q",
            "--no-verify", "-am", f"program.md: {exp['hypothesis'][:60]}\n\nhabit: {exp['habit']}\n"
            f"outer-loop experiment {exp['exp_id']}", cwd=wt)
        exp["cand_sha"], exp["branch"] = git("rev-parse", "--short", "HEAD", cwd=wt).strip(), branch
        (out / "program.diff").write_text(git("diff", base, "HEAD", "--", PROGRAM_REL, cwd=wt))
        cand = bench(wt / "src", "smoke", budget, f"outer {exp['exp_id']}")
    exp["decision"], stats = screen(main_runs, cand)
    exp.update(stats)
    if exp["decision"] != "screen_pass":
        subprocess.run(["git", "-C", str(common.REPO), "branch", "-D", branch], capture_output=True)
        exp["note"] = f"branch deleted; diff in bench/results/{out.name}/"
    return exp


def confirm(args, budget: Budget, base: str, state: dict) -> dict:
    """One paired replicate on confirm: fresh main and candidate runs, same tasks."""
    rows = history(args.confirm)
    screened = next((e for e in rows if e["decision"] == "screen_pass"), None)
    if screened is None:
        raise SystemExit(f"{args.confirm}: no screen_pass in {EXPERIMENTS.name}")
    if rows[-1]["decision"] not in ("screen_pass", "confirming", "out_of_budget"):
        raise SystemExit(f"{args.confirm} is already decided: {rows[-1]['decision']}")
    if agent_tree(screened["base_sha"]) != agent_tree(base):
        raise SystemExit(f"{args.confirm} was screened against {screened['base_sha']}; "
                         f"the agent code at HEAD ({base}) differs")
    state = common.RESULTS_DIR / f"outer-{args.confirm}" / "confirm.json"
    done = json.loads(state.read_text()) if state.exists() else []
    budget.check("confirm")
    with Worktree(screened["branch"]) as wt, Worktree(base) as bwt:
        order = [("main", bwt / "src"), ("cand", wt / "src")]
        if len(done) % 2:
            order.reverse()  # alternate, so drift during a day hits both sides
        pair = {who: bench(src, "confirm", budget, f"outer confirm {args.confirm} {who}")
                for who, src in order}
    if not (complete(pair["main"]) and complete(pair["cand"])):
        decision, stats = "confirming", {"note": "replicate incomplete (budget/quota), not counted"}
    else:
        done.append({"main": pair["main"]["run_id"], "cand": pair["cand"]["run_id"]})
        state.write_text(json.dumps(done, indent=2))
        pairs = [(with_outcomes(next(r for r in tsv_rows(common.BENCH / "results.tsv")
                                     if r["run_id"] == d["main"])),
                  with_outcomes(next(r for r in tsv_rows(common.BENCH / "results.tsv")
                                     if r["run_id"] == d["cand"]))) for d in done]
        decision, stats = paired_verdict(pairs)
    return {**{k: screened.get(k, "") for k in ("exp_id", "base_sha", "cand_sha", "branch",
                                                 "editor_model", "editor", "habit", "hypothesis")},
            **stats, "step": "confirm", "split": "confirm", "decision": decision}


def heldout(args, budget: Budget, base: str, state: dict) -> dict:
    """Does a kept edit's gain carry over to tasks the loop never saw?"""
    rows = history(args.heldout)
    kept = next((e for e in rows if e["decision"] == "keep"), None)
    if kept is None:
        raise SystemExit(f"{args.heldout}: not kept")
    budget.check("heldout")
    with Worktree(kept["branch"]) as wt, Worktree(base) as bwt:
        m = bench(bwt / "src", "heldout", budget, f"outer heldout {args.heldout} main")
        c = bench(wt / "src", "heldout", budget, f"outer heldout {args.heldout} cand")
    decision, stats = paired_verdict([(m, c)])
    ok = heldout_ok(m, c, stats)
    exp = {**{k: kept.get(k, "") for k in ("exp_id", "base_sha", "cand_sha", "branch",
                                           "editor_model", "editor", "habit", "hypothesis")},
           **stats, "step": "heldout", "split": "heldout",
           "decision": "heldout_pass" if ok else "heldout_fail"}
    if ok and args.open_pr:
        exp["note"] = open_pr(exp, kept)
    elif not ok:
        exp["note"] = "dev gain did not carry over to heldout: overfit, don't merge"
    return exp


def open_pr(exp: dict, kept: dict) -> str:
    git("push", "-q", "-u", "origin", exp["branch"])
    body = (f"Outer-loop experiment `{exp['exp_id']}` (bench/outer.py).\n\n"
            f"- habit targeted: `{exp['habit']}`\n- hypothesis: {exp['hypothesis']}\n"
            f"- confirm (paired, {kept['runs']} replicates): {kept['wins']} wins / "
            f"{kept['losses']} losses, McNemar p={kept['p']}\n"
            f"- heldout: {exp['wins']} wins / {exp['losses']} losses\n"
            f"- editor: `{exp['editor_model']}` via OpenRouter\n\n"
            "Kept by the bench; merged by a human.\n\n"
            "🤖 Generated with [Claude Code](https://claude.com/claude-code)")
    proc = subprocess.run(["gh", "pr", "create", "--base", "main", "--head", exp["branch"],
                           "--title", f"program.md: {exp['hypothesis'][:60]}", "--body", body],
                          cwd=common.REPO, capture_output=True, text=True)
    return proc.stdout.strip() or proc.stderr.strip()[:200]


def report(exps: list[dict], results: list[dict], state: dict) -> str:
    """Is it improving? main's score over time, what each editor's edits did, and what was kept."""
    out = [f"base pinned: {state.get('base', '-')}"
           + (f" since {time.strftime('%Y-%m-%d', time.localtime(state['pinned_at']))}"
              if state.get("pinned_at") else ""),
           "", "## main's score (complete cycle runs of the agent as merged)"]
    for r in results:
        note = r.get("note", "")
        if r.get("mode") != "cycle" or not complete(r):
            continue
        if note.startswith("outer") and not note.endswith(" main") and "main reference" not in note:
            continue  # a candidate's run, not main's
        out.append(f"{r['date']}  {r['split']:<8} agent {r['agent_sha']}  "
                   f"{r['resolved']}/{r['n']} resolved  {note[:50]}")
    ed = state.get("editor", {})
    out += ["", "## editors (the recursion): mean smoke delta of the edits each one produced"]
    for h in dict.fromkeys(e.get("editor") for e in exps if e.get("editor") and e["step"] == "screen"):
        d = editor_deltas(exps, h)
        role = ("incumbent" if h == ed.get("incumbent") else "candidate" if h == ed.get("candidate")
                else "retired")
        out.append(f"{h} {role:<9} screens {len(d)}  mean delta "
                   f"{statistics.mean(d):+.2f}" if d else f"{h} {role:<9} screens 0")
    for t in ed.get("trials", []):
        out.append(f"  trial {t['candidate']}: {t['verdict']} ({t['cand_mean']:+} vs "
                   f"{t['inc_mean']:+}, p={t['p']}) {t['hypothesis'][:70]}")
    decided = {}
    for e in exps:
        if e["exp_id"] != "-" and e["step"] != "meta" and e["decision"] != "out_of_budget":
            decided[e["exp_id"]] = e["decision"]
    counts: dict = {}
    for d in decided.values():
        counts[d] = counts.get(d, 0) + 1
    out += ["", "## program.md experiments (latest decision each)",
            "  ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none yet"]
    return "\n".join(out)


def run_step(args, budget: Budget) -> dict:
    """The step args ask for, or with --auto the one that is due; its experiments row."""
    rows = tsv_rows(EXPERIMENTS)
    if args.auto and not (args.confirm or args.heldout):
        due = pending(rows)
        if due:
            setattr(args, due[0], due[1])
    state = load_state()
    head = git("rev-parse", "--short", "HEAD").strip()
    base = pinned_base(state, head, time.time(), busy=pending(rows) is not None)
    save_state(state)
    step = confirm if args.confirm else heldout if args.heldout else new_experiment
    used, spent = budget.used, allowance.spent()[1]
    try:
        exp = step(args, budget, base, state)
    except BudgetExhausted as exc:
        exp = {"exp_id": args.confirm or args.heldout or "-", "step": step.__name__,
               "base_sha": base, "decision": "out_of_budget", "note": str(exc)}
    except SystemExit as exc:
        if not args.auto:
            raise
        # An experiment that can no longer be decided (its base or branch is gone)
        # would be due again every night and block all later ones.
        exp = {"exp_id": args.confirm or args.heldout or "-", "step": step.__name__,
               "base_sha": base, "decision": "abandoned", "note": str(exc)}
    save_state(state)
    exp.update(date=time.strftime("%Y-%m-%d"), requests=budget.used - used)
    if isinstance(budget, PaidBudget):
        exp["usd"] = round(max(0.0, allowance.spent()[1] - spent), 4)
    append_experiment(exp)
    print(json.dumps({k: exp.get(k, "") for k in EXP_FIELDS}, indent=2), flush=True)
    return exp


@contextlib.contextmanager
def paid_models(key: str, price_of=paid_gateway.fetch_price, **kw):
    """Point run.py and the editor at gateways that hold the paid key and the dollar cap."""
    price, editor_price = price_of(PAID_MODEL), price_of(PAID_EDITOR_MODEL)
    solver = paid_gateway.Meter("outer solver", 10 ** 9)
    editor = paid_gateway.Meter("outer editor", 10 ** 9)
    # A ledger of its own: these requests are not the live agent's.
    ledger, cap = common.LEDGER, common.DAILY_CAP
    env = {"BENCH_LLM_BASE_URL": f"http://127.0.0.1:{PAID_PORT}/v1", "BENCH_LLM_API_KEY": "held-by-the-gateway",
           "BENCH_EDITOR_BASE_URL": f"http://127.0.0.1:{PAID_PORT + 1}/v1", "BENCH_EDITOR_API_KEY": "held-by-the-gateway",
           "BENCH_IMPROVEMENT_MODEL": PAID_MODEL, "BENCH_REVIEWER_MODEL": PAID_MODEL,
           "BENCH_LEDGER": str(common.RESULTS_DIR / "paid-requests.tsv"), "BENCH_DAILY_CAP": str(10 ** 9)}
    old = {k: os.environ.get(k) for k in (*env, "BENCH_PAID_API_KEY")}
    with paid_gateway.Gateway(solver, PAID_MODEL, key, price, port=PAID_PORT, **kw), \
            paid_gateway.Gateway(editor, PAID_EDITOR_MODEL, key, editor_price, port=PAID_PORT + 1,
                                 max_tokens=EDITOR_TOKENS, **kw):
        os.environ.update(env)
        os.environ.pop("BENCH_PAID_API_KEY", None)  # nothing run.py starts may see it
        common.LEDGER, common.DAILY_CAP = Path(env["BENCH_LEDGER"]), 10 ** 9
        try:
            yield price
        finally:
            common.LEDGER, common.DAILY_CAP = ledger, cap
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def nightly(args) -> int:
    """Step after step until the allowance, the night or the ideas run out."""
    if allowance.left() <= 0:
        print("nothing to do: the paid allowance is $0 or used up (bench/allowance.py --set-daily X --set-monthly Y)")
        return 0
    key = os.environ.get("BENCH_PAID_API_KEY")
    if not key:
        print("BENCH_PAID_API_KEY is not set (a separate OpenRouter key, not the live agent's)", file=sys.stderr)
        return 2
    common.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(common.RESULTS_DIR / "nightly.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("last night's job is still running", file=sys.stderr)
            return 0
        deadline, wasted, last = time.time() + args.hours * 3600, 0, None
        with paid_models(key) as price:
            budget = PaidBudget(price)
            args.editor_model, args.auto = PAID_EDITOR_MODEL, True
            while time.time() < deadline:
                args.confirm = args.heldout = None
                exp = run_step(args, budget)
                if exp["decision"] in ("out_of_budget", "nothing_to_fix"):
                    break
                # A step that taught nothing: a reply that is not an edit, a run cut
                # short, or a reference run of main that did not count.
                note = str(exp.get("note", ""))
                nothing = (exp["decision"] in ("invalid_edit", "incomplete", "abandoned") or "incomplete" in note
                           or (exp["decision"], note) == ("calibrating", last))
                wasted, last = wasted + 1 if nothing else 0, note
                if wasted >= 3:
                    print("three steps in a row led nowhere; stopping for tonight", file=sys.stderr)
                    break
    day, month = allowance.spent()
    print(f"spent today ${day:.2f}, this month ${month:.2f}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-requests", type=int, default=common.DAILY_CAP,
                    help="for this invocation; the daily cap (BENCH_DAILY_CAP) applies on top")
    ap.add_argument("--editor-model", default=EDITOR_MODEL)
    ap.add_argument("--confirm", metavar="EXP_ID", help="one paired replicate for a screen pass")
    ap.add_argument("--heldout", metavar="EXP_ID", help="heldout check for a kept edit")
    ap.add_argument("--open-pr", action="store_true", help="with --heldout: open a PR if it passes")
    ap.add_argument("--auto", action="store_true",
                    help="run whichever step is due: heldout, then confirm, then a new screen")
    ap.add_argument("--nightly", action="store_true",
                    help="the scheduled job: every step that is due, on the paid allowance")
    ap.add_argument("--hours", type=float, default=8, help="with --nightly: start no step after this long")
    ap.add_argument("--report", action="store_true", help="print the trend and exit (no requests)")
    args = ap.parse_args()
    if args.report:
        print(report(tsv_rows(EXPERIMENTS), tsv_rows(common.BENCH / "results.tsv"), load_state()))
        return 0
    if git("status", "--porcelain", "--", "src/ouroboros").strip():
        print("src/ouroboros has uncommitted changes; main must be a commit", file=sys.stderr)
        return 2
    sys.path.insert(0, str(common.REPO / "src"))
    if args.nightly:
        return nightly(args)
    if not os.environ.get("BENCH_LLM_API_KEY"):
        print("BENCH_LLM_API_KEY is not set (the OpenRouter key production uses)", file=sys.stderr)
        return 2
    run_step(args, Budget(args.max_requests))
    return 0


if __name__ == "__main__":
    sys.exit(main())
