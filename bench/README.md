# bench

A fixed scoreboard for the improvement pipeline: seeded bugs mined from this repo's own
fix commits, solved by the real cycle in a sandbox, and scored by tests the agent cannot
touch. Why and how: [PLAN.md](PLAN.md).

`bench/` is outside `allowed_modification_paths`, so the agent cannot edit the tasks, the
harness or the results. CI does not run it (CI runs `pytest tests/` only). It runs on
Elaeis, never on rubrum, from a checkout **outside `$HOME`**: the sandbox denies reads
under `$HOME`, so `run.py` refuses a checkout there.

## Run

```bash
python -m venv .venv && .venv/bin/pip install -e '.[test]'

# 1. Build the task set (no LLM, ~2 min). Rewrites bench/tasks/.
.venv/bin/python bench/build_tasks.py

# 2. Controls (no LLM). Gold must be 100%, null 0%; otherwise the harness is broken.
.venv/bin/python bench/run.py --mode gold --split all
.venv/bin/python bench/run.py --mode null --split all

# 3. Score the pipeline at this checkout's HEAD. Uses production's OpenRouter key, which
#    the live agent shares. All bench use together stops at BENCH_DAILY_CAP requests/day
#    (default 300, ledger in bench/results/ledger.tsv).
export BW_SESSION="$(~/.agents/skills/custom/bitwarden-cli/scripts/bw-session.sh)"
export BENCH_LLM_API_KEY="$(bw get item 'OmniRoute / openrouter' | jq -r .notes | sed -n 's/^API_KEY=//p')"
.venv/bin/python bench/run.py --mode cycle --split dev --note "what changed"

# 4. The outer loop (PLAN.md, Phase 2): one step per invocation, same key and cap.
.venv/bin/python bench/outer.py --auto               # whatever is due: heldout, confirm, or a new screen
.venv/bin/python bench/outer.py --report             # is it improving? (no requests)
.venv/bin/python bench/outer.py                      # calibrate main, or screen one program.md edit
.venv/bin/python bench/outer.py --confirm <exp-id>   # one paired replicate, ~270 requests
.venv/bin/python bench/outer.py --heldout <exp-id> --open-pr
.venv/bin/python bench/habits.py                     # why the newest run missed what it missed

# Harness tests
.venv/bin/python -m pytest bench/tests -q
```

`--agent-src path/to/other/checkout/src` scores a different version of the pipeline
against the same tasks. That's how a candidate change gets compared with `main`.

## Read

`results.tsv` gets one row per run:

| column | meaning |
|---|---|
| `resolved_rate` | **the number**: tasks whose F2P and P2P tests all pass, divided by tasks scored |
| `false_merge` | the cycle ended `success` (production would open and auto-merge a PR) but the bug is not fixed |
| `broke_other` | tasks where tests outside the task's own files stopped passing |
| `scored` vs `n` | tasks cut short by the request budget, the daily quota or an auth error are `invalid` and excluded |
| `agent_sha`, `model_cfg`, `task_set` | what was measured; only compare rows where `task_set` matches |

Per-task details (cycle status, the agent's identified task, its diff, the worker log) go
in `bench/results/<run-id>/`, which is not tracked.

With ~29 dev tasks one task is ~3.5 points, and free models are noisy. Compare
versions on the same tasks over several runs. A single-run difference of one or two
tasks means nothing.

## Splits

Tasks are sorted by date and every third one is `heldout`. Decide on `dev`; check
`heldout` occasionally, to catch the dev set being overfit.

`dev` is further split for the outer loop. `smoke` is 10 fixed tasks
(`tasks/SMOKE.json`) used for screening. `confirm` is the other 19, where keep/discard is
decided, so the tasks that picked an edit never also judge it.

`experiments.tsv` gets one row per outer-loop step: the habit targeted, the hypothesis,
screen or paired-confirm numbers (wins, losses, McNemar p), and the decision.

### The nightly job and the paid allowance

No experiment ran before 2026-12-24: an idea needs about 1,300 requests, one invocation did
one step, and all bench use shares 300 requests a day on the live agent's key. `--nightly`
does step after step until the night (`--hours`, default 8) or the money ends. It uses
`BENCH_PAID_API_KEY`, never the live agent's key, and `bench/allowance.json` caps what that
key may spend per UTC day and month. Both limits are 0 until the owner sets them. Before each
request `paid_gateway.py` reserves the most it could cost and refuses it if that would pass a
limit, so the cap holds even with runs side by side. Spending is in `bench/results/spend.tsv`,
which is not tracked: run everything that uses the key from one checkout, and set the same
limit on the key itself at OpenRouter as a second lock.

```bash
python bench/allowance.py --set-daily 5 --set-monthly 50      # dollars; 0 stops it again
BENCH_PAID_API_KEY=... python bench/outer.py --nightly --open-pr
```

A crontab line for 01:00: `0 1 * * * cd /path/to/checkout && BENCH_PAID_API_KEY=... .venv/bin/python bench/outer.py --nightly --open-pr`

### The recursion: the editor's instructions are scored too

The editor that writes program.md edits follows instructions of its own, seeded from
`bench/editor.md`. Once an editor has produced 4 screens, the same model rewrites those
instructions from the edits they led to and how each scored. The rewrite is tried on
alternate screens against the incumbent and adopted only if its edits beat main's smoke
mean by more (exact permutation test over 4 screens each, p <= 0.1). Editor versions live
in `bench/results/editors/`, and `bench/results/outer-state.json` names the incumbent. The
prompt that rewrites editors is fixed: the recursion stops there, by design.

Other rules:
- **One keep test, at the end.** A keep is decided only after all 3 confirm replicates,
  because testing after each one inflates false keeps. A hopeless edit is still discarded
  early.
- **Heldout needs more wins than losses.** A tie doesn't count as carrying over.
- **A pinned base.** main's side of every comparison runs at one pinned commit. The pin is
  held while an experiment is in flight and for 7 days, because the agent merges most days
  and each new agent tree costs about 200 requests of fresh main runs.

`outer.py --report` answers "is it improving?":
- main's score per run over time;
- each editor's mean smoke delta, plus its trials;
- how the program.md experiments ended.

A flat line there means the loop is not improving anything.

## The public exam: does self-improvement compound?

`bench/exam/` asks the same question of other people's code: real bugs that public Python
projects fixed recently, and a race between the agent, a frozen twin of it, and everything
merged on main. The rules, the sample size and what counts as yes, no and can't tell were
fixed before any exam: [exam/PREREGISTRATION.md](exam/PREREGISTRATION.md).

It needs `uv`, git and, on Linux, bubblewrap. The projects are cloned and their environments
built from the pinned `exam/locks/` into `bench/results/exam-cache` (about 10 GB; `EXAM_CACHE` moves it).
Their code only ever runs in a sandbox without network, keys or home directory.

```bash
python bench/exam/race.py --estimate --price 0.09 0.50   # what it will cost, at $ per million tokens
python bench/allowance.py --set-daily 15 --set-monthly 40

# The first exam: one version per month since February 2026 on the same 75 bugs. When it
# stops (money or time), the same command goes on where it was.
BENCH_PAID_API_KEY=... python bench/exam/race.py --history

# The race. --start freezes the twin and sets the sample size; --week does whatever is due:
# finish an exam, or draw the next from bugs fixed since the last freeze. Run it daily.
python bench/exam/race.py --start
BENCH_PAID_API_KEY=... python bench/exam/race.py --week

python bench/exam/race.py --report
python bench/exam/page.py --out exam.html                # the results page, one file

# No model: gold must solve every bug, null none, and no fix may be readable in the sandbox
python bench/exam/race.py --control gold
python bench/exam/race.py --control null                 # --drop takes wrong ones off the list
python bench/exam/race.py --control leak
python bench/exam/mine.py                                # look for bugs again
```

`exam/tasks/` holds commits and test ids, not the projects' code. `exam/exams/<name>/` holds
each exam's bugs and every run, and is tracked: commit it after each week.
