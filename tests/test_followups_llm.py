"""Behaviours of llm.py's reply parsing, edit application and prompt sizing
that the auto-filed "add tests" issues asked for and nothing asserted yet."""

from types import SimpleNamespace

import pytest

from ouroboros.llm import (
    CHARS_PER_TOKEN,
    apply_edit_blocks,
    chat_completion,
    fit_messages_to_budget,
    parse_edit_blocks,
    parse_json_reply,
    truncate_to_tokens,
)


def test_parse_json_reply_finds_the_object_inside_unfenced_prose():
    assert parse_json_reply('Here you go: {"a": {"b": 1}} Hope that helps.') == {"a": {"b": 1}}


@pytest.mark.parametrize("reply", [None, "", "no json here", '{"a": ', "[1, 2]"])
def test_parse_json_reply_raises_value_error_without_an_object(reply):
    with pytest.raises(ValueError):
        parse_json_reply(reply)


def test_truncate_leaves_text_exactly_at_the_budget_alone():
    text = "x" * (100 * CHARS_PER_TOKEN)
    assert truncate_to_tokens(text, 100) == text
    assert "truncated" in truncate_to_tokens(text + "x", 100)


def test_fit_messages_trims_the_user_message_before_a_larger_system_prompt():
    """gemma's budget is 6,000 tokens; the system prompt alone takes 5,000 of them."""
    system = {"role": "system", "content": "s" * (5_000 * CHARS_PER_TOKEN)}
    user = {"role": "user", "content": "u" * (4_000 * CHARS_PER_TOKEN)}
    out = fit_messages_to_budget([system, user], "gemma4")
    assert out[0] == system
    assert 0 < len(out[1]["content"]) < len(user["content"])


@pytest.mark.parametrize(
    "header",
    ["src/a.py", "# src/a.py", "## `src/a.py`", "### File: src/a.py", "file: `src/a.py`",
     "Path: src/a.py", "path: src/a.py"],
)
def test_parse_edit_blocks_strips_decoration_from_the_path(header):
    reply = f"{header}\n<<<<<<< SEARCH\nold\n=======\nnew\n>>>>>>> REPLACE\n"
    assert parse_edit_blocks(reply) == [("src/a.py", "old\n", "new\n")]


@pytest.mark.parametrize("tail", ["old\n", "old\n=======\nnew\n"])
def test_parse_edit_blocks_drops_a_block_the_reply_never_finishes(tail):
    complete = "a.py\n<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n"
    reply = complete + "b.py\n<<<<<<< SEARCH\n" + tail
    assert parse_edit_blocks(reply) == [("a.py", "x\n", "y\n")]


def test_apply_edit_blocks_refuses_an_empty_search_on_an_existing_file():
    """Taking it as a new file would replace everything already there."""
    new, errors = apply_edit_blocks({"a.py": "x = 1\n"}, [("a.py", "", "y = 2\n")])
    assert new == {}
    assert errors == ["a.py: empty SEARCH on an existing file"]


def test_apply_edit_blocks_refuses_a_shift_the_replacement_does_not_share():
    """SEARCH lost the file's indent but REPLACE kept it: shifting would double it."""
    files = {"a.py": "class A:\n    def f(self):\n        return 1\n"}
    search = "def f(self):\n    return 1\n"
    replace = "    def f(self):\n        return 2\n"
    new, errors = apply_edit_blocks(files, [("a.py", search, replace)])
    assert new == {}
    assert len(errors) == 1 and "different indentation" in errors[0]


def _client(content, finish_reason, calls):
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish_reason)],
            usage=SimpleNamespace(prompt_tokens=7, completion_tokens=3),
        )

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_chat_completion_forwards_response_format_only_when_given():
    calls = []
    client = _client('{"ok": true}', "stop", calls)
    fmt = {"type": "json_object"}
    chat_completion(client, "sys", "user", "m", response_format=fmt)
    chat_completion(client, "sys", "user", "m")
    assert calls[0]["response_format"] == fmt
    assert "response_format" not in calls[1]


@pytest.mark.parametrize(("finish_reason", "content"), [("stop", "partial"), ("length", "")])
def test_chat_completion_reports_usage_even_for_a_truncated_reply(finish_reason, content):
    """A truncated call was still paid for, so its tokens must be counted."""
    result = chat_completion(_client("partial", finish_reason, []), "sys", "user", "m")
    assert result == (content, {"prompt_tokens": 7, "completion_tokens": 3})


@pytest.mark.parametrize("unfinished", ["old a\n=======\nnew a\n", "old a\n"], ids=["no-replace-marker", "no-divider"])
def test_an_unfinished_block_does_not_swallow_the_next_one(unfinished):
    """It used to land in the first file's replacement, markers and all (#615)."""
    from ouroboros.llm import parse_edit_blocks

    text = (
        "README.md\n<<<<<<< SEARCH\n" + unfinished
        + "b.md\n<<<<<<< SEARCH\nold b\n=======\nnew b\n>>>>>>> REPLACE\n"
    )
    assert parse_edit_blocks(text) == [("b.md", "old b\n", "new b\n")]
