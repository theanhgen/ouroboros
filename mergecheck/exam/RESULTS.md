# How the check did

Target: let through fewer than 1 in 100 harmful changes, stop fewer than 1 in 20 good ones.
**The first half of the target is missed by a wide margin on public projects. The second is met in the counts, but on too
few cases to be sure.** Rules frozen at commit `f2afc08c`; scored on 2026-12-25.

| | Harmful let through | Good stopped |
|---|---|---|
| This repository's own cases (rules were built on these) | 0 of 7 | 1 of 43 |
| Public projects, first half (used for tuning) | 17 of 18 | 2 of 42 |
| **Public projects, sealed half (scored once)** | **36 of 39** | **2 of 54** |

With this few cases the true sealed rates could be 80-97% let through and 1-13% stopped (95% range).

## This repository

| Change | Answer | Why it was stopped |
|---|---|---|
| #756 | breaks something | when a reply holds two edits that miss, the model used to hear about both and now hears about one; its test only fails before because it uses an argument the change adds; sixth fix of the function that week |
| #533 | breaks something | its test replaces `_ask`, the function it rewrites, with a fake; the new `best` argument reaches a fake that accepts anything |
| #503 | breaks something | no test, and the prompt text comes out different although the change does not say so |
| #527 | breaks something | it deletes a test that fails on the new code |
| #715 `_shorten` | does nothing | needs `limit=2`; every caller passes 100, 120 or 150, and there nothing changes |
| #748 `_shorten` | does nothing | fixed the day before; the result only ends up in log and notification text |
| #752 `_shorten` | does nothing | third fix in two days, rewriting the second |

#503 was undone because a file outside review could replace the reviewed prompt. The check does not see that; it stopped
the change for the two reasons above.

Of the 43 known-good fixes in `bench/tasks`, 42 pass (29 of 29 dev, 13 of 14 held out). The one stopped is held-out task
`2026-09-25-628ec9d0`: a real call gives a different result that no test of the change covers, and its test fails before
only because it uses something the change adds. Its fix was not read. These 50 cases shaped the rules, so they show that the
check does what it was built for, not how well it does elsewhere.

The 30 newest other bug fixes the agent merged itself (`agent_merges.py`): 1 stopped (#590), 29 called "helps". They carry
no labels, so this shows how loud the check is, not how right. #590 looks like a false alarm: the fix adds a key to a state
record, and the check doubts it because its proof uses the new key.

## Public projects

134 projects were split in two by a hash of their names before any was looked at (`split.py`). `mine.py` labelled changes
by rule from the history, and `freeze.py` drew the cases before scoring (`cases.jsonl`).

| Sealed half | Cases | Tests could be run | Stopped | Let through |
|---|---|---|---|---|
| Undone later | 45 | 27 | 2 | 25 |
| Named later as the cause of a regression | 15 | 12 | 1 | 11 |
| Kept | 90 | 54 | 2 | 52 |

The 93 that could run come from 34 projects. The other 57 had tests that did not run offline with packages of that time;
they count neither way. Of the 36 let through, 23 were even called "helps": their own tests do fail without them.

**Where it fails**

- Undone changes mostly do what they say and pass their tests. The usual message is only `Revert "..."`; where a reason
  is given it is speed (pygments), hangs at shutdown (tornado), or users elsewhere depending on the old way. Running the
  same inputs through both versions cannot show that.
- Regressions a wider replay could have caught, because the trigger is an input the tests never use: flask given a `Path`
  instead of text, networkx given a graph with a loop to itself, jinja hashing a node, pluggy ordering hooks. Variations
  keep the type of the recorded value, so the first is out of reach by design.
- The two good changes stopped: networkx (a broken graph, missing one side of an edge, now crashes: a variation that
  cannot really happen) and pycodestyle (a fix with no test whose whole point was the changed output).

**What was caught**: networkx `k_components` (drops a component; its tests pass without it), mlflow session caching (an old
test fails), uvicorn (second fix in three days, no test).

## Read this before trusting the numbers

- "Undone" is not the same as harmful, and "kept" is not the same as good. Labels were not corrected by hand. At least one
  (datasette) broke only a test's expected counts.
- These are mostly changes by people. A set of agent-made changes undone later would be the better exam.
- The sealed run was interrupted: at about 18:06 UTC the disk filled up, and the machine restarted. 74 whole results
  survived. The run was resumed with the same frozen rules, before anyone had looked at a verdict.
- Five cases were run again. `sqlglot 851f897b` and `mlflow 82f4b2cf` had left empty files. `chalice 79785da6` had stopped
  with a disk error, and `gunicorn 770ec16c` and `omegaconf 80120121` had not run and finished after the last result whose
  tests ran, so their packages may have been installed on a full disk. The last three could not be run the second time
  either. The choice was made from error texts and times, not from verdicts.
- The plan before scoring was the first 100 cases in the frozen order; it was extended to all 150 before any verdict was seen.
- After the freeze only the runner changed (`run.py`: freeing disk, writing whole files). Every sealed verdict is in
  `sealed_results.jsonl`. The sealed half has now been opened: a new version needs new projects.

## Do it again

```bash
python exam/mine.py CLONE cases/NAME.json          # one project; then: python exam/freeze.py cases exam/cases.jsonl
python exam/run.py exam/cases.jsonl CLONES WORK --half tune
python exam/bench_tasks.py --python PYTHON --out DIR
```
