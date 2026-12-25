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
2026-12-25 | fix_bug | Fix `src/ouroboros/moltbook.py::_shorten` so that text whose | duplicate | cooldown: src/ouroboros/moltbook.py::_shorten was already changed succ
2026-12-25 | add_test | Add unit tests for `src/ouroboros/codebase.py::extract_code_ | success | tests: 2243 -> 2246
2026-12-25 | add_test | Add unit tests for src/ouroboros/metrics.py pure helpers — l | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-25 | fix_bug | Remove the strict `ValueError` in `src/ouroboros/holographic | reverted | Test regression detected: 0 failures before, 4 after
2026-12-25 | fix_bug | Fix `step_replies` in `src/ouroboros/attention.py` so that w | duplicate | cooldown: src/ouroboros/attention.py::step_replies was already changed
2026-12-25 | add_test | Add deterministic unit tests for src/ouroboros/lifecycle.py  | duplicate | cooldown: src/ouroboros/lifecycle.py::is_shutting_down was already cha
2026-12-25 | add_test | Add deterministic unit tests for the pure config-schema help | duplicate | cooldown: tests/test_config_schema.py was already changed successfully
2026-12-25 | fix_bug | Fix the bare `except:` at src/ouroboros/test_runner.py:512 i | duplicate | cooldown: src/ouroboros/test_runner.py::run_tests failed 3 times in th
2026-12-25 | add_test | Add unit tests for `src/ouroboros/backlog.py::_normalize_tex | success | tests: 2246 -> 2261
2026-12-25 | refactor | Extract the string truncation helper `_shorten` from `src/ou | duplicate | cooldown: src/ouroboros/moltbook.py::_shorten was already changed succ
2026-12-25 | fix_bug | Increase `EMPTY_REPLY_ATTEMPTS` from 2 to 3 in `src/ouroboro | reverted | Test regression detected: 0 failures before, 2 after
2026-12-25 | add_test | Add unit tests for src/ouroboros/storage_helper.py's core I/ | reverted | Test regression detected: 0 failures before, 16 after
2026-12-25 | add_test | Add unit tests for src/ouroboros/llm.py::_find_block and _dr | reverted | Test regression detected: 0 failures before, 8 after
2026-12-25 | fix_bug | Fix the bare `except:` block in `src/ouroboros/test_runner.p | duplicate | cooldown: src/ouroboros/test_runner.py::run_tests failed 3 times in th
2026-12-25 | add_test | Add comprehensive unit tests for `src/ouroboros/knowledge_ba | duplicate | cooldown: tests/test_knowledge_base.py was already changed successfull
2026-12-25 | add_test | Add comprehensive unit tests for `src/ouroboros/llm.py::pars | reverted | Test regression detected: 0 failures before, 5 after
2026-12-25 | add_test | Add a unit test in tests/test_attention.py that verifies `_a | success | tests: 2261 -> 2262
2026-12-25 | add_test | Add unit tests for `src/ouroboros/llm.py::fit_messages_to_bu | reverted | Test regression detected: 0 failures before, 5 after
2026-12-25 | add_test | Add unit tests for src/ouroboros/retry.py covering is_retrya | duplicate | cooldown: tests/test_retry.py failed 4 times in the last 7 days
2026-12-25 | refactor | Standardize path resolution in `src/ouroboros/wiki.py` by re | success | tests: 2262 -> 2263
2026-12-25 | fix_bug | Fix a retry-logic bug in src/ouroboros/backends.py CLIClient | duplicate | cooldown: tests/test_backends_invoke_empty_retry.py failed 3 times in 
2026-12-25 | fix_bug | Fix `apply_github_fix` in `src/ouroboros/github_improvement. | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-25 | add_test | Add unit tests for `src/ouroboros/holographic.py::similarity | duplicate | cooldown: src/ouroboros/holographic.py::bind was already changed succe
2026-12-25 | add_test | Add unit tests for src/ouroboros/issue_scouting.py pure help | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-25 | fix_bug | Fix `_run_agy` in `src/ouroboros/backends.py` so that when a | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-25 | add_test | Add unit tests for src/ouroboros/metrics.py covering _metric | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-25 | add_test | Add unit tests for `src/ouroboros/codebase.py::list_source_f | reverted | Test regression detected: 0 failures before, 3 after
2026-12-25 | add_test | Add unit tests for src/ouroboros/lifecycle.py covering the s | duplicate | cooldown: src/ouroboros/lifecycle.py::is_shutting_down was already cha
2026-12-25 | add_test | Add unit tests for src/ouroboros/config_schema.py pure valid | duplicate | cooldown: src/ouroboros/config_schema.py::_closest was already changed
2026-12-25 | fix_bug | Fix the bare `except:` clause at src/ouroboros/test_runner.p | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | fix_bug | Modify `snr_estimate` in `src/ouroboros/holographic.py` to l | duplicate | cooldown: src/ouroboros/holographic.py::snr_estimate was already chang
2026-12-25 | fix_bug | Fix `moltbook.py::_shorten` so text whose length is exactly  | duplicate | cooldown: src/ouroboros/moltbook.py::_shorten was already changed succ
2026-12-25 | refactor | Refactor `src/ouroboros/improvement_runner.py` to use `stora | duplicate | cooldown: tests/test_improvement_runner.py failed 3 times in the last 
2026-12-25 | fix_bug | Replace the bare `except:` clause at src/ouroboros/test_runn | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | fix_bug | Fix the bare `except:` clause at src/ouroboros/test_runner.p | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | add_test | Add unit tests for src/ouroboros/memory.py pure helpers _cla | success | tests: 2263 -> 2287
2026-12-25 | fix_bug | Increase EMPTY_REPLY_ATTEMPTS in src/ouroboros/llm.py so emp | reverted | Test regression detected: 0 failures before, 2 after
2026-12-25 | fix_bug | Fix `_ask` in src/ouroboros/attention.py so that when `llm.c | duplicate | cooldown: src/ouroboros/attention.py::_parse_json_object was already c
2026-12-25 | fix_bug | Add a confidence gate to `apply_github_fix` in `src/ouroboro | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-25 | add_test | Add comprehensive unit tests in a new `tests/test_memory_ast | failed | Unparseable: tests/test_memory_ast.py (line 139: invalid syntax)
2026-12-25 | add_test | Add `tests/test_cli.py` to verify the `src/ouroboros/cli.py: | duplicate | cooldown: src/ouroboros/cli.py::build_parser was already changed succe
2026-12-25 | fix_bug | Fix `src/ouroboros/llm.py::create_completion` so that when ` | duplicate | cooldown: src/ouroboros/llm.py::create_completion was already changed 
2026-12-25 | add_test | Add unit tests for `src/ouroboros/retry.py` in `tests/test_r | duplicate | cooldown: src/ouroboros/retry.py::backoff_delay was already changed su
2026-12-25 | add_test | Add unit tests in tests/test_policies.py for src/ouroboros/p | success | tests: 2287 -> 2302
2026-12-25 | add_test | Add unit tests in tests/test_knowledge_base.py for the deter | duplicate | cooldown: tests/test_knowledge_base.py was already changed successfull
2026-12-25 | fix_bug | Modify src/ouroboros/holographic.py::snr_estimate to return  | duplicate | cooldown: tests/test_snr_estimate.py was already changed successfully 
2026-12-25 | add_test | Add unit tests for src/ouroboros/backends.py::_build_agent_p | duplicate | cooldown: tests/test_backends_agent_prompt.py failed 3 times in the la
2026-12-25 | fix_bug | Fix `parse_codex_output` in `src/ouroboros/backends.py` so t | failed | generation failed: EditMismatch: tests/test_backends.py: SEARCH block not found
2026-12-25 | fix_test | Add unit tests for `src/ouroboros/backlog.py` conflict-resol | reverted | New test errors detected: 0 errors before, 1 after
2026-12-25 | add_test | Add unit tests for src/ouroboros/llm.py::_is_empty_completio | reverted | New test errors detected: 0 errors before, 1 after
2026-12-25 | fix_bug | Fix run_issue_scouting_cycle in src/ouroboros/issue_scouting | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-25 | fix_bug | Implement confidence threshold checking in `src/ouroboros/gi | duplicate | cooldown: tests/test_github_improvement.py failed 6 times in the last 
2026-12-25 | fix_bug | Fix `parse_codex_output` in `src/ouroboros/backends.py` so t | failed | generation failed: EditMismatch: tests/test_backends.py: SEARCH block not found
2026-12-25 | add_test | Add unit tests for src/ouroboros/metrics.py pure helpers _fi | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-25 | refactor | Refactor src/ouroboros/metrics.py to use the centralized loa | failed | no code generated
2026-12-25 | fix_bug | Fix `_load_feed_context_state` in `src/ouroboros/improvement | reverted | Test regression detected: 0 failures before, 1 after
2026-12-25 | fix_bug | Fix `src/ouroboros/moltbook.py::_shorten` so that text whose | duplicate | cooldown: src/ouroboros/moltbook.py::_shorten was already changed succ
2026-12-25 | fix_bug | Read tests/test_github_improvement.py::test_apply_github_fix | duplicate | cooldown: tests/test_github_improvement.py failed 6 times in the last 
2026-12-25 | add_test | Add unit tests in tests/test_prompts.py for src/ouroboros/pr | duplicate | cooldown: tests/test_prompts.py was already changed successfully in th
2026-12-25 | add_test | Add unit tests in tests/test_model_defaults.py for src/ourob | failed | Unparseable: tests/test_model_defaults.py (line 14: invalid syntax)
2026-12-25 | fix_bug | Fix `moltbook.py::_shorten` so text whose length equals the  | duplicate | cooldown: src/ouroboros/moltbook.py::_shorten was already changed succ
2026-12-25 | fix_bug | Fix `apply_github_fix` in `src/ouroboros/github_improvement. | duplicate | cooldown: src/ouroboros/github_improvement.py::apply_github_fix failed
2026-12-25 | fix_bug | Fix `migration_done` in `src/ouroboros/storage.py` so it ret | failed | reviewer rejected
2026-12-25 | add_test | Add unit tests in a new file `tests/test_llm_empty.py` for ` | duplicate | cooldown: src/ouroboros/llm.py::_is_empty_completion failed 3 times in
2026-12-25 | add_test | Add unit tests for src/ouroboros/holographic.py::snr_estimat | duplicate | cooldown: tests/test_holographic_snr.py failed 3 times in the last 7 d
2026-12-25 | add_test | Add unit tests for src/ouroboros/improvement_runner.py pure  | reverted | Test regression detected: 0 failures before, 10 after
2026-12-25 | add_test | Add unit tests for src/ouroboros/knowledge_base.py pure func | duplicate | cooldown: tests/test_knowledge_base.py was already changed successfull
2026-12-25 | add_test | Add unit tests for src/ouroboros/lifecycle.py (shutdown flag | duplicate | cooldown: tests/test_lifecycle.py failed 3 times in the last 7 days
2026-12-25 | add_test | Add comprehensive unit tests for `src/ouroboros/llm.py::_is_ | reverted | Test regression detected: 0 failures before, 10 after
2026-12-25 | fix_bug | Add regression test 'test_apply_github_fix_fails_on_low_conf | duplicate | cooldown: tests/test_github_improvement.py failed 6 times in the last 
2026-12-25 | fix_bug | Fix `load_kb` in `src/ouroboros/knowledge_base.py` so it imp | duplicate | cooldown: src/ouroboros/knowledge_base.py::load_kb was already changed
2026-12-25 | fix_bug | Fix _complete in src/ouroboros/llm.py so that when the LLM r | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
2026-12-25 | fix_bug | Modify src/ouroboros/llm.py::_complete to retry once on empt | reverted | Unproven fix: the change touched only tests, so it fixed nothing (that is add_te
