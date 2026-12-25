2026-12-24 | fix_bug | Fix `src/ouroboros/attention.py::step_replies` so that `day[ | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-24 | fix_bug | Fix `src/ouroboros/memory.py` to remove references to undefi | duplicate | cooldown: src/ouroboros/memory.py::_clamp_trust was already changed su
2026-12-24 | fix_bug | Fix CLIClient._invoke in src/ouroboros/backends.py so that w | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-24 | fix_bug | Fix `src/ouroboros/llm.py::_find_block`'s `shifted` inner fu | duplicate | cooldown: src/ouroboros/llm.py::_find_block was already changed succes
2026-12-24 | fix_test | Add unit tests for CLIClient._invoke empty-output retry beha | failed | Refusing to overwrite src/ouroboros/backends.py: it exists but the change was ma
2026-12-24 | add_test | Add unit tests for pure helper functions in src/ouroboros/me | duplicate | cooldown: tests/test_memory_helpers.py failed 3 times in the last 7 da
2026-12-24 | fix_bug | Fix `src/ouroboros/attention.py::_reason(feedback)` so it co | duplicate | cooldown: src/ouroboros/attention.py::_reason failed 4 times in the la
2026-12-24 | fix_bug | Mark `CLIBackendError` as `retryable=True` in `src/ouroboros | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-24 | add_test | Add unit tests for src/ouroboros/llm.py::fit_messages_to_bud | reverted | Test regression detected: 0 failures before, 6 after
2026-12-24 | fix_bug | Fix CLIClient._invoke in src/ouroboros/backends.py so that F | success | tests: 2159 -> 2161
2026-12-24 | fix_bug | Fix CLIClient._invoke in src/ouroboros/backends.py so it ret | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-24 | add_test | Add comprehensive unit tests for `src/ouroboros/codebase.py` | failed | generation failed: EditMismatch: tests/test_codebase.py: SEARCH block not found
2026-12-24 | fix_bug | Fix src/ouroboros/moltbook.py::_shorten so that when input t | duplicate | cooldown: tests/test_moltbook_shorten.py failed 3 times in the last 7 
2026-12-24 | add_test | Add a new unit test file tests/test_codebase_get_test_files. | reverted | Test regression detected: 0 failures before, 3 after
2026-12-24 | fix_bug | Fix `src/ouroboros/backends.py::agent_generate_changes` so t | duplicate | cooldown: src/ouroboros/backends.py::agent_generate_changes was alread
2026-12-24 | refactor | Refactor `src/ouroboros/metrics.py` to utilize the centraliz | reverted | Coverage regression: dropped from 85.0% to 82.0%
2026-12-24 | add_test | Add comprehensive unit tests for `src/ouroboros/retry.py::re | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-24 | refactor | Refactor `src/ouroboros/backends.py` to use the centralized  | duplicate | cooldown: src/ouroboros/backends.py::_git was already changed successf
2026-12-24 | add_test | Add unit tests for src/ouroboros/backlog.py::organize_backlo | reverted | Test regression detected: 0 failures before, 5 after
2026-12-24 | fix_test | Add unit tests for llm.py::parse_edit_blocks and related edi | reverted | New test errors detected: 0 errors before, 1 after
2026-12-24 | add_test | Add a new unit test file tests/test_config_schema.py with de | duplicate | cooldown: src/ouroboros/config_schema.py::_closest was already changed
2026-12-24 | add_test | Add unit tests for src/ouroboros/knowledge_base.py in tests/ | duplicate | cooldown: tests/test_knowledge_base.py was already changed successfull
2026-12-24 | fix_bug | Fix src/ouroboros/moltbook.py::_shorten so that when input t | success | tests: 2176 -> 2179
2026-12-24 | add_test | Add unit tests for src/ouroboros/metrics.py in a new file te | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-24 | fix_test | Add unit tests for src/ouroboros/backends.py::CLIClient._inv | reverted | New test errors detected: 0 errors before, 3 after
2026-12-24 | fix_bug | Fix `src/ouroboros/llm.py::apply_edit_blocks` so that when a | reverted | Test regression detected: 0 failures before, 1 after
2026-12-24 | fix_bug | Fix `agent_generate_changes` in `src/ouroboros/backends.py`  | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-24 | fix_bug | Fix apply_github_fix in src/ouroboros/github_improvement.py  | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-24 | add_test | Add unit tests for `src/ouroboros/llm.py::_is_empty_completi | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-24 | investigation | Check if estimate_tokens, model_input_budget, truncate_to_to | duplicate | cooldown: tests/ was already changed successfully in the last 7 days
2026-12-24 | add_test | Add comprehensive unit tests for src/ouroboros/codebase.py i | duplicate | cooldown: tests/test_codebase.py was already changed successfully in t
2026-12-24 | add_test | Add unit tests for src/ouroboros/memory.py::CodeASTVisitor i | reverted | Test regression detected: 0 failures before, 1 after
2026-12-24 | add_test | Add unit tests for pure scheduling helpers in src/ouroboros/ | reverted | Test regression detected: 0 failures before, 7 after
2026-12-24 | fix_bug | Fix `src/ouroboros/github_improvement.py::apply_github_fix`  | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-24 | add_test | Add deterministic unit tests for MemoryStore.prune_to_snr in | duplicate | cooldown: tests/test_memory_prune_to_snr.py failed 3 times in the last
2026-12-24 | fix_test | Add a regression test for attention.py `_reason`/`_cluster_k | reverted | Test regression detected: 0 failures before, 7 after
2026-12-24 | add_test | Add unit tests for src/ouroboros/backends.py::cli_available( | duplicate | cooldown: src/ouroboros/backends.py::cli_available failed 4 times in t
2026-12-24 | add_test | Add unit tests for src/ouroboros/lifecycle.py in tests/test_ | duplicate | cooldown: tests/test_lifecycle.py failed 3 times in the last 7 days
2026-12-24 | add_test | Add unit tests for pure holographic vector operations in src | success | tests: 2179 -> 2184
2026-12-24 | add_test | Add unit tests for `organize_backlog` in src/ouroboros/backl | reverted | Test regression detected: 0 failures before, 4 after
2026-12-24 | fix_bug | Fix `src/ouroboros/attention.py::pick_focus` so that when ev | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-24 | add_test | Add unit tests for src/ouroboros/retry.py in a new file test | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-24 | refactor | Refactor src/ouroboros/wiki.py to use the centralized _atomi | success | tests: 2184 -> 2184
2026-12-24 | fix_bug | Fix `src/ouroboros/moltbook.py::_shorten` so that when text  | success | tests: 2184 -> 2185
2026-12-24 | add_test | Add unit tests for `src/ouroboros/llm.py::_is_empty_completi | reverted | Test regression detected: 0 failures before, 4 after
2026-12-24 | add_test | Add unit tests for four pure helper functions in src/ourobor | duplicate | cooldown: src/ouroboros/memory.py::_clamp_trust was already changed su
2026-12-24 | add_test | Add unit tests for src/ouroboros/knowledge_base.py::entry_fi | duplicate | cooldown: tests/test_knowledge_base.py was already changed successfull
2026-12-24 | add_test | Add unit tests for src/ouroboros/config_schema.py pure valid | duplicate | cooldown: src/ouroboros/config_schema.py::coerce_suggestion was alread
2026-12-24 | fix_bug | Fix CLIClient._invoke in src/ouroboros/backends.py so that w | duplicate | cooldown: tests/test_backends_invoke_missing_binary.py was already cha
2026-12-24 | fix_bug | Fix src/ouroboros/backends.py::_run_agy so the temporary agy | success | tests: 2208 -> 2210
2026-12-24 | add_test | Add unit tests for src/ouroboros/prompts.py, a module with z | duplicate | cooldown: tests/test_prompts.py was already changed successfully in th
2026-12-24 | fix_bug | Fix `src/ouroboros/llm.py::apply_edit_blocks` so that when a | success | tests: 2210 -> 2213
2026-12-24 | fix_bug | Fix `src/ouroboros/attention.py::pick_focus` so that when ev | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
2026-12-24 | fix_bug | Improve `src/ouroboros/llm.py::parse_json_reply` to robustly | reverted | Test regression detected: 0 failures before, 3 after
2026-12-24 | fix_bug | Fix `step_replies` in src/ouroboros/attention.py so `day["re | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-24 | add_test | Add unit tests for src/ouroboros/codebase.py in a new file t | duplicate | cooldown: tests/test_codebase.py was already changed successfully in t
2026-12-24 | fix_bug | Fix `src/ouroboros/github_improvement.py::apply_github_fix`  | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-24 | fix_bug | Fix `src/ouroboros/github_improvement.py::apply_github_fix`  | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-24 | fix_bug | Fix `src/ouroboros/github_improvement.py::apply_github_fix`  | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-24 | add_test | Add a new test file tests/test_metrics.py with deterministic | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-24 | fix_test | Add unit tests for `src/ouroboros/llm.py::truncate_to_tokens | reverted | Test regression detected: 0 failures before, 3 after
2026-12-24 | fix_bug | Fix `src/ouroboros/memory.py::MemoryStore.index_code` so tha | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
2026-12-24 | add_test | Add unit tests for src/ouroboros/lifecycle.py to verify that | duplicate | cooldown: src/ouroboros/lifecycle.py::request_shutdown was already cha
2026-12-24 | fix_bug | Fix `src/ouroboros/backends.py::_run_claude` so the temporar | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-24 | fix_bug | Fix `src/ouroboros/llm.py::parse_json_reply` so that when a  | success | tests: 2213 -> 2218
2026-12-24 | fix_bug | Fix `retry.backoff_delay` so it raises `ValueError` for non- | duplicate | cooldown: src/ouroboros/retry.py::backoff_delay was already changed su
2026-12-24 | fix_bug | Fix identify_improvements in src/ouroboros/llm.py so it uses | success | tests: 2218 -> 2219
2026-12-24 | add_test | Add deterministic unit tests for the pure edit-block helpers | failed | generation failed: EditMismatch: src/target.py: SEARCH block not found: 'incomp
2026-12-24 | fix_bug | Fix `src/ouroboros/attention.py::_parse_json_object` so that | success | tests: 2222 -> 2223
2026-12-24 | fix_bug | Fix `src/ouroboros/llm.py::apply_edit_blocks` so that when a | duplicate | cooldown: tests/test_apply_edit_blocks_error.py was already changed su
2026-12-24 | fix_bug | Fix `src/ouroboros/backends.py::_run_agy` so the temporary a | duplicate | cooldown: src/ouroboros/backends.py::_invoke was already changed succe
2026-12-24 | add_test | Add deterministic unit tests for src/ouroboros/retry.py retr | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-24 | fix_bug | Fix `src/ouroboros/backlog.py::organize_backlog` so it uses  | duplicate | cooldown: src/ouroboros/llm.py::parse_json_reply was already changed s
2026-12-24 | fix_bug | Fix src/ouroboros/test_runner.py::_tree_key so it returns No | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-24 | fix_bug | Fix `src/ouroboros/attention.py::pick_focus` so that when ev | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
2026-12-25 | fix_bug | Fix `src/ouroboros/llm.py::truncate_to_tokens` so that when  | duplicate | cooldown: src/ouroboros/llm.py::model_input_budget was already changed
2026-12-25 | add_test | Add deterministic unit tests for src/ouroboros/knowledge_bas | duplicate | cooldown: tests/test_knowledge_base.py was already changed successfull
2026-12-25 | fix_bug | Fix `src/ouroboros/community_improvement.py::_step_analyze`  | duplicate | cooldown: src/ouroboros/community_improvement.py::_step_analyze was al
2026-12-25 | fix_bug | Fix `src/ouroboros/moltbook.py::_shorten` so text whose leng | reverted | Test regression detected: 0 failures before, 4 after
2026-12-25 | fix_bug | Fix `src/ouroboros/holographic.py::snr_estimate` so it no lo | reverted | Test regression detected: 0 failures before, 4 after
2026-12-25 | fix_bug | Fix `src/ouroboros/test_runner.py::_tree_key` so it hashes t | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | add_test | Add unit tests for src/ouroboros/metrics.py pure policy-metr | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-25 | fix_bug | Fix `src/ouroboros/backlog.py::organize_backlog` so it uses  | duplicate | cooldown: src/ouroboros/llm.py::parse_json_reply was already changed s
2026-12-25 | fix_bug | Fix `src/ouroboros/backlog.py::organize_backlog` so it uses  | duplicate | cooldown: src/ouroboros/backlog.py::organize_backlog failed 3 times in
2026-12-25 | refactor | Unify the duplicated `load_json_file` implementations in `sr | duplicate | cooldown: src/ouroboros/storage_helper.py::load_json_file failed 4 tim
2026-12-25 | fix_bug | Fix `src/ouroboros/llm.py::review_code_changes` so that when | duplicate | cooldown: src/ouroboros/llm.py::parse_json_reply was already changed s
2026-12-25 | fix_bug | Fix identify_improvements in src/ouroboros/llm.py so it uses | duplicate | already completed: Fix identify_improvements in src/ouroboros/llm.py s
2026-12-25 | fix_bug | Increase EMPTY_REPLY_ATTEMPTS to 3 in src/ouroboros/llm.py s | reverted | Test regression detected: 0 failures before, 1 after
2026-12-25 | fix_bug | Fix `src/ouroboros/llm.py::review_code_changes` so that when | duplicate | cooldown: src/ouroboros/llm.py::create_completion was already changed 
2026-12-25 | fix_bug | Replace the direct json.loads(...) calls on model replies in | duplicate | cooldown: src/ouroboros/llm.py::parse_json_reply was already changed s
2026-12-25 | fix_bug | Replace the bare `except:` clause at src/ouroboros/test_runn | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | add_test | Add deterministic unit tests for the pure module-level helpe | reverted | Test regression detected: 0 failures before, 7 after
2026-12-25 | fix_bug | Fix `src/ouroboros/github_improvement.py::apply_github_fix`  | duplicate | cooldown: tests/test_github_improvement.py failed 7 times in the last 
2026-12-25 | add_test | Add deterministic unit tests for src/ouroboros/retry.py (bac | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-25 | add_test | Add deterministic unit tests for the pure edit-block helpers | success | tests: 2225 -> 2242
2026-12-25 | fix_bug | Fix `cross_post_bluesky` in `src/ouroboros/attention.py` so  | success | tests: 2242 -> 2243
2026-12-25 | fix_bug | Fix bare except: at src/ouroboros/test_runner.py:512 that sw | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | fix_bug | Fix `parse_edit_blocks` in `src/ouroboros/llm.py` so that it | duplicate | cooldown: src/ouroboros/llm.py::apply_edit_blocks was already changed 
2026-12-25 | fix_bug | Fix `src/ouroboros/wiki.py::_write_page` to ensure the wiki  | reverted | Unproven fix: the new tests already pass without the fix, so the bug was never s
2026-12-25 | refactor | Standardize path resolution in `src/ouroboros/evaluation.py` | failed | out of scope: targets forbidden file(s): src/ouroboros/evaluation.py
