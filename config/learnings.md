2026-12-18 | fix_bug | Fix temp log file leak in `_run_agy` in src/ouroboros/backen | duplicate | cooldown: src/ouroboros/backends.py::_run_agy failed 3 times in the la
2026-12-18 | fix_test | Fix tests/test_knowledge_base.py::TestKnowledgeBase::test_ap | failed | Refusing to overwrite tests/test_knowledge_base.py: it exists but the change was
2026-12-18 | fix_bug | Fix temporary log file leak in `_run_agy` (src/ouroboros/bac | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-18 | fix_bug | In `parse_edit_blocks` (src/ouroboros/llm.py), a SEARCH/REPL | duplicate | cooldown: src/ouroboros/llm.py::parse_edit_blocks was already changed 
2026-12-18 | fix_bug | Fix brittle pytest output parsing in _parse_pytest_output: t | duplicate | cooldown: src/ouroboros/test_runner.py::cluster_failures_by_root_cause
2026-12-18 | add_test | Add unit tests for the pure helper functions in src/ouroboro | failed | generation failed: EditMismatch: tests/test_test_runner_helpers.py: empty SEARC
2026-12-18 | add_test | Add unit tests for the pure prompt-sizing and JSON helpers i | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-18 | fix_bug | In chat_completion (src/ouroboros/llm.py), when the model re | duplicate | cooldown: tests/test_llm.py failed 3 times in the last 7 days
2026-12-18 | add_test | Create tests/test_issue_scouting.py with focused unit tests  | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-18 | fix_bug | In `chat_completion` (src/ouroboros/llm.py, ~line 513), a tr | duplicate | cooldown: src/ouroboros/llm.py::chat_completion was already changed su
2026-12-18 | fix_bug | In `chat_completion` (src/ouroboros/llm.py ~line 513), when  | duplicate | cooldown: src/ouroboros/llm.py::chat_completion was already changed su
2026-12-18 | fix_bug | In `parse_claude_output` (src/ouroboros/backends.py), a CLI  | duplicate | cooldown: src/ouroboros/backends.py::parse_claude_output was already c
2026-12-18 | fix_bug | Fix `review_code_changes` in src/ouroboros/llm.py so it surv | duplicate | cooldown: src/ouroboros/llm.py::chat_completion was already changed su
2026-12-18 | fix_bug | Raise the reviewer's completion cap in `review_code_changes` | duplicate | cooldown: src/ouroboros/llm.py::chat_completion was already changed su
2026-12-18 | fix_bug | Raise the reviewer's completion cap in `review_code_changes` | duplicate | cooldown: src/ouroboros/llm.py::chat_completion was already changed su
2026-12-18 | fix_bug | Fix `_normalize_file_path` in src/ouroboros/test_runner.py:  | duplicate | cooldown: src/ouroboros/test_runner.py::FailureDetail failed 3 times i
2026-12-18 | add_test | Add unit tests for src/ouroboros/metrics.py pure persistence | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-18 | add_test | Retry of the mechanically-failed 'test_runner triage helpers | duplicate | cooldown: src/ouroboros/test_runner.py::FailureDetail failed 3 times i
2026-12-18 | add_test | Create a NEW file tests/test_storage_helper.py with determin | duplicate | cooldown: src/ouroboros/storage_helper.py::trim_json_list failed 3 tim
2026-12-18 | fix_bug | In `_Completions.create` (src/ouroboros/backends.py) the CLI | duplicate | cooldown: src/ouroboros/backends.py::CLIClient failed 29 times in the 
2026-12-18 | fix_bug | placeholder | reverted | Unproven fix: a fix_bug change must add or change a test that fails without the 
2026-12-18 | fix_bug | Fix retry gap: `bluesky.py`'s `_xrpc` calls `moltbook._urlop | duplicate | cooldown: src/ouroboros/retry.py::retry_with_backoff failed 22 times i
2026-12-18 | add_test | Extend tests/test_bluesky.py with the first direct unit test | failed | generation failed: InternalServerError: Error code: 502 - {'error': {'message':
2026-12-18 | add_test | Extend the existing tests/test_bluesky.py (read it first; it | failed | generation failed: EditMismatch: tests/test_bluesky.py: SEARCH block not found:
2026-12-18 | add_test | Add unit tests for the pure helper functions in src/ouroboro | reverted | Test regression detected: 0 failures before, 30 after
2026-12-18 | fix_bug | Fix the temp-log-file leak in `_run_agy` (src/ouroboros/back | duplicate | cooldown: src/ouroboros/backends.py::_run_agy failed 3 times in the la
2026-12-18 | fix_bug | In `review_code_changes` (src/ouroboros/llm.py), the reviewe | duplicate | cooldown: src/ouroboros/llm.py::review_code_changes was already change
2026-12-18 | investigation_needed | placeholder | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-18 | fix_bug | Fix `is_retryable` in src/ouroboros/retry.py to treat bare ` | duplicate | cooldown: tests/test_retry.py failed 3 times in the last 7 days
2026-12-18 | fix_bug | In `src/ouroboros/improvement.py::validate_improvement` the  | failed | out of scope: targets forbidden file(s): src/ouroboros/improvement.py
2026-12-18 | add_test | Create tests/test_issue_scouting.py with three unit tests fo | duplicate | cooldown: tests/test_issue_scouting.py failed 3 times in the last 7 da
2026-12-18 | add_test | Create the NEW file tests/test_llm_sizing_helpers.py with de | duplicate | cooldown: src/ouroboros/llm.py::estimate_tokens failed 8 times in the 
2026-12-18 | add_test | Add unit tests for `_fts5_match_query(text, *, match_all=Tru | failed | Unparseable: src/ouroboros/memory.py (line 1: invalid syntax)
2026-12-18 | add_feature | Add a backlog page to the operator wiki so the pending impro | reverted | Test regression detected: 0 failures before, 1 after
2026-12-18 | add_test | Add unit tests for src/ouroboros/issue_scouting.py's pure he | reverted | Test regression detected: 0 failures before, 5 after
2026-12-18 | add_test | Create tests/test_codebase.py with unit tests for the pure h | duplicate | cooldown: tests/test_codebase.py failed 3 times in the last 7 days
2026-12-18 | add_test | Extend the existing tests/test_backlog.py (read it first; ne | success | tests: 1661 -> 1671
2026-12-18 | add_test | Add unit tests for the pure helpers in src/ouroboros/metrics | duplicate | cooldown: tests/test_metrics.py was already changed successfully in th
2026-12-18 | add_test | Add unit tests for the pure helper modules src/ouroboros/lif | duplicate | cooldown: tests/test_lifecycle.py was already changed successfully in 
2026-12-18 | add_test | Create tests/test_config_schema.py with deterministic unit t | duplicate | cooldown: src/ouroboros/config_schema.py::parse_value failed 3 times i
2026-12-18 | add_test | Add unit tests for the pure helper functions in src/ouroboro | duplicate | cooldown: src/ouroboros/storage_helper.py::trim_list failed 3 times in
2026-12-18 | fix_bug | In src/ouroboros/llm.py, the completion path (`create_comple | duplicate | cooldown: src/ouroboros/llm.py::_create_completion_once failed 3 times
2026-12-18 | fix_bug | ... | duplicate | cooldown: tests/test_bluesky.py failed 3 times in the last 7 days
2026-12-18 | add_test | placeholder | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-18 | fix_test | The backlog references a failing test tests/test_github_impr | failed | out of scope: targets forbidden file(s): src/ouroboros/github_improvement.
2026-12-18 | add_test | Add unit tests for src/ouroboros/prompts.py which currently  | duplicate | cooldown: tests/test_prompts.py failed 4 times in the last 7 days
2026-12-18 | fix_bug | In src/ouroboros/moltbook.py::run_loop, `_comment_codebase_c | reverted | Test regression detected: 0 failures before, 1 after
2026-12-18 | fix_bug | In src/ouroboros/attention.py::step_post, the dry-run path p | failed | generation failed: EditMismatch: tests/test_attention.py: SEARCH block not foun
2026-12-18 | fix_bug | In src/ouroboros/backends.py, move the `except subprocess.Ti | duplicate | cooldown: src/ouroboros/backends.py::CLIBackendError was already chang
2026-12-18 | fix_bug | In src/ouroboros/attention.py::step_post, a dry run permanen | duplicate | cooldown: src/ouroboros/attention.py::publish failed 3 times in the la
2026-12-18 | fix_bug | In src/ouroboros/test_runner.py::_parse_pytest_output (the b | duplicate | cooldown: tests/test_test_runner.py failed 3 times in the last 7 days
2026-12-18 | add_test | Add unit tests for the pure HRR math functions in src/ourobo | duplicate | cooldown: tests/test_holographic.py was already changed successfully i
2026-12-18 | fix_bug | In src/ouroboros/attention.py::pick_focus, a focus whose key | duplicate | cooldown: tests/test_attention.py failed 4 times in the last 7 days
2026-12-18 | fix_bug | ... | failed | generation failed: EmptyChanges: reply had no SEARCH/REPLACE blocks
2026-12-19 | fix_bug | Move the `if cfg.dry_run:` early return in src/ouroboros/att | success | tests: 1671 -> 1672
2026-12-19 | add_test | Add deterministic unit tests for src/ouroboros/issue_scoutin | failed | generation failed: EditMismatch: src/ouroboros/issue_scouting.py: empty SEARCH 
2026-12-19 | add_test | Add unit tests for src/ouroboros/issue_scouting.py's pure he | reverted | Test regression detected: 0 failures before, 6 after
2026-12-19 | add_test | placeholder | success | tests: 1672 -> 1673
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
