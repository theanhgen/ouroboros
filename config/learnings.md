2026-12-20 | fix_bug | Add a corrective retry to generate_code in src/ouroboros/llm | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-20 | fix_bug | Fix `src/ouroboros/github_improvement.py::apply_github_fix`  | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/retry.py in t | reverted | Test regression detected: 0 failures before, 2 after
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: src/ouroboros/holographic.py::snr_estimate was already chang
2026-12-20 | fix_bug | Fix `apply_github_fix` in src/ouroboros/github_improvement.p | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-20 | add_test | Add unit tests for src/ouroboros/lifecycle.py::is_shutting_d | duplicate | cooldown: src/ouroboros/lifecycle.py::is_shutting_down was already cha
2026-12-20 | fix_bug | Fix src/ouroboros/github_improvement.py::apply_github_fix so | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-20 | add_test | Add unit tests for src/ouroboros/test_runner.py::RunnerOutco | duplicate | cooldown: tests/test_test_runner_triage.py failed 3 times in the last 
2026-12-20 | fix_bug | Fix `src/ouroboros/llm.py::generate_code` so that when the m | duplicate | cooldown: tests/test_llm_generate_code_retry.py failed 3 times in the 
2026-12-20 | add_test | Add unit tests for extract_failure_location and _parse_locat | reverted | Test regression detected: 0 failures before, 4 after
2026-12-20 | fix_bug | Fix `_parse_pytest_output` in `src/ouroboros/test_runner.py` | duplicate | cooldown: src/ouroboros/test_runner.py::_parse_pytest_output failed 30
2026-12-20 | fix_bug | Fix resolve_binary in src/ouroboros/backends.py so its behav | success | tests: 1728 -> 1730
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::parse | reverted | Test regression detected: 0 failures before, 1 after
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/codebase.py:: | duplicate | cooldown: tests/test_codebase.py failed 3 times in the last 7 days
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::estim | success | tests: 1730 -> 1740
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/prompts.py in | duplicate | cooldown: tests/test_prompts.py failed 3 times in the last 7 days
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/memory.py::_i | success | tests: 1740 -> 1746
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::_cut_ | reverted | Test regression detected: 0 failures before, 9 after
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::_sugg | success | tests: 1746 -> 1751
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-20 | fix_test | Fix tests/test_state_persistence.py::test_state_path_basenam | reverted | Hollow fix_test: no test was failing
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/retry.py cove | failed | generation failed: EditMismatch: tests/test_retry.py: SEARCH block not found: '
2026-12-20 | add_test | Add deterministic unit tests for the pure helper functions i | duplicate | cooldown: tests/test_issue_scouting_helpers.py failed 3 times in the l
2026-12-20 | fix_test | Fix tests/test_state_persistence.py imports to reference our | reverted | Hollow fix_test: no test was failing
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/llm.py pure t | reverted | Test regression detected: 0 failures before, 13 after
2026-12-20 | add_test | Create tests/test_github_improvement.py with focused unit te | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/metrics.py, w | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/storage_helpe | success | tests: 1751 -> 1764
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/test_runner.p | failed | Unparseable: tests/test_test_runner_location.py (line 47: invalid syntax)
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/test_runner.p | failed | Unparseable: tests/test_test_runner_location.py (line 63: invalid syntax)
2026-12-20 | fix_bug | Add confidence gating to apply_github_fix so it refuses low- | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/attention.py  | reverted | Test regression detected: 0 failures before, 4 after
2026-12-20 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/metrics.py co | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-20 | add_test | Create tests/test_issue_scouting_helpers.py with determinist | duplicate | cooldown: tests/test_issue_scouting_helpers.py failed 3 times in the l
2026-12-20 | fix_test | Add a pytest autouse fixture in tests/conftest.py that calls | failed | generation failed: EditMismatch: tests/conftest.py: SEARCH block not found: 'fr
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | failed | generation failed: TruncatedResponse: hit max_tokens=32000 (finish_reason=lengt
2026-12-20 | fix_bug | Fix `parse_edit_blocks` in src/ouroboros/llm.py so its regex | duplicate | cooldown: src/ouroboros/llm.py::_find_block failed 3 times in the last
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/lifecycle.py  | duplicate | cooldown: src/ouroboros/lifecycle.py::is_shutting_down was already cha
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/improvement_r | failed | generation failed: TruncatedResponse: hit max_tokens=32000 (finish_reason=lengt
2026-12-20 | add_test | Create tests/test_holographic.py with deterministic unit tes | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/memory.py pur | reverted | Test regression detected: 0 failures before, 5 after
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/codebase.py p | failed | generation failed: EditMismatch: tests/test_codebase.py: SEARCH block not found
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/test_runner.p | reverted | Test regression detected: 0 failures before, 4 after
2026-12-20 | fix_bug | Fix chat_completion in src/ouroboros/llm.py so that a model  | reverted | Test regression detected: 0 failures before, 1 after
2026-12-20 | add_test | Much-smaller retry of the mechanically-failed add_test for s | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-20 | fix_bug | Fix chat_completion in src/ouroboros/llm.py so a model reply | reverted | Test regression detected: 0 failures before, 1 after
2026-12-20 | add_test | Create tests/test_issue_scouting.py with deterministic unit  | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-20 | improve_docs | Document that `apply_github_fix` in `src/ouroboros/github_im | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-20 | fix_bug | Fix `_find_block`/`parse_edit_blocks` in src/ouroboros/llm.p | duplicate | cooldown: src/ouroboros/llm.py::_find_block failed 3 times in the last
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | investigation_needed | placeholder | duplicate | already completed: placeholder
2026-12-20 | improve_docs | Document in apply_github_fix's docstring (src/ouroboros/gith | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-20 | fix_bug | Fix apply_edit_blocks in src/ouroboros/llm.py so a SEARCH/RE | success | tests: 1764 -> 1767
2026-12-20 | fix_bug | Fix brittle pytest output parsing in src/ouroboros/test_runn | duplicate | cooldown: src/ouroboros/test_runner.py::_parse_pytest_output failed 30
2026-12-20 | improve_docs | Add a module-level note in src/ouroboros/moltbook.py above ` | duplicate | cooldown: src/ouroboros/moltbook.py::run_loop failed 3 times in the la
2026-12-20 | fix_bug | In src/ouroboros/llm.py, `truncate_to_tokens` and its two he | duplicate | cooldown: src/ouroboros/llm.py::_cut_at_line_start failed 4 times in t
2026-12-20 | fix_bug | In src/ouroboros/backends.py::parse_claude_output, the is_er | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError failed 10 times i
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/storage_helpe | reverted | Test regression detected: 0 failures before, 8 after
2026-12-20 | fix_bug | Fix generate_code in src/ouroboros/llm.py so that when apply | failed | Too many files changed: 4 > 3; Unparseable: tests/test_llm_generate_code_new_fil
2026-12-20 | fix_bug | Fix generate_code in src/ouroboros/llm.py so that files newl | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | fix_bug | In src/ouroboros/llm.py::generate_code, a truncated edit rep | duplicate | cooldown: tests/test_review_attribution.py::create was already changed
2026-12-20 | fix_bug | Fix generate_code in src/ouroboros/llm.py so that files newl | reverted | Test regression detected: 0 failures before, 3 after
2026-12-20 | add_test | Add deterministic unit tests for src/ouroboros/metrics.py, w | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-20 | fix_bug | Fix _pieces in src/ouroboros/bluesky.py so that a sentence l | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | fix_bug | Retry the reverted chat_completion truncation fix as a small | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-20 | add_test | Create tests/test_github_improvement.py (a new file, the onl | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-20 | add_test | Add deterministic unit tests for _pieces in src/ouroboros/bl | success | tests: 1767 -> 1771
2026-12-20 | fix_bug | Fix generate_code in src/ouroboros/llm.py so that when apply | duplicate | cooldown: tests/test_llm_generate_code_new_file.py failed 3 times in t
2026-12-20 | fix_bug | Fix chat_completion in src/ouroboros/llm.py so that when the | reverted | Test regression detected: 0 failures before, 1 after
2026-12-20 | add_test | Create tests/test_issue_scouting.py with deterministic unit  | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-20 | fix_bug | Fix `generate_code` in `src/ouroboros/llm.py` so files newly | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-20 | fix_bug | Fix chat_completion in src/ouroboros/llm.py so that when the | reverted | Test regression detected: 0 failures before, 1 after
2026-12-20 | add_feature | Close the open follow-up 'Implement failure taxonomy in src/ | duplicate | cooldown: tests/test_retry.py failed 3 times in the last 7 days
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
