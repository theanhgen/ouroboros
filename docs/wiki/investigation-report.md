# Investigation Report — Status: BLOCKED PENDING INPUTS

- **Task type:** `investigation_needed`
- **Status:** Cannot start Step 1. No candidate bug, implicated code, discovery context,
  or authority for "correct" behavior was supplied.
- **Guardrail honored:** zero edits to production/source code; no fix proposed.

## Inputs required before Step 1

1. **Candidate bug** — observed vs. expected behavior, and how it was noticed.
2. **Implicated code** — file(s)/function(s)/commit, or a paste of the relevant code.
3. **Discovery context** — crash, user report, code reading, flaky test; include any
   traceback or output verbatim.
4. **Authority for "correct"** — docstring, docs, spec, or the requester's stated expectation.

## Protocol (resumes at Step 1 once inputs arrive)

- **Step 1 — Reproduce in isolation:** minimal scratch script or throwaway pytest against
  the suspect path with the reported inputs; record actual vs. expected verbatim.
  Exit: reproduced → continue; else check environment/version deltas, then report
  "not reproducible" and stop.
- **Step 2 — Characterize:** minimize the triggering input; list affected callers/variants;
  determine determinism (every run vs. concurrency/platform/locale/Python-version/data-shape
  dependent).
- **Step 3 — Locate the mechanism:** trace the symptom to exact lines; name the mechanism
  (e.g., mutable default arg, shared state, swallowed exception, off-by-one, naive datetime);
  rule out caller/harness red herrings; grep for the same pattern elsewhere to size blast radius.
- **Step 4 — Adjudicate:** read docstrings, type hints, comments, docs; check existing tests
  (a test asserting the suspect output means a behavior change, not a bug fix — flag it);
  check `git blame`/history/linked issues for deliberate behavior.
  Exit: confirmed-bug / intended-behavior / ambiguous.
- **Step 5 — Prove with a test:** on a scratch branch, write a test asserting the correct
  behavior and run it against current code. Fails for the expected reason → bug confirmed,
  test is the evidence. Passes → candidate refuted, delete the test. Run the full suite to
  find dependents. Nothing merges; artifacts stay on the scratch branch.
- **Step 6 — Report and decision gate:** deliver minimal repro, confirming/refuting test,
  short RCA (file:line, mechanism, blast radius), severity. Outcomes:
  confirmed → hand off as `fix_bug` (plan starts from the Step 5 test);
  refuted → close with evidence; ambiguous → present both readings, no code change until
  intended behavior is decided.

## Log

- Investigation opened; blocked pending the four inputs above. No repro attempted,
  no test written, no source files touched.
