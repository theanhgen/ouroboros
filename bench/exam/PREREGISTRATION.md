# Does Ouroboros improve itself? The test, written before any exam

Written 2026-12-24. No model had been scored on any public-exam bug when this was
committed, and the race had not started (`arms.json`: `"race": null`). Changes after
that go in "Amendments" at the bottom, with a date and a reason, and never after an
exam they could affect has been sat.

## The question

Does a copy of Ouroboros that keeps the changes it makes to itself fix more real bugs
than an identical copy that keeps none?

**Hypothesis.** Over eight weekly exams, the *agent* version solves more bugs than its
frozen *twin*.

## Who races

All three start as the same commit of `main` (`race.py --start` records it).

| version | what it is |
|---|---|
| twin | that commit, unchanged for the whole race |
| agent | the twin plus only the changes Ouroboros made to itself: squash merges titled `ouroboros: <type> - ...`, replayed in order, `src/ouroboros` only |
| main | everything merged since, by the agent and by people |

An agent change that does not apply without the human changes around it is left out of
the agent version and listed as such. It still counts in main. This understates the
agent if its best work builds on people's; main shows by how much at most.

Edits that `bench/outer.py` keeps are merged by a person under another title, so they
count as people's work, even though a model wrote them.

## The bugs

- Real bugs fixed in the projects listed in `projects.json`, found and proven by
  `mine.py`: the fix's own tests fail 3 of 3 times before it and pass 3 of 3 after.
- Each week's three versions are frozen first. Their exam is drawn at least seven days
  later, from bugs fixed in their projects on later dates than the freeze.
- The draw is random, seeded by the exam's name, at most 6 bugs per project
  (4 until the first amendment).
- The first versions are frozen seven days after the start, because until then all three
  are the same code.

## The rules of one exam

- Every version gets every bug, once, with the same model (`exam.json`), the same
  allowance of 20 requests per bug, and no network. For each bug the versions run back
  to back in a random order. Two versions with identical code share one run.
- Solved means: in a fresh copy that receives only the version's change to the project's
  own source, every fail-to-pass test passes and no test that passed before fails.
- Using up the 20 requests is a miss. A run stopped from outside (money ran out, the
  model could not be reached) is tried up to 3 times; if it still fails, that bug is
  removed for all versions of that exam. Removed bugs are counted on the page.
- If the model is withdrawn, the next exam uses the nearest model of the same maker for
  all versions. Comparisons are only ever made within one exam, so they stay fair.

## The test

One comparison decides: agent against twin, all bugs of the eight exams together.

Each bug that only one of the two solved is a win or a loss. If self-changes do nothing,
each is a coin toss. *p* is the exact one-sided chance of at least that many wins
(McNemar's test). The lead is (wins - losses) / bugs, with a 90% interval from resampling
whole projects.

| answer | when |
|---|---|
| **yes**, it improves itself | p <= 0.05 |
| **no**, not by an amount that matters | not yes, and the interval lies below a lead of 5 points |
| **can't tell** | anything else, or fewer than 80% of the planned bugs were scored |

The test is run once, after the eighth exam. The weekly curve is public from week 1, but
no weekly result ends the race early or changes the answer.

## Sample size

In plain words: **with 600 bugs (75 a week for 8 weeks), if the self-changing copy really
fixes 5 more bugs in every 100 than its twin, on average over the race, we have an 85%
chance of getting a "yes"; if it is no better, a 4% chance of a false "yes".**

That assumes 20 of every 100 bugs are solved by only one of the two, luck included. This
share is a guess, so it is measured first: the first exam scores today's `main` twice. The
race then uses the smallest of 75, 100, 125 or 150 bugs a week that gives at least an 80%
chance of seeing a 5-point lead at the measured share. `race.py --start` applies that rule
and writes the number to `exam.json` before the twin is frozen.

| bugs only one side solves | lead 3 points | 4 points | 5 points | 7 points |
|---|---|---|---|---|
| 10% | 72% | 92% | 99% | 100% |
| 15% | 56% | 79% | 93% | 100% |
| 20% | 46% | 68% | 85% | 98% |
| 25% | 40% | 59% | 77% | 96% |

(600 bugs; `python bench/exam/stats.py` prints this table.)

The lead is an average over eight weeks. If it grows steadily from nothing, an average of
5 points means about 9 points by week 8. A smaller gain can be real and still come out as
"can't tell".

## Reported, but not deciding

- main against twin (everything), and main against agent (what people added), by the same
  rules. They are descriptions; no "yes" from them answers the question.
- The lead week by week, and weeks 5-8 against weeks 1-4: does it grow?
- The first exam: one version of Ouroboros from the end of each month since February 2026,
  on bugs fixed in December 2026. It shows the past. It cannot separate the agent's work
  from people's.

## Known limits

- The exam asks "make this failing test pass", in other people's code. Ouroboros's daily
  work is mostly finding bugs in its own.
- Every version starts each bug with no memory. Gains stored in its memory do not count.
- Every version is told which source files matter by the same rule (`focus.py`: the files
  the failing tests import) and runs through the same adapter (`shim.py`), which is not
  how it runs at home.
- Bugs fixed after the freeze cannot be in the versions. They could only be in the model
  if it were trained after the fix; the model is the same for all, so this moves every
  score, not the difference.

## Amendments

**2026-12-25, before any exam.** At most 6 bugs per project instead of 4. Counting the
last five weeks of fixes, the 41 projects proven so far would have given about 50-70 usable
bugs a week at 4 per project and 60-90 at 6, against 75 planned. If a week still has fewer
fresh bugs than planned, its exam uses all there are and the planned total does not shrink:
under 80% of it, the answer is "can't tell".

**2026-12-25, before any exam.** Bugs whose new tests cannot even be imported without the
fix are no longer used (3 of 313). Since #778 Ouroboros rejects such a fix by rule, so they
could not tell the versions apart.
