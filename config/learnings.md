2026-12-22 | add_test | Add deterministic unit tests for the pure JSON-parsing helpe | duplicate | cooldown: src/ouroboros/llm.py::parse_json_reply was already changed s
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-22 | fix_bug | Fix `attention.py::verification_blocked` so that when `state | duplicate | cooldown: tests/test_attention.py failed 4 times in the last 7 days
2026-12-22 | fix_test | Add unit tests for evaluation.py's load_history, _backfill_h | reverted | Test regression detected: 0 failures before, 2 after
2026-12-22 | add_test | Add unit tests for lessons.py drop_noop_changes, hollow_reas | failed | Unparseable: tests/test_lesson_helpers.py (line 91: invalid syntax)
2026-12-22 | fix_bug | Fix parse_claude_output in src/ouroboros/backends.py to rais | duplicate | cooldown: src/ouroboros/backends.py::parse_claude_output was already c
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-22 | fix_bug | Fix `verify=False` handling in `llm.create_completion` so th | duplicate | cooldown: src/ouroboros/llm.py::create_completion failed 3 times in th
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-22 | fix_bug | Fix `parse_edit_blocks` in `src/ouroboros/llm.py` so it corr | duplicate | cooldown: src/ouroboros/llm.py::_find_block was already changed succes
2026-12-22 | fix_bug | Fix self_modify.modify_config to wrap unexpected exceptions  | success | tests: 1869 -> 1870
2026-12-22 | fix_bug | Fix NameError in attention.py::step_replies: `verification_b | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-22 | fix_bug | Fix parse_claude_output in src/ouroboros/backends.py to vali | success | tests: 1870 -> 1874
2026-12-22 | fix_bug | Fix NameError in attention.py: `verification_blocked` is cal | failed | generation failed: EditMismatch: tests/test_attention.py: SEARCH block not foun
2026-12-22 | add_test | Add deterministic unit tests for the pure failure-triage hel | duplicate | cooldown: tests/test_test_runner_helpers.py failed 3 times in the last
2026-12-22 | add_test | Add unit tests for src/ouroboros/issue_scouting.py::_build_i | duplicate | cooldown: tests/test_issue_scouting_helpers.py failed 3 times in the l
2026-12-22 | fix_bug | Fix brittle pytest output parsing in test_runner.py::_parse_ | duplicate | cooldown: src/ouroboros/test_runner.py::_parse_location_from_string fa
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-22 | add_feature | Add a RetryDecision dataclass with fields retryable (bool),  | duplicate | cooldown: src/ouroboros/retry.py::is_retryable was already changed suc
2026-12-22 | fix_test | Add deterministic unit tests for snr_estimate in src/ourobor | failed | Refusing to overwrite src/ouroboros/holographic.py: it exists but the change was
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | success | tests: 1874 -> 1927
2026-12-22 | fix_bug | In attention.py::step_replies, day['replies'] is incremented | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-22 | fix_bug | Fix `attention.py::step_replies` to call `verification_block | reverted | Unproven fix: a fix_bug change must add or change a test that fails without the 
2026-12-22 | fix_bug | Fix `src/ouroboros/community_improvement.py::_step_post` to  | reverted | Unproven fix: a fix_bug change must add or change a test that fails without the 
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/metrics.py co | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-22 | add_test | Add deterministic unit tests in tests/test_memory_pure.py fo | duplicate | cooldown: src/ouroboros/memory.py::_clamp_trust was already changed su
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-22 | add_test | Add unit tests for src/ouroboros/knowledge_base.py pure help | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | reverted | Test regression detected: 0 failures before, 3 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-22 | fix_bug | Fix `community_improvement.py::_step_post` to call `attentio | reverted | Unproven fix: a fix_bug change must add or change a test that fails without the 
2026-12-22 | add_test | Add deterministic unit tests for storage_helper.py JSON util | reverted | Test regression detected: 0 failures before, 8 after
2026-12-22 | add_test | Add deterministic unit tests for the pure helpers in src/our | duplicate | cooldown: src/ouroboros/attention.py::_clip failed 5 times in the last
2026-12-22 | fix_bug | Fix `apply_edit_blocks` in src/ouroboros/llm.py so that when | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-22 | fix_bug | Fix step_replies in src/ouroboros/attention.py to call verif | success | tests: 1927 -> 1928
2026-12-22 | add_test | Add test test_apply_github_fix_fails_on_low_confidence to te | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-22 | add_test | Add deterministic unit tests for lessons.py pure functions c | failed | generation failed: EditMismatch: tests/test_lessons.py: SEARCH block not found:
2026-12-22 | fix_bug | Fix `attention.py::verification_blocked` so that when called | duplicate | cooldown: src/ouroboros/attention.py::verification_blocked was already
2026-12-22 | add_test | Add deterministic unit tests for snr_estimate in src/ourobor | success | tests: 1928 -> 1934
2026-12-22 | fix_bug | Fix `attention.py::step_replies` so `day['replies']` is only | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py pure t | duplicate | cooldown: src/ouroboros/llm.py::estimate_tokens was already changed su
2026-12-22 | add_test | Add deterministic unit tests for the untested pure helper fu | duplicate | cooldown: tests/test_test_runner_helpers.py failed 3 times in the last
2026-12-22 | fix_test | Run the full test suite once more and reproduce test_github_ | reverted | Test regression detected: 0 failures before, 1 after
2026-12-22 | add_test | Add unit tests for src/ouroboros/self_question.py::get_quest | reverted | Test regression detected: 0 failures before, 2 after
2026-12-22 | fix_bug | Fix `community_improvement.py::_step_post` to pass `now` to  | success | tests: 1934 -> 1935
2026-12-22 | add_test | Add unit tests for src/ouroboros/codebase.py pure functions: | duplicate | cooldown: tests/test_codebase.py was already changed successfully in t
2026-12-22 | add_test | Add deterministic unit tests for config.reviewer_safety_kwar | success | tests: 1935 -> 1942
2026-12-22 | add_test | Add unit tests for src/ouroboros/metrics.py covering record_ | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-22 | fix_bug | Fix `attention.py::parse_json_object` so that JSON with trai | duplicate | cooldown: tests/test_attention.py failed 5 times in the last 7 days
2026-12-22 | add_test | Add deterministic unit tests for the untested pure helpers i | duplicate | cooldown: tests/test_test_runner_simple_helpers.py was already changed
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-22 | add_test | Add unit tests for _extract_error_type in src/ouroboros/test | reverted | Test regression detected: 0 failures before, 4 after
2026-12-22 | add_test | Add deterministic unit tests for the pure HRR/vector helpers | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-22 | fix_bug | Fix `_extract_error_type` in src/ouroboros/test_runner.py: i | duplicate | cooldown: src/ouroboros/test_runner.py::_extract_error_type failed 7 t
2026-12-22 | fix_bug | Fix wiki.py generate_changelog_page to guard against None te | success | tests: 1942 -> 1944
2026-12-22 | add_test | Add unit tests for pure helper functions in src/ouroboros/me | reverted | Test regression detected: 0 failures before, 19 after
2026-12-22 | add_test | Add unit tests for retry.py covering is_retryable (retryable | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-22 | add_test | Add deterministic unit tests for llm.py pure helpers _cut_at | duplicate | cooldown: tests/test_llm_cut_helpers.py was already changed successful
2026-12-22 | add_test | Add deterministic unit tests for the HRR vector operations i | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-22 | fix_bug | Fix `snr_estimate` in src/ouroboros/holographic.py to check  | duplicate | cooldown: src/ouroboros/holographic.py::snr_estimate was already chang
2026-12-22 | fix_bug | Fix two calls to attention.verification_blocked(state) in sr | reverted | New test errors detected: 0 errors before, 1 after
2026-12-22 | fix_test | Add unit tests for src/ouroboros/codebase.py pure functions  | reverted | Hollow fix_test: no test was failing
2026-12-22 | add_test | Add unit tests for llm.model_input_budget and llm.estimate_t | success | tests: 1944 -> 1957
2026-12-22 | fix_bug | Fix `attention.py::_clip` to correctly handle non-positive ` | duplicate | cooldown: src/ouroboros/attention.py::_clip failed 5 times in the last
2026-12-22 | fix_bug | Fix `attention.py::write_posts` to check `state.get("blocked | duplicate | cooldown: src/ouroboros/attention.py::step_post was already changed su
2026-12-22 | add_test | Add unit tests for src/ouroboros/policies.py pure path-norma | reverted | Test regression detected: 0 failures before, 21 after
2026-12-23 | fix_bug | Fix parse_edit_blocks in src/ouroboros/llm.py so that edit b | success | tests: 1957 -> 1960
2026-12-23 | add_test | Add deterministic unit tests for the untested HRR/vector fun | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-23 | fix_bug | Fix verification_blocked calls in attention.py step_post: at | duplicate | cooldown: src/ouroboros/attention.py::verification_blocked was already
2026-12-23 | fix_bug | Read _extract_error_type in test_runner.py | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-23 | add_test | Add unit tests for src/ouroboros/issue_scouting.py in a new  | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-23 | add_test | Add unit tests for src/ouroboros/metrics.py covering record_ | success | tests: 1960 -> 1961
2026-12-23 | add_test | Add unit tests for apply_edit_blocks indentation-shift handl | reverted | Test regression detected: 0 failures before, 2 after
2026-12-23 | fix_bug | Fix `attention.verification_blocked(state)` missing `now` ar | duplicate | cooldown: src/ouroboros/attention.py::verification_blocked was already
2026-12-23 | fix_bug | Fix `apply_edit_blocks` indentation handling in src/ouroboro | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-23 | fix_bug | Fix CLIClient._invoke in src/ouroboros/backends.py so subpro | success | tests: 1961 -> 1962
2026-12-23 | fix_bug | Fix `apply_edit_blocks` indentation-shift handling in `src/o | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-23 | add_test | Add unit tests for llm.truncate_to_tokens covering: empty st | reverted | New test errors detected: 0 errors before, 1 after
2026-12-23 | fix_test | Add regression tests for parse_edit_blocks to pin current be | failed | Unparseable: tests/test_llm_parse_edit_blocks.py (line 43: invalid syntax)
2026-12-23 | fix_bug | Fix LLMClient._invoke in src/ouroboros/backends.py so subpro | duplicate | already completed: Fix CLIClient._invoke in src/ouroboros/backends.py 
2026-12-23 | fix_bug | Read _extract_error_type in test_runner.py to understand its | failed | reviewer rejected
2026-12-23 | fix_bug | Fix `_extract_error_type` Priority 7 fallback in `src/ourobo | duplicate | cooldown: src/ouroboros/test_runner.py::_extract_error_type failed 7 t
2026-12-23 | add_test | Add a new test file tests/test_knowledge_base.py with unit t | failed | generation failed: EditMismatch: tests/test_knowledge_base.py: SEARCH block not
2026-12-23 | add_test | Add unit tests for src/ouroboros/knowledge_base.py, which ha | success | tests: 1962 -> 1966
2026-12-23 | add_test | Add unit tests for src/ouroboros/holographic.py in a new fil | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-23 | add_test | Add unit tests for src/ouroboros/retry.py, which has zero te | duplicate | cooldown: src/ouroboros/retry.py::backoff_delay was already changed su
2026-12-23 | add_test | Add unit tests for src/ouroboros/issue_scouting.py in a new  | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-23 | fix_bug | Fix `_extract_error_type` in src/ouroboros/test_runner.py: P | duplicate | cooldown: src/ouroboros/test_runner.py::_extract_error_type failed 7 t
2026-12-23 | add_test | Add direct unit tests for `_top_idle_pct` in `src/ouroboros/ | duplicate | cooldown: src/ouroboros/system.py::get_system_stats was already change
2026-12-23 | add_test | Add unit tests for src/ouroboros/retry.py covering is_retrya | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-23 | fix_bug | Fix `_extract_error_type` Priority 7 fallback in src/ourobor | duplicate | cooldown: src/ouroboros/test_runner.py::_extract_error_type failed 7 t
2026-12-23 | fix_bug | Fix `apply_edit_blocks` indentation-shift handling in `src/o | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-23 | fix_bug | Fix `attention.py` `_ask` so a model reply containing zero c | duplicate | cooldown: tests/test_attention.py failed 5 times in the last 7 days
2026-12-23 | fix_bug | Fix step_replies in src/ouroboros/attention.py so the daily  | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-23 | fix_bug | Fix modify_runner_config in src/ouroboros/self_modify.py so  | duplicate | cooldown: tests/test_self_modify.py was already changed successfully i
2026-12-23 | fix_bug | Fix cross_post_bluesky in src/ouroboros/attention.py to hand | duplicate | cooldown: tests/test_attention.py failed 5 times in the last 7 days
2026-12-23 | add_test | Add a regression test to tests/test_backends_timeout_retry.p | failed | Unparseable: src/ouroboros/backends.py (line 1: unexpected indent)
2026-12-23 | fix_bug | Fix `IndexManager.record_outcome_feedback` in `src/ouroboros | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
