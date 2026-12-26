"""The backlog has to close its own items.

`mark_done` and `mark_failed` had zero production callers. An item was injected
into the identify prompt as HIGH-PRIORITY and then never resolved, so the same
head came back every cycle forever. That is why "code-aware indexing in
MemoryStore" was implemented on 2026-06-27 and again on 2026-08-22 -- the second
cycle re-implemented an existing method and moved the test count 966 -> 966.
"""

import pytest

from ouroboros import backlog, improvement


class _Task:
    def __init__(self, description):
        self.description = description
        self.task_id = "t1"
        self.task_type = "fix_bug"


class _Result:
    def __init__(self, status):
        self.status = status
        self.details = ""
        self.changes = []


@pytest.fixture
def repo(tmp_path):
    return tmp_path


# ------------------------------------------------------------ content_overlap

class TestContentOverlap:
    def test_identical_descriptions_score_one(self):
        d = "Fix summary line parsing in _parse_pytest_output"
        assert backlog.content_overlap(d, d) == 1.0

    def test_a_restatement_clears_the_threshold(self):
        """The real duplicate shape: same work, reworded."""
        assert backlog.content_overlap(
            "Fix summary line parsing in _parse_pytest_output",
            "Fix the summary line parsing in _parse_pytest_output within test_runner",
        ) >= 0.8

    def test_neighbouring_work_does_not(self):
        """The false-positive that would silently drop real work."""
        assert backlog.content_overlap(
            "Add unit tests for memory module",
            "Add unit tests for backlog module",
        ) < 0.8

    def test_unrelated_work_scores_zero(self):
        assert backlog.content_overlap(
            "Fix parsing in _parse_pytest_output",
            "Add stopword filtering to encode_text",
        ) == 0.0

    def test_empty_input_is_not_a_match(self):
        assert backlog.content_overlap("", "anything at all") == 0.0

    def test_filler_words_alone_do_not_match(self):
        assert backlog.content_overlap("the and to of", "the and to of") == 0.0


# --------------------------------------------------------------- TestItemCoverage

class TestItemCoverage:
    def test_empty_item_string_returns_zero(self):
        """Coverage for an empty item description should be 0.0."""
        assert backlog.item_coverage("", "some task description") == 0.0

    def test_empty_task_string_returns_zero(self):
        """Coverage for a non-empty item but empty task should be 0.0."""
        assert backlog.item_coverage("some item description", "") == 0.0

    def test_no_overlapping_content_words_returns_zero(self):
        """If the item words and task words have no intersection, coverage is 0.0."""
        # Using words that are unlikely to overlap in a typical task.
        item = "xyz abc def"
        task = "foo bar baz"
        assert backlog.item_coverage(item, task) == 0.0

    def test_full_coverage_all_item_words_appear_in_task(self):
        """If every word from the item appears in the task (ignoring stopwords),
        coverage should be 1.0."""
        item = "fix summary line parsing"
        task = "Fix the summary line parsing in _parse_pytest_output"
        assert backlog.item_coverage(item, task) == 1.0

    # Additional edge case: item words are all stopwords (should behave like empty item)
    def test_item_consists_only_of_stopwords_returns_zero(self):
        item = "the and to of in"
        task = "fix this issue"
        assert backlog.item_coverage(item, task) == 0.0

    # Edge case: task consists only of stopwords (should result in zero coverage if item has content words)
    def test_task_consists_only_of_stopwords_returns_zero(self):
        item = "fix bug"
        task = "the and to of"
        assert backlog.item_coverage(item, task) == 0.0

    # Edge case: item is empty, task is empty
    def test_both_item_and_task_empty(self):
        assert backlog.item_coverage("", "") == 0.0

    # Edge case: item is whitespace only
    def test_item_whitespace_only(self):
        assert backlog.item_coverage("   ", "some task") == 0.0

    # Edge case: task is whitespace only
    def test_task_whitespace_only(self):
        assert backlog.item_coverage("some item", "   ") == 0.0


# --------------------------------------------------------------- the epilogue

class TestFinalizeBacklog:
    def _ctx(self, repo, item, task_desc, status):
        return {"repo_root": repo, "backlog_item": item,
                "task": _Task(task_desc), "result": _Result(status)}

    def test_success_marks_the_item_done(self, repo):
        item = backlog.add_item(repo, "fix_bug", "Fix parsing in _parse_pytest_output", priority=9)
        improvement._finalize_backlog(
            self._ctx(repo, item, "Fix parsing in _parse_pytest_output", "success"))
        assert backlog.load_backlog(repo)[0]["status"] == "done"

    def test_failure_counts_an_attempt(self, repo):
        item = backlog.add_item(repo, "fix_bug", "Fix parsing in _parse_pytest_output", priority=9)
        improvement._finalize_backlog(
            self._ctx(repo, item, "Fix parsing in _parse_pytest_output", "failed"))
        stored = backlog.load_backlog(repo)[0]
        assert stored["attempts"] == 1
        assert stored["status"] == "pending", "one failure is not abandonment"

    def test_three_failures_abandon_it(self, repo):
        item = backlog.add_item(repo, "fix_bug", "Fix parsing in _parse_pytest_output", priority=9)
        for _ in range(3):
            improvement._finalize_backlog(
                self._ctx(repo, item, "Fix parsing in _parse_pytest_output", "failed"))
        stored = backlog.load_backlog(repo)[0]
        assert stored["attempts"] == 3
        assert stored["status"] == "abandoned"
        assert backlog.get_pending(repo) == [], "an abandoned item stops being offered"

    @pytest.mark.parametrize("status", ["skipped", "pending"])
    def test_a_non_attempt_does_not_count_as_one(self, repo, status):
        """`skipped` is a dry run; `pending` is the default still in place when an
        exception escapes after the result exists. Neither is an attempt.

        Counting them meant three dry-run preflights -- or three cycles during a
        backend outage -- would abandon a live item without anyone touching it.
        """
        item = backlog.add_item(repo, "fix_bug", "Fix parsing in _parse_pytest_output", priority=9)
        for _ in range(3):
            improvement._finalize_backlog(
                self._ctx(repo, item, "Fix parsing in _parse_pytest_output", status))
        stored = backlog.load_backlog(repo)[0]
        assert stored["attempts"] == 0, f"{status} must not count as an attempt"
        assert stored["status"] == "pending"
        assert backlog.get_pending(repo), "the item must still be offered"

    def test_a_cycle_that_did_something_else_resolves_nothing(self, repo):
        """The failure mode worth protecting against. Marking the wrong item
        done silently drops real work off the agenda."""
        item = backlog.add_item(repo, "fix_bug", "Fix parsing in _parse_pytest_output", priority=9)
        improvement._finalize_backlog(
            self._ctx(repo, item, "Add stopword filtering to encode_text", "success"))
        stored = backlog.load_backlog(repo)[0]
        assert stored["status"] == "pending"
        assert stored["attempts"] == 0

    def test_no_item_offered_is_a_no_op(self, repo):
        backlog.add_item(repo, "fix_bug", "Something else", priority=9)
        improvement._finalize_backlog(
            {"repo_root": repo, "task": _Task("x"), "result": _Result("success")})
        assert backlog.load_backlog(repo)[0]["status"] == "pending"

    def test_a_skipped_cycle_is_a_no_op(self, repo):
        item = backlog.add_item(repo, "fix_bug", "Fix parsing", priority=9)
        improvement._finalize_backlog({"repo_root": repo, "backlog_item": item})
        assert backlog.load_backlog(repo)[0]["status"] == "pending"

    def test_it_never_raises(self, repo):
        """Runs from a `finally`; a bookkeeping failure must not crash a cycle."""
        improvement._finalize_backlog(
            {"repo_root": repo, "backlog_item": {"id": None, "description": "x"},
             "task": _Task("x"), "result": _Result("success")})


class TestFailingTestItems:
    """Items the agent files for its own failing tests are mostly boilerplate, so
    no proposal ever overlapped one enough to count: 34 items, 0 attempts."""

    ITEM = ("Decide and act on a failing test the agent wrote: tests/test_memory_helpers.py::TestTokenize::"
            "test_strips_punctuation[a-b] fails with 'assert 1 == 2'. Read the code under test and its docstring. "
            "If the code is wrong, recreate this test and fix the code.")

    def _finish(self, repo, description, status, target_files=()):
        item = backlog.add_item(repo, "fix_bug", self.ITEM, priority=8)
        task = _Task(description)
        task.target_files = list(target_files)
        improvement._finalize_backlog(
            {"repo_root": repo, "backlog_item": item, "task": task, "result": _Result(status)})
        return backlog.load_backlog(repo)[0]

    def test_a_task_naming_the_test_takes_the_item(self, repo):
        words = "Fix `_tokenize` so test_strips_punctuation passes"
        assert self._finish(repo, words, "reverted")["attempts"] == 1
        assert self._finish(repo, words, "success")["status"] == "done"

    def test_other_work_on_the_same_test_file_counts_but_never_closes_it(self, repo):
        files = ["src/ouroboros/memory.py", "tests/test_memory_helpers.py"]
        assert self._finish(repo, "Fix `_tokenize` on punctuation", "failed", files)["attempts"] == 1
        assert self._finish(repo, "Fix `_jaccard` on empty sets", "success", files)["status"] == "pending"

    def test_other_files_are_other_work(self, repo):
        assert self._finish(repo, "Fix tests/test_memory.py", "failed", ["tests/test_memory.py"])["attempts"] == 0


class TestTheRepeatItActuallyFixes:
    def test_a_completed_item_stops_being_offered(self, repo):
        """End to end: the exact 2026-06-27 / 2026-08-22 repeat."""
        desc = "Implement code-aware indexing in MemoryStore.index_file"
        item = backlog.add_item(repo, "add_feature", desc, priority=9)
        assert backlog.get_pending(repo), "offered before"

        improvement._finalize_backlog({
            "repo_root": repo, "backlog_item": item,
            "task": _Task(desc), "result": _Result("success")})

        assert backlog.get_pending(repo) == [], "must not be offered again"


class TestVerboseRestatement:
    ITEM = ("Implement code-aware indexing in MemoryStore using AST to extract "
            "functions, classes, and docstrings.")
    # Verbatim shape of a 2026-09-27 restatement: every word of the item plus the
    # model's own, which kept Jaccard under the bar for three days.
    TASK = ("Implement code-aware indexing in MemoryStore.index_code to always extract "
            "functions, classes and docstrings via AST, storing them as code_structure facts")

    def test_jaccard_alone_misses_it(self):
        assert backlog.content_overlap(self.ITEM, self.TASK) < 0.8

    def test_coverage_catches_it(self):
        # coverage is ≥0.8 because TASK contains most ITEM words (missing “using”
        # and having “MemoryStore.index_code” instead of plain “MemoryStore”).
        test_data = {"item": self.ITEM, "task_desc": self.TASK}
        assert backlog.item_coverage(test_data["item"], test_data["task_desc"]) >= 0.8

    def test_a_failed_restatement_counts_an_attempt(self, repo):
        item = backlog.add_item(repo, "feature", self.ITEM, priority=8)
        improvement._finalize_backlog({"repo_root": repo, "backlog_item": item,
                                       "task": _Task(self.TASK), "result": _Result("failed")})
        assert backlog.load_backlog(repo)[0]["attempts"] == 1

    def test_neighbouring_work_still_does_not_match(self):
        assert backlog.item_coverage(
            "Add unit tests for memory module",
            "Add unit tests for backlog module",
        ) < 0.8
