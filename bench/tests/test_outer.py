"""Outer-loop and habit tests: the parts that decide, with no LLM and no bench run."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402
import habits  # noqa: E402
import outer  # noqa: E402

PROGRAM = (common.REPO / outer.PROGRAM_REL).read_text()


def run(resolved_ids, n=10, scored=None, false_merge=0, broke_other=0):
    return {"n": str(n), "scored": str(n if scored is None else scored),
            "resolved": str(len(resolved_ids)), "resolved_ids": set(resolved_ids),
            "false_merge": str(false_merge), "broke_other": str(broke_other)}


def test_screen_passes_only_a_clear_win_over_mains_mean():
    main = [run({"a", "b"}), run({"a", "b", "c"})]
    assert outer.screen(main, run({"a", "b", "c", "d"}))[0] == "screen_pass"   # 4 >= 2.5 + 1
    assert outer.screen(main, run({"a", "b", "c"}))[0] == "discard"            # 3 < 3.5


def test_screen_discards_new_harm_and_flags_short_runs():
    main = [run({"a"}), run({"a"})]
    assert outer.screen(main, run({"a", "b", "c"}, false_merge=1))[0] == "discard"
    assert outer.screen(main, run({"a", "b", "c"}, broke_other=1))[0] == "discard"
    assert outer.screen(main, run({"a", "b", "c"}, scored=7))[0] == "incomplete"


def test_mcnemar_p():
    assert outer.mcnemar_p(0, 0) == 1.0
    assert outer.mcnemar_p(4, 0) == 1 / 16
    assert outer.mcnemar_p(3, 0) == 1 / 8
    assert outer.mcnemar_p(5, 1) == 7 / 64


def test_keep_needs_a_significant_paired_win_over_every_replicate():
    m, c = run(set(), n=19), run({"a", "b", "c", "d"}, n=19)
    # 4-0 after one replicate is p=.0625, but a keep is tested once, at the end:
    # stopping at the first small p lets more than KEEP_P of null edits through.
    assert outer.paired_verdict([(m, c)])[0] == "confirming"
    assert outer.paired_verdict([(m, c)] * outer.MAX_REPLICATES)[0] == "keep"
    assert outer.paired_verdict([(m, run({"a", "b"}, n=19))])[0] == "confirming"


def test_a_hopeless_edit_is_discarded_before_the_last_replicate():
    m, c = run({"a", "b", "c", "d", "e", "f"}, n=2), run(set(), n=2)
    assert outer.paired_verdict([(m, c)])[0] == "discard"


def test_heldout_needs_more_wins_than_losses():
    m, c = run({"a"}, n=14), run({"b"}, n=14)
    stats = outer.paired_verdict([(m, c)])[1]
    assert not outer.heldout_ok(m, c, stats)                     # a tie is not a carry-over
    c2 = run({"a", "b"}, n=14)
    assert outer.heldout_ok(m, c2, outer.paired_verdict([(m, c2)])[1])


def test_a_score_bought_with_losses_is_not_a_keep():
    # Same +2 net, but 4 wins against 2 losses is noise (p=.34), and stays so.
    pairs = [(run({"x", "y"}, n=19), run({"a", "b", "c", "d"}, n=19))] * 3
    decision, stats = outer.paired_verdict(pairs)
    assert decision == "discard" and (stats["wins"], stats["losses"]) == (12, 6)


def test_harm_discards_even_a_significant_win():
    m, c = run(set(), n=19), run({"a", "b", "c", "d", "e"}, n=19, false_merge=1)
    assert outer.paired_verdict([(m, c)])[0] == "discard"


def test_out_of_replicates_discards():
    pairs = [(run(set(), n=19), run({"a"}, n=19))] * outer.MAX_REPLICATES
    assert outer.paired_verdict(pairs)[0] == "discard"


def test_parse_reply():
    hyp, prog = outer.parse_reply("chatter\nHYPOTHESIS: answer sooner\n<<<PROGRAM\nX\nPROGRAM>>>\n")
    assert (hyp, prog) == ("answer sooner", "X\n")
    with pytest.raises(ValueError):
        outer.parse_reply("HYPOTHESIS: no program block")


def test_validate_accepts_a_one_section_edit():
    new = PROGRAM.replace("Create a step-by-step plan", "Create a short step-by-step plan")
    assert outer.validate(PROGRAM, new, set()) == []


@pytest.mark.parametrize("mutate, error", [
    (lambda p: p.replace("<!-- section: plan -->", "<!-- section: planning -->")
              .replace("<!-- end: plan -->", "<!-- end: planning -->"), "sections changed"),
    (lambda p: p, "no change"),
    (lambda p: p.replace("Create a step-by-step plan", "x" * 2000), "grew more than 2x"),
    (lambda p: p.replace("Create a step-by-step plan", "test_bundle_empty first"), "names benchmark tests"),
])
def test_validate_rejects(mutate, error):
    errors = outer.validate(PROGRAM, mutate(PROGRAM), {"test_bundle_empty"})
    assert any(error in e for e in errors), errors


def test_scrub_leaves_nothing_task_specific():
    assert outer.scrub("[improve] ReAct final answer unparseable (Expecting value); starts '{\"a\": 1'") \
        == "[improve] ReAct final answer unparseable (Expecting value); starts <reply>"
    assert outer.scrub("Out of scope: targets forbidden file(s): src/ouroboros/git_ops.py") \
        == "Out of scope: <details>"
    assert outer.scrub("EditMismatch: block for src/ouroboros/backlog.py in test_add_item") \
        == "EditMismatch: block for <file> in <test>"


def test_editor_prompt_carries_no_task_content():
    table = {"react_empty_final": {"count": 2, "meaning": "m", "tasks": [
        {"id": "2026-09-25-3cc39930", "evidence": "ReAct final answer unparseable; starts 'x'"}]}}
    prompt = outer.editor_prompt(PROGRAM, table, [], "def f(): pass")
    assert "ReAct final answer unparseable" in prompt
    assert "2026-09-25-3cc39930" not in prompt
    for d in common.TASKS_DIR.glob("*/gold.patch"):
        added = [l[1:].strip() for l in d.read_text().splitlines()
                 if l.startswith("+") and not l.startswith("+++") and len(l.strip()) > 30]
        assert not any(a in prompt for a in added), d.parent.name


def test_editor_context_includes_the_react_loop():
    ctx = outer.code_context(common.REPO / "src")
    assert "def identify_improvements" in ctx and "Handle Tool Calls" in ctx


def test_habits_take_the_first_signature_in_pipeline_order():
    row = {"id": "t", "cycle_status": None, "run_message": "No improvements identified.",
           "f2p_passed": "0/1"}
    assert habits.classify(row, "WARNING x: ReAct final answer unparseable")[0] == "react_empty_final"
    assert habits.classify(row, "")[0] == "no_task_other"
    assert habits.classify({**row, "resolved": True}, "ReAct final answer unparseable")[0] == "resolved"
    assert habits.classify({**row, "invalid": True, "resolved": True})[0] == "invalid"
    assert habits.classify({"id": "t", "cycle_status": "failed", "f2p_passed": "1/3",
                            "changed_files": ["x"]})[0] == "partial_fix"


def test_top_habit_skips_outcomes_that_are_not_habits():
    table = {"resolved": {"count": 5}, "invalid": {"count": 4}, "generate_empty": {"count": 1}}
    assert habits.top_habit(table) == "generate_empty"


def test_request_note_flags_tool_calls_when_no_tools_were_offered():
    log = ("INFO bench: request 1: model=m tools=True response_format=None history_tool_calls=0 -> "
           "finish=tool_calls content_chars=0 tool_calls=1 completion_tokens=1 reasoning_tokens=1\n"
           "INFO bench: request 2: model=m tools=False response_format=json_object history_tool_calls=1"
           " -> finish=error content_chars=0 tool_calls=1 completion_tokens=1 reasoning_tokens=1\n")
    note = habits.request_note(log)
    assert note.startswith("1 of 2 requests: offered no tools")
    assert outer.scrub(note) == note  # carries nothing task-specific


# ------------------------------------------------------------------ the loop's own state

def exp(exp_id, step="screen", decision="discard", editor="", main="2", cand="2", **kw):
    return {"exp_id": exp_id, "step": step, "decision": decision, "editor": editor,
            "main": main, "cand": cand, **kw}


def test_pending_picks_heldout_then_confirm_and_skips_budget_rows():
    rows = [exp("e1", decision="screen_pass"), exp("e1", "confirm", "out_of_budget"),
            exp("e2", decision="screen_pass"), exp("e2", "confirm", "keep"),
            exp("e3", decision="discard"), exp("-", "new_experiment", "out_of_budget")]
    assert outer.pending(rows) == ("heldout", "e2")
    rows.append(exp("e2", "heldout", "heldout_pass"))
    assert outer.pending(rows) == ("confirm", "e1")
    rows.append(exp("e1", "confirm", "discard"))
    assert outer.pending(rows) is None


def test_the_base_is_held_while_busy_and_for_a_week():
    day = 86400
    state = {}
    assert outer.pinned_base(state, "aaa", 0, busy=False) == "aaa"
    assert outer.pinned_base(state, "bbb", 3 * day, busy=False) == "aaa"
    assert outer.pinned_base(state, "bbb", 30 * day, busy=True) == "aaa"
    assert outer.pinned_base(state, "bbb", 30 * day, busy=False) == "bbb"


def test_permutation_p():
    assert outer.permutation_p([1, 1, 1, 1], [0, 0, 0, 0]) == 1 / 70
    assert outer.permutation_p([0, 0, 0, 0], [0, 0, 0, 0]) == 1.0
    assert outer.permutation_p([0, 0, 0, 0], [1, 1, 1, 1]) == 1.0


def test_editor_trial_is_judged_on_meta_n_screens_each():
    assert outer.editor_verdict([1, 1, 1], [0, 0, 0, 0])[0] is None
    assert outer.editor_verdict([1, 1, 1, 1], [0, 0, 0, 0])[0] == "adopt"
    assert outer.editor_verdict([1, 0, 0, 0], [0, 0, 0, 0])[0] == "reject"   # p=.5


def test_editor_deltas_count_invalid_edits_as_no_gain_and_skip_other_editors():
    rows = [exp("1", editor="A", main="2.5", cand="4"), exp("2", editor="A", decision="invalid_edit"),
            exp("3", editor="B", main="2", cand="5"), exp("4", editor="A", decision="incomplete"),
            exp("5", step="confirm", editor="A", decision="keep")]
    assert outer.editor_deltas(rows, "A") == [1.5, 0.0]
    assert outer.editor_deltas(rows, "A", since="2") == [0.0]


def test_a_trial_interleaves_and_then_adopts_the_better_editor(tmp_path, monkeypatch):
    monkeypatch.setattr(outer, "EDITORS", tmp_path)
    ed = {"incumbent": "A", "candidate": "B", "since": "", "trial_from": "t0", "trials": [],
          "hypothesis": "ask for smaller edits"}
    rows = [exp("s1", editor="A", main="2", cand="1")]          # before the trial: not counted
    assert outer.choose_editor(ed, rows) == "B"                  # tie goes to the candidate
    rows.append(exp("t1", editor="B", main="2", cand="3"))
    assert outer.choose_editor(ed, rows) == "A"
    for i in range(2, 5):
        rows.append(exp(f"t{i}a", editor="A", main="2", cand="2"))
        rows.append(exp(f"t{i}b", editor="B", main="2", cand="3"))
    rows.append(exp("t5", editor="A", main="2", cand="2"))
    assert outer.settle_trial(ed, rows, "t9")["decision"] == "editor_adopt"
    assert ed["incumbent"] == "B" and ed["candidate"] is None and ed["since"] == "t9"
    assert ed["trials"][0]["verdict"] == "adopt"


def test_validate_editor_keeps_the_reply_contract():
    seed = outer.EDITOR_SEED.read_text()
    assert outer.validate_editor(seed, seed.replace("ONE focused change", "ONE small change"), set()) == []
    broken = seed.replace("<<<PROGRAM", "<<<CODE")
    assert any("reply contract" in e for e in outer.validate_editor(seed, broken, set()))
    assert outer.validate_editor(seed, seed, set()) == ["no change"]
    leaky = seed + "Look at test_bundle_empty first.\n"
    assert any("names benchmark tests" in e for e in outer.validate_editor(seed, leaky, {"test_bundle_empty"}))


def test_parse_meta_reply():
    hyp, text = outer.parse_meta_reply("HYPOTHESIS: shorter\n<<<EDITOR\nnew rules\nEDITOR>>>")
    assert (hyp, text) == ("shorter", "new rules\n")
    with pytest.raises(ValueError):
        outer.parse_meta_reply("HYPOTHESIS: x\n<<<PROGRAM\ny\nPROGRAM>>>")


def test_the_seed_editor_is_what_the_loop_used_before():
    assert "Make ONE focused change that targets the top failure habit" in outer.EDITOR_SYSTEM
    assert outer.EDITOR_SYSTEM.rstrip().endswith("PROGRAM>>>")


def test_report_separates_mains_runs_from_candidates():
    results = [
        {"mode": "cycle", "n": "10", "scored": "10", "resolved": "3", "split": "smoke", "date": "d1",
         "agent_sha": "aaa", "note": "outer: main reference"},
        {"mode": "cycle", "n": "10", "scored": "10", "resolved": "6", "split": "smoke", "date": "d1",
         "agent_sha": "bbb", "note": "outer 20261218-x"},
        {"mode": "cycle", "n": "19", "scored": "19", "resolved": "5", "split": "confirm", "date": "d2",
         "agent_sha": "aaa", "note": "outer confirm e1 main"},
    ]
    exps = [exp("e1", editor="A", main="3", cand="4", decision="screen_pass")]
    text = outer.report(exps, results, {"base": "aaa", "editor": {"incumbent": "A", "trials": []}})
    assert "3/10" in text and "5/19" in text and "6/10" not in text
    assert "A incumbent screens 1  mean delta +1.00" in text


def test_new_experiment_runs_end_to_end_and_starts_an_editor_trial(tmp_path, monkeypatch):
    """The whole screen step with the models and bench runs faked: main runs at the
    pinned base, the editor used is recorded, and after META_N screens the meta
    step proposes a new editor that the next screen tries."""
    monkeypatch.setattr(outer, "EXPERIMENTS", tmp_path / "experiments.tsv")
    monkeypatch.setattr(outer, "EDITORS", tmp_path / "editors")
    monkeypatch.setattr(outer, "STATE", tmp_path / "outer-state.json")
    monkeypatch.setattr(common, "RESULTS_DIR", tmp_path / "results")
    mains = [run({"a", "b"}), run({"a", "b", "c"})]
    monkeypatch.setattr(outer, "scored_runs", lambda tree, ref: [dict(m, run_id="r") for m in mains])
    monkeypatch.setattr(outer, "run_ref", lambda split: {})
    monkeypatch.setattr(outer.habits, "habits", lambda d: {"generate_empty": {
        "count": 3, "meaning": "m", "tasks": [{"id": "x", "evidence": ""}]}})
    ran = []
    monkeypatch.setattr(outer, "bench", lambda src, split, budget, note: ran.append(src) or run({"a"}))
    program = (common.REPO / outer.PROGRAM_REL).read_text()
    edit = program.replace("Create a step-by-step plan", "Create a short step-by-step plan")
    new_editor = outer.EDITOR_SEED.read_text().replace("ONE focused change", "ONE small change")
    asked = []

    class FakeEditor:
        model = "fake"

        def __init__(self, *a):
            pass

        def ask(self, system, user):
            asked.append(system)
            if system == outer.META_SYSTEM:
                return f"HYPOTHESIS: smaller edits\n<<<EDITOR\n{new_editor}EDITOR>>>"
            return f"HYPOTHESIS: shorter plans\n<<<PROGRAM\n{edit}PROGRAM>>>"

    monkeypatch.setattr(outer, "Editor", FakeEditor)
    base = outer.git("rev-parse", "--short", "HEAD").strip()
    args = type("A", (), {"editor_model": "fake"})()
    state = {}
    for i in range(outer.META_N):
        row = outer.new_experiment(args, outer.Budget(10 ** 6), base, state)
        outer.append_experiment(row)
        assert row["decision"] == "discard" and row["editor"] == state["editor"]["incumbent"]
        assert "bench-outer-" in str(ran[-1])            # the candidate ran in a worktree
        subprocess_ok = outer.git("branch", "--list", row["branch"]).strip() == ""
        assert subprocess_ok                              # a discarded branch is deleted
    assert outer.META_SYSTEM not in asked                 # no rewrite before META_N screens
    row = outer.new_experiment(args, outer.Budget(10 ** 6), base, state)
    ed = state["editor"]
    assert ed["candidate"] and row["editor"] == ed["candidate"]   # the trial starts on this screen
    assert asked.count(outer.META_SYSTEM) == 1
    assert outer.editor_text(ed["candidate"]) == new_editor
    assert [e["decision"] for e in outer.tsv_rows(outer.EXPERIMENTS)][-1] == "editor_trial"
