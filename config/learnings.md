2026-12-19 | add_feature | Add a failure taxonomy to src/ouroboros/retry.py: a new publ | duplicate | cooldown: tests/test_retry.py failed 3 times in the last 7 days
2026-12-19 | fix_bug | Read src/ouroboros/backlog.py's filter_backlog_items and for | duplicate | cooldown: tests/test_backlog.py was already changed successfully in th
2026-12-19 | investigation_needed | Read llm.py's edit-application path (_find_block, apply_edit | success | tests: 1673 -> 1673
2026-12-19 | fix_bug | In src/ouroboros/llm.py::review_code_changes, all three chat | duplicate | cooldown: src/ouroboros/llm.py::review_code_changes was already change
2026-12-19 | fix_bug | In src/ouroboros/test_runner.py, `_extract_coverage_from_out | duplicate | cooldown: src/ouroboros/test_runner.py::_extract_coverage_from_output 
2026-12-19 | investigation_pending | Reading llm.py edit-application path before proposing | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-19 | fix_bug | In src/ouroboros/llm.py::apply_edit_blocks, a block whose SE | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-19 | add_test | Add unit tests for test_runner.py's pure helpers _normalize_ | reverted | New test errors detected: 0 errors before, 1 after
2026-12-19 | fix_bug | In src/ouroboros/moltbook.py::run_loop, `_comment_codebase_c | reverted | Test regression detected: 0 failures before, 3 after
2026-12-19 | add_test | Add unit tests for src/ouroboros/memory.py's pure helper fun | failed | no code generated
2026-12-19 | fix_bug | In src/ouroboros/llm.py, `generate_code` calls `parse_edit_b | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-19 | add_test | Add unit tests for src/ouroboros/community_improvement.py's  | duplicate | cooldown: src/ouroboros/community_improvement.py::clear_community_impr
2026-12-19 | fix_bug | In src/ouroboros/llm.py::generate_code, the model's reply is | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-19 | fix_bug | Add a confidence guard to apply_github_fix so it refuses to  | duplicate | cooldown: tests/test_github_improvement.py failed 6 times in the last 
2026-12-19 | add_test | Add unit tests for src/ouroboros/codebase.py's pure function | duplicate | cooldown: tests/test_codebase.py failed 3 times in the last 7 days
2026-12-19 | fix_bug | Fix NameError in moltbook.py::run_loop: hoist `_comment_code | reverted | Test regression detected: 0 failures before, 1 after
2026-12-19 | fix_bug | Fix parse_claude_output in src/ouroboros/backends.py so a Cl | duplicate | cooldown: tests/test_backends.py was already changed successfully in t
2026-12-19 | fix_bug | Fix `validate_improvement` call in community_improvement.py: | duplicate | cooldown: src/ouroboros/community_improvement.py::_step_implement fail
2026-12-19 | fix_bug | Fix `CLIClient._invoke` in src/ouroboros/backends.py so a fa | duplicate | cooldown: src/ouroboros/backends.py::_invoke failed 28 times in the la
2026-12-19 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-19 | add_feature | Add a classify_error(exc) function to src/ouroboros/retry.py | duplicate | cooldown: tests/test_retry_classification.py failed 3 times in the las
2026-12-19 | fix_bug | ... | duplicate | cooldown: tests/test_test_runner.py failed 3 times in the last 7 days
2026-12-19 | fix_test | Read src/ouroboros/github_improvement.py and tests/test_gith | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-19 | add_test | Add unit tests for test_runner.py's pure helpers _normalize_ | duplicate | cooldown: tests/test_test_runner_helpers.py failed 3 times in the last
2026-12-19 | add_test | Create tests/test_metrics.py with deterministic unit tests f | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-19 | fix_bug | Fix `review_code_changes` in src/ouroboros/llm.py so a reply | duplicate | cooldown: src/ouroboros/llm.py::parse_json_reply failed 3 times in the
2026-12-19 | add_test | Create tests/test_holographic.py with deterministic unit tes | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-19 | add_test | Add unit tests for `src/ouroboros/backends.py::_agy_quota_er | reverted | Cannot validate change: fewer tests ran: 1673 before, 0 after
2026-12-19 | add_test | Add unit tests for `src/ouroboros/backends.py::_messages_to_ | duplicate | cooldown: tests/test_backends.py was already changed successfully in t
2026-12-19 | add_test | Add unit tests for src/ouroboros/issue_scouting.py::run_issu | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-19 | add_test | Add unit tests for src/ouroboros/storage_helper.py's pure he | duplicate | cooldown: tests/test_storage_helper.py failed 3 times in the last 7 da
2026-12-19 | fix_bug | Fix `validate_improvement` call in `community_improvement.py | duplicate | cooldown: src/ouroboros/community_improvement.py::_step_implement fail
2026-12-19 | add_test | Add unit tests for src/ouroboros/lifecycle.py's three module | duplicate | cooldown: src/ouroboros/lifecycle.py::is_shutting_down was already cha
2026-12-19 | add_test | Add deterministic unit tests for test_runner.py's pure helpe | reverted | New test errors detected: 0 errors before, 1 after
2026-12-19 | add_test | Add unit tests for src/ouroboros/test_runner.py's pure helpe | reverted | Test regression detected: 0 failures before, 4 after
2026-12-19 | fix_bug | Fix NameError in attention.py::cross_post_bluesky: `bluesky` | duplicate | cooldown: tests/test_attention.py failed 4 times in the last 7 days
2026-12-19 | fix_bug | In src/ouroboros/llm.py::generate_code, a reply that contain | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
2026-12-19 | add_test | Add unit tests for llm.py's pure text-processing helpers (_c | failed | Unparseable: tests/test_llm_text_helpers.py (line 144: invalid syntax)
2026-12-19 | add_test | Add unit tests for src/ouroboros/codebase.py's pure function | duplicate | cooldown: tests/test_codebase.py failed 3 times in the last 7 days
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-19 | add_test | Add unit tests for src/ouroboros/config_schema.py's pure val | duplicate | cooldown: tests/test_config_schema.py failed 3 times in the last 7 day
2026-12-19 | add_test | Add unit tests for src/ouroboros/memory.py's pure helper fun | reverted | Test regression detected: 0 failures before, 1 after
2026-12-19 | add_test | Add direct unit tests for retry.is_daily_quota_exhausted() i | duplicate | cooldown: tests/test_retry.py failed 3 times in the last 7 days
2026-12-19 | add_test | Add unit tests for src/ouroboros/test_runner.py pure helpers | reverted | Test regression detected: 0 failures before, 2 after
2026-12-19 | fix_bug | Fix a dead-code/unreachable bug in backends.py::CLIClient._i | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-19 | add_test | Add deterministic unit tests for test_runner.py's pure helpe | duplicate | cooldown: tests/test_test_runner_helpers.py failed 3 times in the last
2026-12-19 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-19 | add_test | Add deterministic unit tests for the pure, zero-coverage fun | reverted | Test regression detected: 0 failures before, 1 after
2026-12-19 | fix_bug | Fix `generate_code` in src/ouroboros/llm.py so a reply with  | duplicate | cooldown: src/ouroboros/llm.py::generate_code was already changed succ
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::generate_code` so that a model re | reverted | Test regression detected: 0 failures before, 2 after
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/backends.py:: | reverted | Test regression detected: 0 failures before, 1 after
2026-12-19 | fix_bug | Read github_improvement.py's analyze_issue/apply_github_fix  | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-19 | add_test | Add deterministic unit tests for test_runner.py's pure helpe | reverted | Test regression detected: 0 failures before, 3 after
2026-12-19 | fix_bug | Fix src/ouroboros/backends.py::CLIClient._invoke so that an  | duplicate | cooldown: tests/test_backends.py was already changed successfully in t
2026-12-19 | fix_bug | In src/ouroboros/backends.py, change parse_claude_output to  | duplicate | cooldown: tests/test_backends.py was already changed successfully in t
2026-12-19 | fix_bug | Fix `src/ouroboros/backends.py::_run_claude` so that when cl | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-19 | add_test | Add deterministic unit tests for test_runner.py's pure helpe | success | tests: 1673 -> 1677
2026-12-19 | fix_test | ... | reverted | New test errors detected: 0 errors before, 1 after
2026-12-19 | fix_bug | Fix load_metrics in src/ouroboros/metrics.py to quarantine c | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::generate_code` so that a model re | duplicate | cooldown: src/ouroboros/llm.py::generate_code was already changed succ
2026-12-19 | fix_bug | Make src/ouroboros/llm.py::parse_edit_blocks resilient to LL | failed | Unparseable: tests/test_llm_parsing.py (line 12: unterminated triple-quoted stri
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | duplicate | cooldown: src/ouroboros/holographic.py::bundle was already changed suc
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/memory.py pur | reverted | Test regression detected: 0 failures before, 5 after
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/holographic.p | failed | Unparseable: tests/test_holographic_pure.py (line 79: invalid syntax)
2026-12-19 | add_test | Add deterministic unit tests for storage_helper.py's pure he | failed | Unparseable: tests/test_storage_helpers.py (line 126: invalid syntax); Too many 
2026-12-19 | add_test | Add deterministic unit tests for backends.py pure helpers _m | reverted | Test regression detected: 0 failures before, 7 after
2026-12-19 | add_test | Add deterministic unit tests for holographic.py's pure math  | failed | reviewer rejected
2026-12-19 | fix_bug | Fix `src/ouroboros/backends.py::CLIClient._invoke` so that w | failed | generation failed: EditMismatch: src/ouroboros/backends.py: SEARCH block not fo
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::parse_edit_blocks` so it tolerate | failed | Unparseable: tests/test_llm_parse_fences.py (line 12: unterminated triple-quoted
2026-12-19 | fix_bug | Fix a real bug in `src/ouroboros/llm.py::parse_edit_blocks`: | duplicate | cooldown: src/ouroboros/llm.py::generate_code was already changed succ
2026-12-19 | add_test | Add a small deterministic unit test file tests/test_storage_ | reverted | Test regression detected: 0 failures before, 6 after
2026-12-19 | fix_bug | In src/ouroboros/backends.py, harden `CLIClient._invoke`'s J | duplicate | cooldown: src/ouroboros/backends.py::CLIClient failed 30 times in the 
2026-12-19 | add_test | Create tests/test_knowledge_base.py with deterministic unit  | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-19 | add_test | Add a small deterministic unit test file tests/test_storage_ | success | tests: 1677 -> 1683
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::parse_edit_blocks` so that markdo | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-19 | fix_bug | In src/ouroboros/llm.py::review_code_changes, a reviewer rep | duplicate | cooldown: tests/test_review_attribution.py was already changed success
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::parse_edit_blocks` and `_find_blo | failed | planning call failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/test_runner.p | reverted | Test regression detected: 0 failures before, 14 after
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::parse_edit_blocks` so it tolerate | failed | Refusing to overwrite tests/test_llm.py: it exists but the change was made witho
2026-12-19 | fix_bug | Fix src/ouroboros/llm.py::parse_edit_blocks (and _find_block | failed | Unparseable: tests/test_llm_parse_fences.py (line 6: unterminated triple-quoted 
2026-12-19 | add_test | Add unit tests for src/ouroboros/retry.py pure functions bac | duplicate | cooldown: tests/test_retry.py failed 3 times in the last 7 days
2026-12-19 | add_test | Add tests/test_metrics.py with deterministic unit tests cove | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-19 | fix_bug | Fix `src/ouroboros/self_modify.py::filter_untrusted_config_u | reverted | Test regression detected: 0 failures before, 19 after
2026-12-19 | add_test | Add unit tests for src/ouroboros/codebase.py pure functions  | duplicate | cooldown: tests/test_codebase.py failed 3 times in the last 7 days
2026-12-19 | fix_bug | Fix `src/ouroboros/attention.py::_parse_json_object` so it s | duplicate | cooldown: src/ouroboros/attention.py::generate_incident_post was alrea
2026-12-19 | fix_bug | In `src/ouroboros/moltbook.py::_drain_knowledge_outbox` (and | success | tests: 1683 -> 1685
2026-12-19 | add_test | Add unit tests for `src/ouroboros/llm.py::parse_json_reply`  | failed | Unparseable: tests/test_llm_parse_json_fences.py (line 18: invalid syntax)
2026-12-19 | fix_bug | Fix `src/ouroboros/backends.py::CLIClient._invoke` so that w | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-19 | add_test | Create tests/test_backends_quota_helpers.py (new file, no so | failed | planning call failed: TruncatedResponse: hit max_tokens=32000 (finish_reason=lengt
2026-12-19 | fix_bug | In src/ouroboros/llm.py::generate_code, gate applied edits o | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/storage_helpe | duplicate | cooldown: tests/test_storage_helper_trim.py was already changed succes
2026-12-19 | add_test | Add tests/test_prompts.py with unit tests for src/ouroboros/ | duplicate | cooldown: tests/test_prompts.py failed 4 times in the last 7 days
2026-12-19 | fix_bug | In `src/ouroboros/community_improvement.py::_step_implement` | duplicate | cooldown: src/ouroboros/community_improvement.py::_step_implement fail
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/config_schema | duplicate | cooldown: tests/test_config_schema.py failed 3 times in the last 7 day
2026-12-19 | fix_bug | Fix a posting path that is dead in the default configuration | duplicate | cooldown: src/ouroboros/moltbook.py::run_loop failed 5 times in the la
2026-12-19 | fix_bug | Fix `src/ouroboros/llm.py::parse_json_reply` so it tolerates | success | tests: 1685 -> 1687
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py failed 4 times in the last 7 da
2026-12-19 | add_test | Add deterministic unit tests for three pure helper functions | reverted | Test regression detected: 0 failures before, 4 after
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/memory.py::_n | success | tests: 1687 -> 1695
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/backends.py:: | success | tests: 1695 -> 1700
