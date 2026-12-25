import json
import os
from unittest import mock

import pytest

from ouroboros.llm import (
    CHARS_PER_TOKEN,
    MAX_CODEBASE_SUMMARY_TOKENS,
    MAX_HISTORY_TOKENS,
    MAX_TEST_OUTPUT_TOKENS,
    analyze_code_suggestions,
    analyze_comments_for_upgrades,
    answer_question,
    create_completion,
    fit_messages_to_budget,
    _message_tokens,
    _messages_tokens,
    model_input_budget,
    estimate_tokens,
    generate_comment,
    identify_improvements,
    pick_oddities,
    load_openai_key,
    make_client,
    parse_edit_blocks,
    truncate_to_tokens,
)
from ouroboros.model_defaults import DEFAULT_OPENAI_MODEL


# -- load_openai_key tests --


def test_load_key_from_env():
    with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
        assert load_openai_key() == "sk-test"


def test_load_key_from_file(tmp_path):
    cfg = tmp_path / "credentials.json"
    cfg.write_text(json.dumps({"openai_api_key": "sk-file"}))

    with mock.patch.dict(os.environ, {}, clear=True):
        def fake_expanduser(path):
            if path == "~/.config/moltbook/credentials.json":
                return str(cfg)
            if path == "~/.config/moltbook/openai.json":
                return str(tmp_path / "openai.json")
            return path

        orig_exists = os.path.exists

        def fake_exists(path):
            if os.fspath(path) == str(cfg):
                return True
            return orig_exists(path)

        with mock.patch("ouroboros.llm.os.path.expanduser", side_effect=fake_expanduser):
            with mock.patch("ouroboros.llm.os.path.exists", side_effect=fake_exists):
                assert load_openai_key() == "sk-file"


def test_load_key_does_not_use_moltbook_api_key(tmp_path):
    cfg = tmp_path / "credentials.json"
    cfg.write_text(json.dumps({"api_key": "moltbook-only-key"}))

    with mock.patch.dict(os.environ, {}, clear=True):
        def fake_expanduser(path):
            if path == "~/.config/moltbook/credentials.json":
                return str(cfg)
            if path == "~/.config/moltbook/openai.json":
                return str(tmp_path / "openai.json")
            return path

        orig_exists = os.path.exists

        def fake_exists(path):
            if os.fspath(path) == str(cfg):
                return True
            return orig_exists(path)

        with mock.patch("ouroboros.llm.os.path.expanduser", side_effect=fake_expanduser):
            with mock.patch("ouroboros.llm.os.path.exists", side_effect=fake_exists):
                with pytest.raises(RuntimeError, match="Missing OpenAI API key"):
                    load_openai_key()


def test_load_key_from_legacy_file(tmp_path):
    legacy = tmp_path / "openai.json"
    legacy.write_text(json.dumps({"api_key": "sk-legacy"}))

    with mock.patch.dict(os.environ, {}, clear=True):
        def fake_expanduser(path):
            if path == "~/.config/moltbook/credentials.json":
                return str(tmp_path / "credentials.json")
            if path == "~/.config/moltbook/openai.json":
                return str(legacy)
            return path

        orig_exists = os.path.exists

        def fake_exists(path):
            if os.fspath(path) == str(legacy):
                return True
            return orig_exists(path)

        with mock.patch("ouroboros.llm.os.path.expanduser", side_effect=fake_expanduser):
            with mock.patch("ouroboros.llm.os.path.exists", side_effect=fake_exists):
                assert load_openai_key() == "sk-legacy"


def test_load_key_missing_raises():
    with mock.patch.dict(os.environ, {}, clear=True):
        with mock.patch("ouroboros.llm.os.path.exists", return_value=False):
            with pytest.raises(RuntimeError, match="Missing OpenAI API key"):
                load_openai_key()


# -- make_client test --


def test_make_client():
    with mock.patch("ouroboros.llm.OpenAI") as MockOpenAI:
        client = make_client("sk-test")
    # max_retries=0: retry.retry_with_backoff owns retrying. The SDK's default
    # of 2 would compound with ours (4 x 3 = up to 12 transmissions).
    MockOpenAI.assert_called_once_with(api_key="sk-test", max_retries=0)
    assert client is MockOpenAI.return_value


# -- generate_comment tests --


def _mock_openai_response(content: str):
    """Build a mock that mimics OpenAI chat completion response."""
    message = mock.MagicMock()
    message.content = content
    choice = mock.MagicMock()
    choice.message = message
    response = mock.MagicMock()
    response.choices = [choice]
    return response


def test_generate_comment_success():
    client = mock.MagicMock()
    client.chat.completions.create.return_value = _mock_openai_response("Great post!")
    result = generate_comment(client, "Title", "Content")
    assert result == "Great post!"
    client.chat.completions.create.assert_called_once()
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == DEFAULT_OPENAI_MODEL
    assert kwargs["max_completion_tokens"] == 300
    assert "max_tokens" not in kwargs


def test_generate_comment_returns_none_on_error():
    client = mock.MagicMock()
    client.chat.completions.create.side_effect = Exception("API down")
    result = generate_comment(client, "Title", "Content")
    assert result is None


# -- answer_question tests --


def test_answer_question_success():
    client = mock.MagicMock()
    client.chat.completions.create.return_value = _mock_openai_response("The design lacks X.")
    result = answer_question(client, "What is missing?")
    assert result == "The design lacks X."
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["max_completion_tokens"] == 300
    assert "max_tokens" not in kwargs


def test_answer_question_legacy_model_uses_max_tokens():
    client = mock.MagicMock()
    client.chat.completions.create.return_value = _mock_openai_response("Legacy model response")
    result = answer_question(client, "What is missing?", model="gpt-4o")
    assert result == "Legacy model response"
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["max_tokens"] == 300
    assert "max_completion_tokens" not in kwargs


def test_answer_question_returns_none_on_error():
    client = mock.MagicMock()
    client.chat.completions.create.side_effect = RuntimeError("fail")
    result = answer_question(client, "What is missing?")
    assert result is None


# -- pick_oddities tests --


def test_pick_oddities_handles_posts_with_null_fields():
    client = mock.MagicMock()
    client.chat.completions.create.return_value = _mock_openai_response("Weird digest")
    posts = [{"title": None, "content": None}, {}, {"title": "t", "content": "body"}]
    result = pick_oddities(client, posts)
    assert result == "Weird digest"
    user_msg = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    assert user_msg == "[0] : \n\n[1] : \n\n[2] t: body"


def test_pick_oddities_returns_none_on_error():
    client = mock.MagicMock()
    client.chat.completions.create.side_effect = Exception("API down")
    result = pick_oddities(client, [{"title": "t", "content": "body"}])
    assert result is None


# -- prompt sizing -----------------------------------------------------------

def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * CHARS_PER_TOKEN) == 1
    assert estimate_tokens("a" * (CHARS_PER_TOKEN * 1000)) == 1000
    # Rounds up: a partial token still costs one.
    assert estimate_tokens("a") == 1


def test_chars_per_token_is_conservative_for_code():
    """Dense Python runs nearer 2.5-3 chars/token than the English 4."""
    assert CHARS_PER_TOKEN <= 3


def test_truncate_returns_text_under_budget_unchanged():
    text = "short enough"
    assert truncate_to_tokens(text, 1000) == text


def test_truncate_never_exceeds_the_budget():
    """A truncation function that overshoots its limit is worse than none."""
    import random
    import string

    for _ in range(2000):
        n = random.randint(0, 3000)
        budget = random.randint(0, 400)
        text = "".join(
            random.choice(string.ascii_letters + " \n") for _ in range(n)
        )
        out = truncate_to_tokens(text, budget, label="x")
        assert len(out) <= budget * CHARS_PER_TOKEN, (n, budget, len(out))

    # Fenced content too: closing an open fence must not push it over.
    for _ in range(2000):
        n = random.randint(0, 800)
        budget = random.randint(0, 400)
        text = "".join(
            random.choice(["a", "\n", "```", "x = 1\n", "### f.py\n"])
            for _ in range(n)
        )
        out = truncate_to_tokens(text, budget, label="x")
        assert len(out) <= budget * CHARS_PER_TOKEN, (n, budget, len(out))


def test_truncate_tiny_budget_drops_the_marker_rather_than_overshoot():
    out = truncate_to_tokens("x" * 5000, 5, label="test output")
    assert len(out) <= 5 * CHARS_PER_TOKEN
    assert "truncated" not in out


def test_truncate_keeps_head_and_tail():
    """pytest puts the first failure at the top and the summary at the bottom."""
    text = "FIRST-FAILURE" + ("filler " * 5000) + "SUMMARY-LINE"
    out = truncate_to_tokens(text, 200, label="test output")

    assert out.startswith("FIRST-FAILURE")
    assert out.endswith("SUMMARY-LINE")
    assert "truncated" in out


def test_truncate_marker_reports_what_was_dropped():
    out = truncate_to_tokens("x" * 10_000, 100, label="codebase summary")
    assert "codebase summary truncated" in out
    assert "characters omitted" in out


@pytest.mark.parametrize("budget", [0, -1])
def test_truncate_non_positive_budget_is_empty(budget):
    assert truncate_to_tokens("anything", budget) == ""


def test_truncate_empty_text():
    assert truncate_to_tokens("", 100) == ""


def test_identify_improvements_truncates_oversized_context():
    """The whole-codebase summary must not reach the API unbounded."""
    captured = {}

    class Completions:
        def create(self, **kwargs):
            captured.update(kwargs)
            raise ValueError("stop here -- we only care about the prompt")

    class Chat:
        pass

    chat = Chat()
    chat.completions = Completions()

    class Client:
        pass

    client = Client()
    client.chat = chat

    huge = "MODULE-A\n" + ("filler line\n" * 200_000) + "MODULE-Z\n"
    identify_improvements(client, huge, "tests ok", "history", model="gpt-test")

    sent = captured["messages"][1]["content"]
    assert len(sent) < len(huge)
    assert estimate_tokens(sent) <= (
        MAX_CODEBASE_SUMMARY_TOKENS + MAX_TEST_OUTPUT_TOKENS + MAX_HISTORY_TOKENS + 500
    )
    # Both ends of the summary survive.
    assert "MODULE-A" in sent
    assert "MODULE-Z" in sent


def test_truncate_cuts_on_line_boundaries():
    text = "\n".join(f"line-{i}" for i in range(5000))
    out = truncate_to_tokens(text, 100, label="x")
    head = out.split("\n\n... [")[0]
    # No partial line at the join.
    assert head.endswith("\n") or head == ""
    assert all(
        line.startswith("line-") or line == ""
        for line in head.splitlines()
    )


def test_truncate_balances_code_fences():
    """A cut inside a fence must not leave it open, or the rest reads as code."""
    text = "### a.py\n```python\n" + ("x = 1\n" * 20000) + "```\n"
    out = truncate_to_tokens(text, 100, label="code context")
    assert out.count("```") % 2 == 0


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gpt-5.4-nano-2026-03-17", 300_000),
        ("gpt-4o", 100_000),
        ("gemma4", 6_000),
        ("qwen3-coder:480b-cloud", 24_000),
        ("something-unknown", 48_000),
        ("", 48_000),
    ],
)
def test_model_input_budget(model, expected):
    assert model_input_budget(model) == expected


def test_fit_messages_leaves_a_small_request_untouched():
    messages = [
        {"role": "system", "content": "be helpful"},
        {"role": "user", "content": "hello"},
    ]
    assert fit_messages_to_budget(messages, "gpt-5.4-nano") is messages


def test_fit_messages_trims_to_the_model_budget():
    messages = [
        {"role": "system", "content": "instructions"},
        {"role": "user", "content": "x" * 400_000},
        {"role": "tool", "content": "y" * 200_000},
    ]
    out = fit_messages_to_budget(messages, "gemma4")
    total = sum(estimate_tokens(m["content"]) for m in out)
    assert total <= model_input_budget("gemma4")


def test_fit_messages_preserves_the_system_prompt():
    """Losing the instructions changes what the model is being asked to do."""
    system = "detailed instructions " * 100
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "x" * 400_000},
    ]
    out = fit_messages_to_budget(messages, "gemma4")
    assert out[0]["content"] == system


def test_fit_messages_does_not_mutate_the_input():
    messages = [{"role": "user", "content": "x" * 400_000}]
    original = messages[0]["content"]
    fit_messages_to_budget(messages, "gemma4")
    assert messages[0]["content"] == original


def test_fit_messages_tolerates_non_string_content():
    """Tool-call messages carry structured content, not text."""
    messages = [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
        {"role": "user", "content": "x" * 400_000},
    ]
    out = fit_messages_to_budget(messages, "gemma4")
    assert out[0]["content"] is None
    assert out[0]["tool_calls"] == [{"id": "1"}]


def test_create_completion_enforces_the_budget_for_every_path():
    """The chokepoint bounds paths whose call site never truncates anything."""
    captured = {}

    class Completions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return None

    class Chat:
        pass

    chat = Chat()
    chat.completions = Completions()

    class Client:
        pass

    client = Client()
    client.chat = chat

    create_completion(
        client,
        model="gemma4",
        messages=[{"role": "user", "content": "x" * 500_000}],
    )

    sent = sum(estimate_tokens(m["content"]) for m in captured["messages"])
    assert sent <= model_input_budget("gemma4")


def test_fit_messages_trims_the_system_prompt_as_a_last_resort():
    """A request that cannot be sent is worse than one missing instructions."""
    messages = [
        {"role": "system", "content": "S" * 30_000},
        {"role": "user", "content": "ok"},
    ]
    out = fit_messages_to_budget(messages, "gemma4")
    assert _messages_tokens(out) <= model_input_budget("gemma4")


def test_message_tokens_counts_tool_call_payloads():
    """A 100k-char tool-call argument is not free."""
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "1", "function": {"arguments": "x" * 100_000}}],
    }
    assert _message_tokens(message) > 30_000


def test_fenced_content_never_merges_two_files():
    """Splicing head+tail can put b.py's code under a.py's heading."""
    text = "### a.py\n```python\nA = 1\n" * 3000 + "### b.py\n```python\nB = 2\n```\n"
    out = truncate_to_tokens(text, 100, label="code context")

    # If b.py's code survived, its heading must have survived with it.
    if "B = 2" in out:
        assert "### b.py" in out
    assert out.count("```") % 2 == 0


def test_fenced_truncation_does_not_end_inside_a_fence():
    text = "### a.py\n```python\n" + ("A = 1\n" * 20000) + "```\n"
    out = truncate_to_tokens(text, 200, label="code context")
    assert out.count("```") % 2 == 0


def test_cli_agent_prompt_is_bounded():
    """CLI backends take a string, so they bypass create_completion."""
    from types import SimpleNamespace

    from ouroboros.backends import _build_agent_prompt

    task = SimpleNamespace(task_type="fix_bug", description="D" * 500_000)
    config = SimpleNamespace(
        forbidden_modification_paths=(), allowed_modification_paths=()
    )
    prompt = _build_agent_prompt(task, "P" * 500_000, config, model="gemma4")

    assert estimate_tokens(prompt) <= model_input_budget("gemma4")


# -- comment rendering with a malformed author (#113) -----------------------

MALFORMED_AUTHORS = [
    ({"content": "x"}, "Comment by unknown: x"),                    # key absent
    ({"author": None, "content": "x"}, "Comment by unknown: x"),    # explicit null
    ({"author": {}, "content": "x"}, "Comment by unknown: x"),      # no name
    ({"author": 42, "content": "x"}, "Comment by unknown: x"),      # not an object
    ({"author": "bob", "content": "x"}, "Comment by bob: x"),       # bare name
    ({"author": {"name": "bob"}, "content": "x"}, "Comment by bob: x"),
]


@pytest.mark.parametrize("comment,expected", MALFORMED_AUTHORS)
def test_analyze_code_suggestions_renders_a_malformed_author(comment, expected):
    """A null author raised AttributeError before the try, so the caller's
    error boundary never ran and community_improvement stayed in 'analyzing'
    -- a status the 24h stale-state sweep does not clear."""
    client = mock.MagicMock()
    client.chat.completions.create.return_value = _mock_openai_response('{"has_actionable": false}')

    result = analyze_code_suggestions(client, "problem", {}, [comment])

    assert result == {"has_actionable": False}
    user_msg = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    assert expected in user_msg


@pytest.mark.parametrize("comment,expected", MALFORMED_AUTHORS)
def test_analyze_comments_for_upgrades_renders_a_malformed_author(comment, expected):
    client = mock.MagicMock()
    client.chat.completions.create.return_value = _mock_openai_response('{"has_upgrade": false}')

    result = analyze_comments_for_upgrades(client, "title", "post", [comment])

    assert result == {"has_upgrade": False}
    user_msg = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    assert expected in user_msg


# -- OpenAI-compatible gateway (OpenRouter) ----------------------------------

from types import SimpleNamespace as _NS

from ouroboros import llm as _llm


def test_make_runner_client_defaults_to_openai(monkeypatch):
    monkeypatch.setattr(_llm, "load_openai_key", lambda: "sk-openai")
    monkeypatch.setattr(_llm, "load_llm_api_key", lambda: pytest.fail("gateway key read"))
    client = _llm.make_runner_client(_NS(llm_base_url="", llm_fallback_models=[]))
    assert client.api_key == "sk-openai"
    assert "api.openai.com" in str(client.base_url)


def test_make_runner_client_uses_gateway_and_its_own_key(monkeypatch):
    monkeypatch.setattr(_llm, "load_openai_key", lambda: pytest.fail("OpenAI key sent to gateway"))
    monkeypatch.setattr(_llm, "load_llm_api_key", lambda: "sk-or-test")
    client = _llm.make_runner_client(_NS(
        llm_base_url="https://openrouter.ai/api/v1",
        llm_fallback_models=["b:free", "c:free"],
    ))
    assert client.api_key == "sk-or-test"
    assert "openrouter.ai" in str(client.base_url)
    assert client._ouroboros_fallback_models == ["b:free", "c:free"]


def test_load_llm_api_key_prefers_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-env")
    assert _llm.load_llm_api_key() == "sk-env"


def test_load_llm_api_key_missing_raises(monkeypatch, tmp_path):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(RuntimeError, match="llm_api_key"):
        _llm.load_llm_api_key()


def _recording_client(fallbacks=None):
    calls = []
    client = _NS(chat=_NS(completions=_NS(create=lambda **kw: calls.append(kw) or "ok")))
    if fallbacks is not None:
        client._ouroboros_fallback_models = fallbacks
    return client, calls


def test_create_completion_sends_fallback_models_primary_first():
    client, calls = _recording_client(["b:free", "a:free", "c:free"])
    _llm.create_completion(client, model="a:free", messages=[{"role": "user", "content": "hi"}])
    assert calls[0]["extra_body"] == {"models": ["a:free", "b:free", "c:free"]}


def test_create_completion_without_fallbacks_adds_nothing():
    client, calls = _recording_client()
    _llm.create_completion(client, model="gpt-5", messages=[{"role": "user", "content": "hi"}])
    assert "extra_body" not in calls[0]


def test_create_completion_sends_reasoning_effort_with_fallbacks():
    client, calls = _recording_client(["b:free"])
    client._ouroboros_reasoning_effort = "high"
    _llm.create_completion(client, model="a:free", messages=[{"role": "user", "content": "hi"}])
    assert calls[0]["extra_body"] == {
        "models": ["a:free", "b:free"],
        "reasoning": {"effort": "high"},
    }


def test_make_runner_client_carries_reasoning_effort(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-or-test")
    client = _llm.make_runner_client(_NS(
        llm_base_url="https://openrouter.ai/api/v1",
        llm_fallback_models=[],
        llm_reasoning_effort="high",
    ))
    assert client._ouroboros_reasoning_effort == "high"


def test_kb_summary_uses_the_given_model(monkeypatch, tmp_path):
    """The cycle's model reaches the KB summary; the hardcoded OpenAI id 400s
    on OpenRouter every cycle."""
    from ouroboros import knowledge_base

    seen = {}
    monkeypatch.setattr(
        _llm, "generate_kb_summary",
        lambda client, entries, model=None: seen.setdefault("model", model) or "s",
    )
    kb = {"entries": [{"insight": "x", "ts": 1}]}
    knowledge_base.get_summary(object(), kb=kb, force_refresh=True,
                               path=str(tmp_path / "kb.json"), model="cohere/m:free")
    assert seen["model"] == "cohere/m:free"


def _reply_client(content, finish_reason="stop"):
    resp = _NS(
        choices=[_NS(message=_NS(content=content), finish_reason=finish_reason)],
        usage=_NS(prompt_tokens=1, completion_tokens=1),
    )
    return _NS(chat=_NS(completions=_NS(create=lambda **kw: resp)))


def test_chat_completion_treats_truncation_as_failure():
    errors = []
    content, _ = _llm.chat_completion(
        _reply_client("1. Step one\n2. Ste", finish_reason="length"),
        "sys", "user", "m:free", max_tokens=10, on_error=errors.append,
    )
    assert content == ""
    assert errors and errors[0].startswith("TruncatedResponse")


def test_generate_code_reports_a_reply_without_edit_blocks():
    errors = []
    changes, _ = _llm.generate_code(
        _reply_client("I would refactor this."), "plan", {"a.py": "x = 1\n"}, "",
        model="m:free", on_error=errors.append,
    )
    assert changes == []
    assert errors and errors[0].startswith("EmptyChanges")


def test_generate_code_applies_search_replace_edits():
    reply = (
        "src/a.py\n```python\n<<<<<<< SEARCH\ndef f():\n    return 1\n=======\n"
        "def f():\n    return 2\n>>>>>>> REPLACE\n```\n"
        "tests/test_a.py\n<<<<<<< SEARCH\n=======\ndef test_f():\n    assert True\n>>>>>>> REPLACE\n"
    )
    files = {"src/a.py": "import os\n\ndef f():\n    return 1\n", "tests/test_a.py": ""}
    changes, _ = _llm.generate_code(_reply_client(reply), "plan", files, "", model="m:free")
    by_path = {c["file_path"]: c["new_content"] for c in changes}
    assert by_path["src/a.py"] == "import os\n\ndef f():\n    return 2\n"
    assert by_path["tests/test_a.py"] == "def test_f():\n    assert True\n"


def test_generate_code_rejects_an_edit_that_does_not_match():
    errors = []
    reply = "src/a.py\n<<<<<<< SEARCH\nnot in the file\n=======\nx\n>>>>>>> REPLACE\n"
    changes, _ = _llm.generate_code(
        _reply_client(reply), "plan", {"src/a.py": "y = 1\n"}, "", model="m:free",
        on_error=errors.append,
    )
    assert changes is None
    assert errors and errors[0].startswith("EditMismatch: src/a.py: SEARCH block not found")


def test_apply_edit_blocks_refuses_an_ambiguous_search():
    new, errors = _llm.apply_edit_blocks({"a.py": "x\nx\n"}, [("a.py", "x\n", "y\n")])
    assert errors and "matches 2 times" in errors[0]


def test_daily_quota_429_moves_to_the_overflow_gateway(monkeypatch):
    class Quota(Exception):
        status_code = 429

        def __str__(self):
            return "Rate limit exceeded: free-models-per-day-high-balance. 'X-RateLimit-Reset': '4102444800000'"

    def primary_create(**kw):
        raise Quota()

    overflow_calls = []
    primary = _NS(chat=_NS(completions=_NS(create=primary_create)))
    overflow = _NS(chat=_NS(completions=_NS(create=lambda **kw: overflow_calls.append(kw) or "ok")))
    primary._ouroboros_overflow = (overflow, "ouroboros-free")
    monkeypatch.setattr(_llm, "_primary_exhausted_until", 0.0)

    assert _llm.create_completion(primary, model="a:free", messages=[{"role": "user", "content": "hi"}],
                                  extra_body={"models": ["a:free"]}) == "ok"
    assert overflow_calls[0]["model"] == "ouroboros-free"
    assert "extra_body" not in overflow_calls[0]
    assert _llm._primary_exhausted_until == 4102444800.0
    # Until the reset, later calls go straight to the overflow.
    _llm.create_completion(primary, model="a:free", messages=[{"role": "user", "content": "again"}])
    assert len(overflow_calls) == 2


def test_daily_quota_429_is_not_retried():
    from ouroboros.retry import is_retryable

    class Quota(Exception):
        status_code = 429

        def __str__(self):
            return "Rate limit exceeded: free-models-per-day-high-balance."

    class Busy(Exception):
        status_code = 429

    assert is_retryable(Quota()) is False
    assert is_retryable(Busy()) is True


def test_identify_tool_calls_carry_the_original_messages():
    """The ReAct loop continues this conversation instead of restarting it."""
    msg = _NS(tool_calls=["call"], content=None)
    resp = _NS(choices=[_NS(message=msg)], usage=_NS(prompt_tokens=1, completion_tokens=1))
    client = _NS(chat=_NS(completions=_NS(create=lambda **kw: resp)))
    data, err = _llm.identify_improvements(client, "SUMMARY", "tests", "history", model="m:free")
    assert err is None
    roles = [m["role"] for m in data["_messages"]]
    assert roles == ["system", "user"]
    assert "task_type" in data["_messages"][0]["content"]
    assert "SUMMARY" in data["_messages"][1]["content"]


def test_parse_json_reply_tolerates_fences():
    assert _llm.parse_json_reply('```json\n{"task_type": "add_test"}\n```') == {"task_type": "add_test"}


def test_free_gateway_models_get_their_real_window():
    assert _llm.model_input_budget("cohere/north-mini-code:free") == 180_000
    assert _llm.model_input_budget("qwen/qwen3.8-27b:free") == 180_000
    # A bare local qwen keeps the small Ollama budget.
    assert _llm.model_input_budget("qwen2.5-coder") == 24_000



def test_overflow_combo_gets_its_budget():
    assert _llm.model_input_budget("ouroboros-free") == 120_000


def test_edit_match_ignores_trailing_whitespace_and_a_shared_indent_shift():
    content = "class A:\n    def f(self):  \n        return 1\n"
    # Trailing whitespace dropped by the model.
    new, errors = _llm.apply_edit_blocks(
        {"a.py": content}, [("a.py", "    def f(self):\n        return 1\n", "    def f(self):\n        return 2\n")]
    )
    assert not errors and new["a.py"] == "class A:\n    def f(self):\n        return 2\n"
    # Whole block copied without the class indentation.
    new, errors = _llm.apply_edit_blocks(
        {"a.py": content}, [("a.py", "def f(self):\n    return 1\n", "def f(self):\n    return 3\n")]
    )
    assert not errors and new["a.py"] == "class A:\n    def f(self):\n        return 3\n"


def test_generate_code_retries_once_when_an_edit_misses():
    replies = iter([
        "a.py\n<<<<<<< SEARCH\nfrom pathlib import Path\n=======\nimport os\n>>>>>>> REPLACE\n",
        "a.py\n<<<<<<< SEARCH\nimport sys\n=======\nimport os\n>>>>>>> REPLACE\n",
    ])
    seen = []

    def create(**kw):
        seen.append(kw)
        return _NS(choices=[_NS(message=_NS(content=next(replies)), finish_reason="stop")],
                   usage=_NS(prompt_tokens=1, completion_tokens=1))

    client = _NS(chat=_NS(completions=_NS(create=create)))
    changes, _ = _llm.generate_code(client, "plan", {"a.py": "import sys\n"}, "", model="m:free")
    assert changes == [{"file_path": "a.py", "new_content": "import os\n", "description": "edit a.py"}]
    assert len(seen) == 2 and "SEARCH block not found" in seen[1]["messages"][1]["content"]



def test_a_gateway_client_gives_up_connecting_after_ten_seconds():
    """2026-12-18: with the gateway unreachable each attempt waited ~135s to
    fail connecting, four attempts a call."""
    from ouroboros import llm as llm_module

    client = llm_module.make_client("k", base_url="http://127.0.0.1:9/v1")
    assert client.timeout.connect == 10
    assert client.timeout.read == 300


def _sequence_client(*responses):
    calls = []

    def create(**kw):
        calls.append(kw)
        return responses[len(calls) - 1]

    return _NS(chat=_NS(completions=_NS(create=create))), calls


def _reply(content, tool_calls=None, finish_reason="stop"):
    return _NS(
        choices=[_NS(message=_NS(content=content, tool_calls=tool_calls), finish_reason=finish_reason)],
        usage=_NS(prompt_tokens=1, completion_tokens=1),
    )


@pytest.mark.parametrize("empty", ["", None, "  \n"])
def test_create_completion_retries_an_empty_reply(monkeypatch, empty):
    """An empty reply is retried like a transient fault, not passed on (#523)."""
    from ouroboros import retry

    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)
    client, calls = _sequence_client(_reply(empty), _reply("real answer"))
    resp = _llm.create_completion(client, model="m:free", messages=[{"role": "user", "content": "hi"}])
    assert resp.choices[0].message.content == "real answer"
    assert len(calls) == 2


def test_create_completion_returns_an_empty_reply_once_retries_run_out(monkeypatch):
    """One resend only (callers have fallbacks of their own); then "empty", not an exception."""
    from ouroboros import retry

    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)
    client, calls = _sequence_client(*[_reply("")] * 4)
    resp = _llm.create_completion(client, model="m:free", messages=[{"role": "user", "content": "hi"}])
    assert resp.choices[0].message.content == ""
    assert len(calls) == 2


def test_an_empty_reply_resend_keeps_the_discarded_tokens():
    client, _calls = _sequence_client(_reply(""), _reply("real answer"))
    resp = _llm.create_completion(client, model="m:free", messages=[{"role": "user", "content": "hi"}])
    assert (resp.usage.prompt_tokens, resp.usage.completion_tokens) == (2, 2)


def test_a_content_filter_or_refusal_is_not_resent():
    filtered = _reply(None, finish_reason="content_filter")
    refused = _reply(None)
    refused.choices[0].message.refusal = "I can't help with that."
    for reply in (filtered, refused):
        client, calls = _sequence_client(reply, _reply("other"))
        assert _llm.create_completion(client, model="m:free", messages=[{"role": "user", "content": "hi"}]) is reply
        assert len(calls) == 1


def test_no_empty_reply_resend_when_opted_out_or_shutting_down(monkeypatch):
    client, calls = _sequence_client(_reply(""), _reply("real answer"))
    _llm.create_completion(client, model="m", messages=[{"role": "user", "content": "hi"}], retry_empty=False)
    assert len(calls) == 1 and "retry_empty" not in calls[0]
    monkeypatch.setattr(_llm.lifecycle, "is_shutting_down", lambda: True)
    client, calls = _sequence_client(_reply(""), _reply("real answer"))
    _llm.create_completion(client, model="m", messages=[{"role": "user", "content": "hi"}])
    assert len(calls) == 1


def test_chat_completion_reads_a_whitespace_reply_as_empty():
    client, _calls = _sequence_client(_reply("  \n"), _reply(" \n"))
    content, _usage = _llm.chat_completion(client, "s", "u", "m")
    assert content == ""


def test_create_completion_does_not_retry_tool_calls_or_truncation(monkeypatch):
    """A tool-call message has no content by design; a truncated one is reported as such."""
    from ouroboros import retry

    monkeypatch.setattr(retry.time, "sleep", lambda _d: None)
    for reply in (_reply(None, tool_calls=["call"]), _reply("", finish_reason="length")):
        client, calls = _sequence_client(reply)
        assert _llm.create_completion(client, model="m:free", messages=[{"role": "user", "content": "hi"}]) is reply
        assert len(calls) == 1

# -- parse_edit_blocks tests --

def test_parse_edit_blocks_extracts_well_formed_blocks():
    text = (
        "preamble\n"
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "def old():\n"
        "    return 1\n"
        "=======\n"
        "def old():\n"
        "    return 2\n"
        ">>>>>>> REPLACE\n"
        "trailing\n"
    )
    assert parse_edit_blocks(text) == [
        ("src/a.py", "def old():\n    return 1\n", "def old():\n    return 2\n")
    ]

def test_parse_edit_blocks_extracts_multiple_blocks():
    text = (
        "a.py\n"
        "<<<<<<< SEARCH\n"
        "old one\n"
        "=======\n"
        "new one\n"
        ">>>>>>> REPLACE\n"
        "b.py\n"
        "<<<<<<< SEARCH\n"
        "old two\n"
        "=======\n"
        "new two\n"
        ">>>>>>> REPLACE\n"
    )
    assert parse_edit_blocks(text) == [
        ("a.py", "old one\n", "new one\n"),
        ("b.py", "old two\n", "new two\n"),
    ]

def test_parse_edit_blocks_returns_empty_list_without_blocks():
    assert parse_edit_blocks("just plain text, no markers") == []
    assert parse_edit_blocks("") == []

def test_parse_edit_blocks_handles_malformed_input_gracefully():
    # Opened but never closed, or missing the REPLACE divider: no crash.
    for text in (
        "src/a.py\n<<<<<<< SEARCH\nold\n",
        "src/a.py\n<<<<<<< SEARCH\nold\n=======\nnew\n",
        ">>>>>>> REPLACE\n<<<<<<< SEARCH\n",
        "   \n   ",
    ):
        result = parse_edit_blocks(text)
        assert isinstance(result, list)


def test_the_corrective_round_names_every_block_that_missed():
    """b98e2c50 raised on the first bad block, so the model was asked to correct
    one of two and never told about the other."""
    prompts = []

    def create(**kw):
        prompts.append(kw["messages"][-1]["content"])
        reply = "".join(
            f"src/a.py\n<<<<<<< SEARCH\n{gone}\n=======\nx\n>>>>>>> REPLACE\n" for gone in ("gone_one", "gone_two"))
        return _NS(choices=[_NS(message=_NS(content=reply), finish_reason="stop")],
                   usage=_NS(prompt_tokens=1, completion_tokens=1))

    client = _NS(chat=_NS(completions=_NS(create=create)))
    changes, _ = _llm.generate_code(client, "plan", {"src/a.py": "y = 1\n"}, "", model="m:free")
    assert changes is None
    problem = prompts[1].split("## Problem")[1]
    assert "not found: 'gone_one'" in problem and "not found: 'gone_two'" in problem


def test_gateway_timeout_can_be_raised_for_a_local_model(monkeypatch):
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    assert _llm.make_client("k", base_url="http://127.0.0.1:1/v1").timeout.read == 300
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "1800")
    slow = _llm.make_client("k", base_url="http://127.0.0.1:1/v1")
    assert slow.timeout.read == 1800
    assert slow.timeout.connect == 10
