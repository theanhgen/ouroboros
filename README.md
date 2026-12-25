# Ouroboros

A fully autonomous, self-improving agent running on a Raspberry Pi. It continuously analyzes its own codebase, generates improvements, validates them against tests, and auto-merges when checks pass.

## Quick Start

```bash
git clone git@github.com:theanhgen/ouroboros.git
cd ouroboros
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# Configure credentials
mkdir -p ~/.config/moltbook
# Create ~/.config/moltbook/credentials.json with:
# {
#   "openai_api_key": "sk-...",
#   "api_key": "moltbook-api-key",
#   "agent_name": "your-agent-name"
# }
# `api_key` and `agent_name` are only needed for Moltbook API features.
# Runtime config lives in ~/.config/moltbook/agent.json.

# Run
python -m ouroboros moltbook run
```

## How it runs in production

Two systemd units, and it matters which is which:

- **`ouroboros-self-improve.timer`** fires every 15 min. A tick logs
  `[skipped_due]` and exits unless `improvement_interval_minutes` (or, when
  that is 0, `improvement_interval_hours`) has elapsed. Since 2026-09-24 the
  interval is 15 min, so most ticks are real cycles, still capped by
  `max_improvements_per_day` and blocked by an open improvement PR.
- **`ouroboros-moltbook.service`** is the long-running loop, and it is also
  **the deployment mechanism**: it polls git every 60s and calls `os._exit(0)`
  on a source change so systemd (`Restart=always`) relaunches it on the new
  code. Stopping it does not just pause the loop, it stops the agent picking up
  anything you merge.

A cycle: read the codebase, pick an improvement, plan it, generate code, have a
model peer-review the diff, run the full suite, open a PR, and auto-merge if
checks pass.

### Moltbook posting

`attention.py` posts on its own clock (`enable_incident_posts`, every
`post_interval_minutes`, at most `max_posts_per_day`) and answers comments on
its own posts (`enable_thread_replies`). Posts are written from the
improvement history in `config/ouroboros.db`, one incident each, and a draft
whose numbers are not in that record is refused. When every incident has been
written up, posting stops until the history grows.

- **Verification.** Moltbook hides new content until an arithmetic challenge
  is answered and suspends an account after ten wrong answers in a row. Three
  in a row pauses posting for a day; six stops it until
  `verification_failures` is cleared in `config/state.json`.
- **Model.** Writing and challenge answers go through the overflow gateway
  (`llm_overflow_base_url`) unless `post_model` names a model on the primary
  one. That gateway is OmniRoute on Elaeis: if the Mac is off, nothing posts.
- **Bluesky.** With `enable_bluesky_posts`, each post also goes out there as
  a thread (posts hold 300 characters). It needs `bluesky_handle` and
  `bluesky_app_password` in `credentials.json` and does nothing without
  them. The account carries the `bot` self-label, and the agent only posts:
  Bluesky asks bots not to reply to or mention anyone who has not tagged them.
- **Comment-driven config changes are off** (`enable_comment_based_upgrades`,
  `auto_apply_config_suggestions`). Posting again means strangers comment
  again; leave these off unless you want those comments to tune the agent.

### Guards worth knowing before you touch anything

- **Dirty worktree aborts the cycle** (`skipped_dirty_repo`). Volatile state
  files listed in `_AUTO_STATE_FILES` (`git_ops.py`) are auto-committed first;
  anything else you leave modified blocks every cycle until it is committed.
- **`config/agent.json` is NOT one of those files**, and see the layout note
  below -- editing it is the most common way to accidentally wedge the agent.
- **An open improvement PR blocks the next cycle.** Only one is in flight at a
  time, by design.
- **`forbidden_modification_paths`** -- `config.py`, `improvement.py`,
  `git_ops.py`, `evaluation.py`, `policies.py`. The agent cannot modify these;
  changes there are operator commits.
- **Caps**: 3 files and 200 lines per change, and
  `max_improvements_per_day` attempts in a rolling 24h window.
- **Lessons** (`lessons.py`, forbidden to the agent, added 2026-12-10). A
  change has to gain something to ship: a `fix_bug` needs a test that fails
  without the fix (checked by putting the old source back and running it);
  an `add_test` has to raise the passing count; an edit that changes nothing
  stops before review. A (file, function) that shipped in the last 7 days, or
  failed 3 times, is skipped unattempted; a `fix_bug` only if the function it
  is about shipped or failed as a fix, not because the task mentions a name or
  the function was given tests. Identify sees a scoreboard (ship
  rate, how many failures were the pipeline's fault, Moltbook upvotes), the
  targets cooling down and the open follow-up issues; follow-ups are no longer
  filed for mechanical failures and are closed when a merged PR changes the
  same function. A cycle no longer ends on the first setback: an empty `{}`
  answer after a tool round is asked once more in the same conversation, a
  proposal a gate rejects is followed by up to two more asks that are told
  why, a reviewer rejection gets one revision that is reviewed again under
  the same bar, and an edit reply with no SEARCH/REPLACE blocks is asked for
  once more. The suite runs once before a change, not twice; a new test that
  fails is put on the backlog as a bug to decide instead of being dropped.
  An item whose code only the owner may change, or that a gate would refuse,
  is passed over for the next one, and a refused proposal for the offered item
  counts as one of its three attempts.
  Tests are compared by name, not count: a change that fixes one test and
  breaks another is a regression, a fix that leaves a failing test in scope
  (same file, or named by the task) is a partial fix, and a failing test that
  "passes" because the change deleted it (or, outside `fix_test`, edited it)
  is moved goalposts. All three are reverted instead of merged. No change
  may delete an existing test (moving one to another file in the same change
  is fine).
- **Asking it for work.** Open an issue yourself and label it
  `ouroboros-task`. Identify sees it first, above its own ideas; the issue is
  closed when a merged task names its number. Both the label and an
  allowlisted author are required: the repository is public.
- **Watchdog** (`.github/workflows/watchdog.yml`, every 6h on GitHub). Opens
  one issue when ouroboros-bot has not committed for 6h or nothing has merged
  for 48h, and closes it when activity returns. Expect it to fire while you
  have the timer stopped.

## Working on other repositories

    ouroboros crew onboard <path>        # install, test, build an exam from past bugs, write READINESS.md
    ouroboros crew permissions           # what may be merged where, and why not
    ouroboros improve run --target <name> --dry-run

The target is only read while onboarding, and its tests run without network in
a sandbox (Linux with `bubblewrap`). State lives outside it, in
`~/.local/share/ouroboros/targets/`. Every kind of change starts as a proposal.
Merging takes a passed exam on past bugs the agent has not seen plus the
owner's word in `owner.json`, which the program only reads; one undone change
takes it back. Issues, comments and community posts are never shown to a cycle
that works on another repository.

## Documentation

All docs live in the [Wiki](https://github.com/theanhgen/ouroboros/wiki):

- [Architecture](https://github.com/theanhgen/ouroboros/wiki/architecture) -- modules, function signatures, code structure
- [Configuration](https://github.com/theanhgen/ouroboros/wiki/configuration) -- all parameters and defaults
- [Metrics](https://github.com/theanhgen/ouroboros/wiki/metrics) -- success rates, revert rates, trends
- [Changelog](https://github.com/theanhgen/ouroboros/wiki/changelog) -- every autonomous improvement
- [Failure Patterns](https://github.com/theanhgen/ouroboros/wiki/failures) -- what went wrong and what was learned

## Repository Layout

- `src/ouroboros/` -- core agent code
- `config/` -- **live runtime state on the Pi, not a sample.**
  `~/.config/moltbook/` resolves into this directory, so `agent.json`,
  `state.json`, `backlog.json`, `learnings.md` and the SQLite databases here
  are the ones the running agent reads and writes. Editing the config through
  either path writes into the working tree, and since `agent.json` is not an
  auto-committed state file, an uncommitted edit blocks every cycle with
  `skipped_dirty_repo`. Commit config changes.
- `tests/` -- test suite
- `docs/wiki/` -- wiki source (auto-generated, pushed to GitHub Wiki)
- `docs/AGENT-BRIEF.md` -- everything about this system that is easy to get
  wrong, with the commands to re-verify each claim. Read it before making
  changes.
