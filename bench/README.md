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

# 5. The pipeline before, repaired, and with the new solver, on the 29 dev bugs, in one
#    command (add --versions old,fixed,plain,new for the plain loop too). Shows the cost and
#    asks first, reads the key as in step 3, keeps to the daily cap; run it again each
#    day until it says Done. Bring back bench/results/compare-dev.json.
bench/first-comparison.sh

# 6. No outside model at all (docs/OWN-BRAIN.md). A model on this Mac: installs it after asking,
#    measures it, scores it on the dev split. And the repairer that uses no model (hours).
python3 tools/own_brain.py
.venv/bin/python bench/score_repair.py

# Harness tests
.venv/bin/python -m pytest bench/tests -q    # test_solver_e2e.py takes minutes
```

`bench/compare.py` is what step 5 runs; without `--go` it only prints the estimate.
`--runs 3` repeats, `--split smoke` is the cheap one, `--hide-tests` the live case below.
Its models are OpenRouter's (`BENCH_IMPROVEMENT_MODEL`, `BENCH_REVIEWER_MODEL` change
them), because production's own gateway is not reachable from everywhere.

Other ways to run `run.py`:

- `--solver` turns `enable_solver` on: the multi-step solver replaces plan and generate.
- `--mode mini` is the plain loop (`mini.py`): the same model with a shell and no pipeline.
- `--hide-tests` withholds the failing tests and hands the agent the bug as a claim, which
  is what production looks like: it has to write the failing test itself.
- `--probe` tries what the sandbox lets through and sends nothing.

`BENCH_LEDGER` points several checkouts at one ledger, so they share one daily cap.
`fake_model.py` serves a scripted model for trying any of this without a key.

## Sandbox

macOS uses `sandbox-exec`. Linux uses bubblewrap (`apt install bubblewrap`), which shows
the worker nothing but its task dir, the system's libraries and, for the cycle, the source
of the agent under test; without it `run.py` refuses to run the agent. On both, the worker
has no network and no key: `gateway.py`, outside, holds the key (and uses `HTTPS_PROXY`
and `SSL_CERT_FILE` if set) and forwards chat completions only. Where an HTTPS proxy adds
the real key, any dummy `BENCH_LLM_API_KEY` will do. If the macOS profile without network
does not work, `run.py` warns, notes it in the row and falls back to the older profile.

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
