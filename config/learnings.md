2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-20 | fix_bug | Retry as a smaller change: fix _pieces in src/ouroboros/blue | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | fix_test | Add deterministic unit tests for src/ouroboros/test_runner.p | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/test_runner.p | reverted | Test regression detected: 0 failures before, 2 after
2026-12-20 | add_test | Create tests/test_github_improvement.py (a new file, the ONL | duplicate | cooldown: tests/test_github_improvement.py failed 6 times in the last 
2026-12-20 | fix_bug | Fix the attention.publish call in src/ouroboros/moltbook.py' | failed | no code generated
2026-12-20 | investigation_needed | PROPOSE NOTHING YET -- verifying a candidate bug first | success | tests: 1777 -> 1777
2026-12-20 | fix_bug | In src/ouroboros/moltbook.py's comment/reply publishing path | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-20 | add_test | Add deterministic unit tests for the failure-triage and root | duplicate | cooldown: tests/test_test_runner_triage.py failed 3 times in the last 
2026-12-20 | add_test | Read the apply_github_fix source to write a failing-reproduc | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-20 | add_test | Add tests/test_llm_create_completion_guard.py with determini | duplicate | cooldown: src/ouroboros/llm.py::_create_completion_once failed 3 times
2026-12-20 | fix_bug | In src/ouroboros/moltbook.py, the auto-comment and auto-post | failed | Too many lines changed: 205 > 200
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-20 | fix_bug | In src/ouroboros/moltbook.py, the auto-comment block (line ~ | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | fix_bug | In `_parse_pytest_output` (src/ouroboros/test_runner.py, the | duplicate | cooldown: src/ouroboros/test_runner.py::_parse_pytest_output failed 28
2026-12-20 | fix_bug | Fix the argument wiring at the auto-comment publish call sit | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-20 | fix_bug | Add a single truncation-retry to the LLM call path in src/ou | failed | planning call failed: APITimeoutError: Request timed out.
2026-12-20 | investigation_needed | Verify two candidate bugs before proposing a fix. (A) The at | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | refactor | Remove the dead, misleading docstring claim in src/ouroboros | reverted | Test regression detected: 0 failures before, 4 after
2026-12-20 | investigation_needed | Verify two candidate bugs and one refactor before proposing  | failed | generation failed: EditMismatch: src/ouroboros/llm.py: SEARCH block not found: 
2026-12-21 | fix_bug | Add a one-shot truncation retry to src/ouroboros/llm.py::cha | reverted | Test regression detected: 0 failures before, 1 after
2026-12-21 | add_test | Resolve the priority-8 backlog item by writing the corrected | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-21 | fix_bug | In src/ouroboros/backends.py::_snapshot_tracked_dirty, dirty | failed | Unparseable: src/ouroboros/backends.py (line 1: unexpected indent)
2026-12-21 | fix_bug | In src/ouroboros/backends.py, a tracked file that was alread | success | tests: 1777 -> 1780
2026-12-21 | fix_bug | ... | reverted | Test regression detected: 0 failures before, 1 after
2026-12-21 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-21 | add_test | Add tests/test_issue_scouting.py with focused unit tests for | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-21 | fix_bug | Fix the argument wiring at the auto-comment publish call sit | failed | generation failed: EditMismatch: src/ouroboros/moltbook.py: SEARCH block not fo
2026-12-21 | fix_bug | In src/ouroboros/retry.py, `is_retryable` (line ~60) classif | duplicate | cooldown: src/ouroboros/retry.py::backoff_delay was already changed su
2026-12-21 | fix_bug | Fix generate_code in src/ouroboros/llm.py so a truncated mod | failed | Unparseable: tests/test_llm_generate_code_truncated_retry.py (line 42: untermina
2026-12-21 | add_test | Add unit tests for the untested failure-analysis helpers in  | duplicate | cooldown: tests/test_test_runner.py failed 3 times in the last 7 days
2026-12-21 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-21 | add_test | Add unit tests for src/ouroboros/config_schema.py covering v | duplicate | cooldown: src/ouroboros/config_schema.py::_closest was already changed
2026-12-21 | add_test | Add tests/test_lifecycle.py covering the process-wide shutdo | failed | generation failed: EditMismatch: tests/test_lifecycle.py: SEARCH block not foun
2026-12-21 | add_test | Add tests/test_lifecycle.py with deterministic unit tests fo | failed | generation failed: EditMismatch: tests/test_lifecycle.py: SEARCH block not foun
2026-12-21 | fix_test | Check whether tests/test_github_improvement.py exists and ex | failed | generation failed: EditMismatch: tests/test_github_improvement.py: SEARCH block
2026-12-21 | add_test | Add tests/test_lifecycle.py with deterministic unit tests fo | failed | generation failed: EditMismatch: tests/test_lifecycle.py: SEARCH block not foun
2026-12-21 | add_test | Add tests/test_knowledge_base.py with deterministic unit tes | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-21 | refactor | Read review_code_changes and its caller to understand the me | success | tests: 1780 -> 1780
2026-12-21 | add_test | Add tests/test_memory.py with unit tests for MemoryStore.ind | duplicate | cooldown: tests/test_memory.py was already changed successfully in the
2026-12-21 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-21 | add_test | Add tests/test_metrics.py with deterministic unit tests for  | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-21 | fix_test | Add deterministic unit tests for src/ouroboros/retry.py cove | failed | no code generated
2026-12-21 | add_test | Add unit tests for src/ouroboros/holographic.py covering all | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-21 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::fit_m | reverted | Test regression detected: 0 failures before, 5 after
2026-12-21 | fix_bug | Make generate_code in src/ouroboros/llm.py retry once on a t | success | tests: 1780 -> 1782
2026-12-21 | add_test | Add deterministic unit tests for src/ouroboros/improvement_r | failed | reviewer rejected
2026-12-21 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-21 | refactor | Extract the repeated trim-state logic from src/ouroboros/mol | failed | generation failed: EditMismatch: src/ouroboros/moltbook.py: SEARCH block not fo
2026-12-21 | add_test | Add unit tests for the untested pure functions in src/ourobo | reverted | Test regression detected: 0 failures before, 5 after
2026-12-21 | fix_bug | Fix `apply_github_fix` in `src/ouroboros/github_improvement. | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-21 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-21 | add_test | Add deterministic unit tests for pure functions in src/ourob | failed | generation failed: EditMismatch: tests/test_lessons.py: SEARCH block not found:
2026-12-21 | fix_bug | Fix brittle pytest output parsing in test_runner.py's _parse | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-21 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | failed | Unparseable: tests/test_config_schema.py (line 176: invalid syntax)
2026-12-21 | fix_bug | In src/ouroboros/llm.py::generate_code, the edit-mismatch co | success | tests: 1782 -> 1784
2026-12-21 | fix_bug | Fix _parse_pytest_output in src/ouroboros/test_runner.py: it | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-21 | fix_bug | Fix _parse_pytest_output in src/ouroboros/test_runner.py: re | reverted | Test regression detected: 0 failures before, 9 after
2026-12-21 | fix_bug | Fix generate_code's "no SEARCH/REPLACE blocks" corrective ro | success | tests: 1784 -> 1785
2026-12-21 | fix_bug | Fix _parse_pytest_output in src/ouroboros/test_runner.py so  | duplicate | cooldown: tests/test_test_runner_summary.py failed 3 times in the last
2026-12-21 | fix_bug | Fix `generate_code`'s 'no SEARCH/REPLACE blocks' corrective  | duplicate | already completed: Fix generate_code's "no SEARCH/REPLACE blocks" corr
2026-12-21 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-21 | refactor | Extract the repeated trimming logic from `_trim_self_questio | failed | generation failed: EditMismatch: src/ouroboros/moltbook.py: SEARCH block not fo
2026-12-21 | fix_bug | In src/ouroboros/llm.py::apply_edit_blocks, when a SEARCH bl | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-21 | fix_bug | In src/ouroboros/llm.py::apply_edit_blocks, a SEARCH block i | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-21 | add_feature | Add a failure-taxonomy function `classify_error(exc) -> str` | duplicate | cooldown: src/ouroboros/retry.py::is_daily_quota_exhausted was already
2026-12-21 | add_test | Add unit tests for src/ouroboros/metrics.py's pure functions | reverted | Test regression detected: 0 failures before, 2 after
2026-12-21 | fix_bug | Fix apply_edit_blocks fuzzy SEARCH matching to handle traili | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-21 | add_test | Create tests/test_issue_scouting.py with focused, determinis | duplicate | cooldown: src/ouroboros/issue_scouting.py::_build_issue_body failed 3 
2026-12-21 | fix_bug | Fix apply_github_fix in src/ouroboros/github_improvement.py  | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-21 | fix_bug | Fix generate_code's 'no SEARCH/REPLACE blocks' corrective ro | duplicate | already completed: Fix generate_code's "no SEARCH/REPLACE blocks" corr
2026-12-21 | fix_bug | Fix `generate_code` in src/ouroboros/llm.py so its correctiv | duplicate | cooldown: src/ouroboros/llm.py::generate_code was already changed succ
2026-12-21 | fix_test | Add unit tests for metrics.py pure functions _policy_violati | reverted | Hollow fix_test: no test was failing
2026-12-21 | fix_bug | Add a confidence threshold check to apply_github_fix in src/ | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-21 | add_test | Add unit tests for src/ouroboros/holographic.py pure functio | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-21 | fix_bug | Fix `_parse_pytest_output` in src/ouroboros/test_runner.py s | duplicate | cooldown: src/ouroboros/test_runner.py::_parse_pytest_output failed 18
2026-12-21 | fix_bug | Fix `_run_claude` in src/ouroboros/backends.py so a model st | duplicate | cooldown: src/ouroboros/backends.py::_run_agy failed 3 times in the la
2026-12-21 | fix_test | Fix tests/test_github_improvement.py::TestGitHubImprovement: | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-21 | add_test | Add unit tests for src/ouroboros/metrics.py pure functions ` | reverted | Test regression detected: 0 failures before, 4 after
2026-12-21 | fix_bug | Fix `apply_edit_blocks` in `src/ouroboros/llm.py` to use the | duplicate | cooldown: src/ouroboros/llm.py::_find_block was already changed succes
2026-12-21 | refactor | In `src/ouroboros/moltbook.py`, replace the inline list trim | failed | generation failed: EditMismatch: src/ouroboros/moltbook.py: SEARCH block not fo
2026-12-21 | refactor | In src/ouroboros/moltbook.py, extract the duplicated list-tr | failed | generation failed: EditMismatch: src/ouroboros/moltbook.py: SEARCH block not fo
2026-12-21 | add_test | Add unit tests for src/ouroboros/test_runner.py::_extract_co | failed | Unparseable: src/ouroboros/test_runner.py (line 1: unexpected indent)
2026-12-21 | add_test | Add comprehensive unit tests for src/ouroboros/test_runner.p | reverted | Test regression detected: 0 failures before, 1 after
2026-12-21 | add_test | Add unit tests for src/ouroboros/knowledge_base.py in a new  | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-21 | fix_bug | Fix `parse_edit_blocks` in `llm.py` to extract file paths fr | duplicate | cooldown: src/ouroboros/llm.py::parse_edit_blocks was already changed 
2026-12-21 | add_test | Add unit tests for src/ouroboros/community_improvement.py::_ | reverted | Test regression detected: 0 failures before, 1 after
2026-12-21 | add_test | Add unit tests for src/ouroboros/issue_scouting.py pure func | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-21 | add_test | Add unit tests for src/ouroboros/config_schema.py pure valid | reverted | Test regression detected: 0 failures before, 17 after
2026-12-21 | add_test | Add unit tests for src/ouroboros/prompts.py pure prompt-load | reverted | Test regression detected: 0 failures before, 3 after
2026-12-21 | add_test | Add unit tests for src/ouroboros/self_modify.py::modify_conf | failed | Unparseable: src/ouroboros/self_modify.py (line 1: unexpected indent)
2026-12-21 | add_test | Add unit tests for src/ouroboros/issue_scouting.py pure func | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-21 | add_test | Add unit tests for src/ouroboros/improvement_runner.py pure  | failed | generation failed: EditMismatch: tests/test_improvement_runner.py: SEARCH block
2026-12-21 | fix_bug | Fix `_extract_coverage_from_output` in src/ouroboros/test_ru | duplicate | cooldown: src/ouroboros/test_runner.py::_extract_coverage_from_output 
2026-12-21 | fix_bug | Fix agent mode binary resolution for gateways in src/ourobor | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-21 | add_test | Add unit tests for src/ouroboros/holographic.py pure HRR fun | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-21 | fix_bug | Fix `content_overlap` in src/ouroboros/backlog.py to return  | duplicate | cooldown: src/ouroboros/backlog.py::add_item was already changed succe
2026-12-21 | fix_test | Add a regression test `tests/test_cross_post_no_credentials. | reverted | Test regression detected: 0 failures before, 1 after
2026-12-21 | add_test | Add unit tests for src/ouroboros/moltbook.py::_shorten in a  | reverted | Test regression detected: 0 failures before, 5 after
2026-12-21 | add_test | Add unit tests for src/ouroboros/backends.py::_build_agent_p | failed | Unparseable: tests/test_backends_agent_prompt.py (line 63: invalid syntax)
