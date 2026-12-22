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
2026-12-21 | add_test | Add unit tests for src/ouroboros/metrics.py in tests/test_me | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-21 | add_test | Add unit tests for src/ouroboros/self_modify.py::modify_conf | reverted | New test errors detected: 0 errors before, 1 after
2026-12-21 | add_test | Add unit tests for the pure string helpers in src/ouroboros/ | success | tests: 1821 -> 1828
2026-12-22 | fix_bug | Fix _step_implement in src/ouroboros/community_improvement.p | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-22 | fix_bug | Fix `_step_implement` in `src/ouroboros/community_improvemen | duplicate | cooldown: src/ouroboros/community_improvement.py::_step_implement fail
2026-12-22 | add_test | Add unit tests for src/ouroboros/improvement_runner.py pure  | reverted | Test regression detected: 0 failures before, 8 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::apply | success | tests: 1828 -> 1834
2026-12-22 | add_test | Add unit tests for src/ouroboros/knowledge_base.py pure func | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-22 | fix_bug | Fix `moltbook.py::_shorten` bug where appending the ellipsis | failed | Unparseable: tests/test_moltbook_shorten.py (line 28: invalid syntax)
2026-12-22 | fix_bug | Fix `_shorten` in src/ouroboros/moltbook.py so that when `li | failed | generation failed: EditMismatch: src/ouroboros/moltbook.py: SEARCH block not fo
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::chat_ | reverted | Test regression detected: 0 failures before, 5 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/backends.py p | failed | Unparseable: tests/test_backends_pure_helpers.py (line 114: invalid syntax)
2026-12-22 | add_test | Add unit tests for src/ouroboros/issue_scouting.py pure help | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::trunc | duplicate | cooldown: tests/test_llm_truncate_tokens.py was already changed succes
2026-12-22 | fix_bug | Fix `filter_untrusted_config_updates` in src/ouroboros/self_ | failed | reviewer rejected
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/retry.py: bac | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/attention.py  | reverted | Test regression detected: 0 failures before, 9 after
2026-12-22 | fix_bug | Add a low-confidence guard to `apply_github_fix` in src/ouro | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-22 | add_test | Add deterministic unit tests for the pure HRR functions in s | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/storage_helpe | reverted | Test regression detected: 0 failures before, 7 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/prompts.py pr | success | tests: 1834 -> 1858
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/system.py::_t | duplicate | cooldown: tests/test_system.py failed 3 times in the last 7 days
2026-12-22 | fix_bug | Add a low-confidence guard to apply_github_fix in src/ourobo | duplicate | cooldown: tests/test_github_improvement.py failed 8 times in the last 
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::apply | duplicate | already completed: Add deterministic unit tests for src/ouroboros/llm.
2026-12-22 | fix_bug | Fix path inheritance in parse_edit_blocks: when a model emit | reverted | Test regression detected: 0 failures before, 2 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::model | reverted | Test regression detected: 0 failures before, 3 after
2026-12-22 | fix_bug | Fix parse_claude_output in src/ouroboros/backends.py so a cl | reverted | Deleted tests: the change removes 1 existing test(s): test_parse_claude_output_e
2026-12-22 | refactor | Remove the unused `from .test_runner import run_tests` impor | success | tests: 1858 -> 1858
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | failed | Refusing to overwrite src/ouroboros/holographic.py: it exists but the change was
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::apply | reverted | Test regression detected: 0 failures before, 4 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py pure l | success | tests: 1858 -> 1868
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/llm.py::_form | reverted | Test regression detected: 0 failures before, 7 after
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-22 | add_test | Add deterministic unit tests for the pure helper functions i | reverted | Test regression detected: 0 failures before, 12 after
2026-12-22 | fix_bug | Fix `parse_claude_output` in src/ouroboros/backends.py so a  | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError failed 11 times i
2026-12-22 | add_test | Add deterministic unit tests for the pure helper functions i | duplicate | cooldown: tests/test_test_runner_helpers.py failed 3 times in the last
2026-12-22 | fix_bug | Fix `parse_edit_blocks` in `src/ouroboros/llm.py` so the `pa | duplicate | cooldown: src/ouroboros/llm.py::parse_edit_blocks was already changed 
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/community_imp | failed | generation failed: EditMismatch: tests/test_community_improvement.py: SEARCH bl
2026-12-22 | fix_bug | Change parse_claude_output in src/ouroboros/backends.py to r | success | tests: 1868 -> 1869
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | failed | generation failed: EditMismatch: tests/test_holographic_snr.py: SEARCH block no
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | reverted | New test errors detected: 0 errors before, 1 after
2026-12-22 | fix_bug | Fix snr_estimate in src/ouroboros/holographic.py so that whe | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/config.py cov | reverted | Test regression detected: 0 failures before, 2 after
2026-12-22 | add_test | Add deterministic unit tests for pure string/numeric helpers | reverted | Test regression detected: 0 failures before, 6 after
2026-12-22 | fix_bug | Add a low-confidence guard to apply_github_fix in src/ourobo | duplicate | cooldown: tests/test_github_improvement.py failed 8 times in the last 
2026-12-22 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | duplicate | cooldown: src/ouroboros/config_schema.py::_closest was already changed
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
