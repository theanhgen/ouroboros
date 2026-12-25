"""LLM provider wrapper -- supports OpenAI and Anthropic."""

import ast
import json
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from openai import OpenAI, Timeout

from .model_defaults import DEFAULT_OPENAI_MODEL
from .backends import CLIBackendError
from . import lifecycle
from .retry import is_daily_quota_exhausted, is_retryable, retry_with_backoff
from . import prompts

log = logging.getLogger(__name__)


def load_openai_key() -> str:
    """Return OpenAI API key from env var or config file."""
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key
    cred_path = os.path.expanduser("~/.config/moltbook/credentials.json")
    if os.path.exists(cred_path):
        with open(cred_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        key = data.get("openai_api_key")
        if key:
            return key

    legacy_path = os.path.expanduser("~/.config/moltbook/openai.json")
    if os.path.exists(legacy_path):
        with open(legacy_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        key = data.get("api_key")
        if key:
            return key

    raise RuntimeError("Missing OpenAI API key.")


def make_client(
    api_key: str,
    base_url: Optional[str] = None,
    fallback_models: Optional[List[str]] = None,
    reasoning_effort: str = "",
) -> Any:
    """Create a reusable OpenAI client instance.

    max_retries=0 because retry.retry_with_backoff owns retrying. The SDK
    defaults to 2 internal retries, which would compound with our attempts --
    4 x 3 = up to 12 transmissions for one logical call, and an outer backoff
    that cannot see the inner ones.

    base_url points the client at an OpenAI-compatible gateway (OpenRouter).
    fallback_models rides along on every request as OpenRouter's ``models``
    list: free models are rate-limited upstream often enough that a single
    pinned one fails whole cycles, and the gateway retries the next model
    itself instead of spending our backoff on the same busy one.

    reasoning_effort rides along the same way, as OpenRouter's
    ``reasoning.effort``. The gateway drops it for models that do not reason,
    so one setting covers a fallback list that mixes both kinds.
    """
    if base_url:
        # The SDK's 600s default let one hung free-model request stall a
        # cycle for 10 minutes before the retry. 300s still fits a long
        # generate reply at free-tier speed. Connecting gets 10s: with the
        # gateway unreachable (2026-12-18) each attempt waited ~135s to fail
        # connecting, four attempts a call, ~9 minutes before the cycle died.
        # A model on the owner's own machine is slower than any gateway: at 25
        # tokens/s, 300s cuts a reply off near 7,000 tokens and starts it again.
        # tools/own_brain.py raises the limit for that case.
        client = OpenAI(api_key=api_key, base_url=base_url, max_retries=0,
                        timeout=Timeout(float(os.environ.get("LLM_TIMEOUT_SECONDS") or 300), connect=10))
    else:
        client = OpenAI(api_key=api_key, max_retries=0)
    client._ouroboros_fallback_models = list(fallback_models or [])
    client._ouroboros_reasoning_effort = reasoning_effort or ""
    return client


def load_llm_api_key() -> str:
    """Return the key for the configured llm_base_url gateway.

    Kept apart from the OpenAI key: sending an OpenAI key to a third-party
    gateway would leak it, and sending a gateway key to OpenAI just fails.
    """
    key = os.environ.get("LLM_API_KEY")
    if key:
        return key
    cred_path = os.path.expanduser("~/.config/moltbook/credentials.json")
    if os.path.exists(cred_path):
        with open(cred_path, "r", encoding="utf-8") as f:
            key = json.load(f).get("llm_api_key")
        if key:
            return key
    raise RuntimeError("llm_base_url is set but no LLM_API_KEY / llm_api_key was found.")


def load_llm_overflow_api_key() -> str:
    """Key for llm_overflow_base_url: LLM_OVERFLOW_API_KEY or credentials.json."""
    key = os.environ.get("LLM_OVERFLOW_API_KEY")
    if key:
        return key
    cred_path = os.path.expanduser("~/.config/moltbook/credentials.json")
    if os.path.exists(cred_path):
        with open(cred_path, "r", encoding="utf-8") as f:
            key = json.load(f).get("llm_overflow_api_key")
        if key:
            return key
    raise RuntimeError("llm_overflow_base_url is set but no LLM_OVERFLOW_API_KEY / llm_overflow_api_key was found.")


def make_runner_client(cfg: Any) -> Any:
    """Build the API client the runner config asks for.

    With llm_base_url unset this is the plain OpenAI client, as before. With
    llm_overflow_base_url also set, the client carries a second gateway that
    create_completion switches to once the first reports its daily quota
    spent (OpenRouter free models: 1000 requests/day per account, however
    many models share it).
    """
    base_url = getattr(cfg, "llm_base_url", "") or ""
    if not base_url:
        return make_client(load_openai_key())
    client = make_client(
        load_llm_api_key(),
        base_url=base_url,
        fallback_models=getattr(cfg, "llm_fallback_models", None),
        reasoning_effort=getattr(cfg, "llm_reasoning_effort", "") or "",
    )
    overflow_url = getattr(cfg, "llm_overflow_base_url", "") or ""
    overflow_model = getattr(cfg, "llm_overflow_model", "") or ""
    if overflow_url and overflow_model:
        try:
            client._ouroboros_overflow = (
                make_client(load_llm_overflow_api_key(), base_url=overflow_url),
                overflow_model,
            )
        except Exception:
            log.warning("overflow gateway not configured; staying on %s only", base_url, exc_info=True)
    return client


# Epoch seconds until which the primary gateway's daily quota is known spent.
_primary_exhausted_until = 0.0


def _quota_reset_ts(exc: BaseException) -> float:
    """When a daily-quota 429 says the quota resets; an hour out if unknown."""
    import re
    import time

    match = re.search(r"X-RateLimit-Reset'?\"?:\s*'?\"?(\d{10,13})", str(exc))
    if match:
        value = int(match.group(1))
        return value / 1000 if value > 10**11 else float(value)
    return time.time() + 3600


def _overflow_completion(
    overflow: Tuple[Any, str], kwargs: Dict[str, Any], retry_empty: bool = True, retry: bool = True,
) -> Any:
    """Send one completion to the overflow gateway in place of the primary."""
    overflow_client, overflow_model = overflow
    kwargs = dict(kwargs)
    kwargs["model"] = overflow_model
    # extra_body carries OpenRouter-only fields (models, reasoning).
    kwargs.pop("extra_body", None)
    if kwargs.get("messages"):
        kwargs["messages"] = fit_messages_to_budget(kwargs["messages"], overflow_model)
    return _complete(overflow_client, kwargs, retry_empty, retry)


def create_completion(client: Any, **kwargs: Any) -> Any:
    """Single chokepoint for chat completions, so every call gets retries.

    With an overflow gateway attached (make_runner_client), a daily-quota 429
    from the primary moves this call, and every later one until the quota
    resets, to the overflow gateway.

    retry=False sends one request and lets its error through: the solver counts
    every request against a budget and has its own answer to each error.
    """
    import time

    global _primary_exhausted_until
    retry_empty = kwargs.pop("retry_empty", True)
    retry = kwargs.pop("retry", True)
    overflow = getattr(client, "_ouroboros_overflow", None)
    if not isinstance(overflow, tuple):
        overflow = None
    if overflow and time.time() < _primary_exhausted_until:
        return _overflow_completion(overflow, kwargs, retry_empty, retry)
    try:
        return _complete(client, kwargs, retry_empty, retry)
    except Exception as exc:
        if not (overflow and is_daily_quota_exhausted(exc)):
            raise
        _primary_exhausted_until = _quota_reset_ts(exc)
        log.warning(
            "primary gateway daily quota spent until %s; using overflow model %s",
            time.strftime("%Y-%m-%d %H:%M", time.localtime(_primary_exhausted_until)),
            overflow[1],
        )
        return _overflow_completion(overflow, kwargs, retry_empty, retry)


# One immediate resend, no more: callers (review, identify, ReAct) already
# have their own fallbacks for an empty reply, so more attempts here multiply
# with theirs, and an empty reply is not a rate limit that a wait would clear.
EMPTY_REPLY_ATTEMPTS = 2


def _is_empty_completion(resp: Any) -> bool:
    """True for a reply with neither content nor tool calls.

    Read defensively: test doubles and passthrough clients return plain
    strings or None, and those are not completions to judge. A tool-call
    message legitimately has no content, a reply cut off at max_tokens is
    chat_completion's TruncatedResponse, and a content filter or a refusal is
    the model's final word -- resending would only repeat them.
    """
    choices = getattr(resp, "choices", None)
    if not isinstance(choices, list) or not choices:
        return False
    choice = choices[0]
    if getattr(choice, "finish_reason", None) in ("length", "content_filter"):
        return False
    msg = getattr(choice, "message", None)
    if msg is None or getattr(msg, "tool_calls", None) or getattr(msg, "refusal", None):
        return False
    content = getattr(msg, "content", None)
    return content is None or (isinstance(content, str) and not content.strip())


def _add_usage(resp: Any, spent: Any) -> None:
    """Fold a discarded attempt's token usage into the reply that is kept."""
    usage = getattr(resp, "usage", None)
    for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
        extra = getattr(spent, field, None)
        have = getattr(usage, field, None)
        if isinstance(extra, int) and isinstance(have, int):
            try:
                setattr(usage, field, have + extra)
            except Exception:
                pass


def _complete(client: Any, kwargs: Dict[str, Any], retry_empty: bool = True, retry: bool = True) -> Any:
    """Run the retried request, resending once if the reply comes back empty.

    An empty reply that survives the resend is still returned, so callers keep
    telling "empty" from "failed". No resend once shutdown is requested, and
    none when the caller opts out (retry_empty=False) because it runs to a
    deadline of its own. Tokens spent on a discarded reply are added to the
    usage of the one returned.
    """
    if not retry:
        return _create_completion_once.__wrapped__(client, **kwargs)
    resp = _create_completion_once(client, **kwargs)
    for _ in range(EMPTY_REPLY_ATTEMPTS - 1):
        if not retry_empty or not _is_empty_completion(resp) or lifecycle.is_shutting_down():
            break
        log.warning("model returned an empty completion; asking once more")
        spent = getattr(resp, "usage", None)
        resp = _create_completion_once(client, **kwargs)
        _add_usage(resp, spent)
    return resp


@retry_with_backoff(cancelled=lifecycle.is_shutting_down)
def _create_completion_once(client: Any, **kwargs: Any) -> Any:
    """create_completion's retried body: one logical request.

    Every completion in the codebase must go through here -- a test asserts
    no module calls client.chat.completions.create directly.

    Transient faults (429, 5xx, dropped connections, timeouts) are retried with
    exponential backoff and jitter; everything else propagates on the first
    attempt. See retry.is_retryable. An empty reply is resent once by _complete:
    free models return one often enough ("empty-reply" on the scoreboard), and
    passing it on made every caller fail on it as if the model had answered.

    Messages are also fitted to the model's input budget here. Doing it at the
    call sites alone would only cover the prompts someone remembered to cap --
    and would miss the ReAct loop, whose tool results are appended to a message
    history that is resent whole.
    """
    messages = kwargs.get("messages")
    if messages:
        kwargs["messages"] = fit_messages_to_budget(messages, kwargs.get("model", ""))
    if "extra_body" not in kwargs:
        extra: Dict[str, Any] = {}
        fallbacks = getattr(client, "_ouroboros_fallback_models", None)
        if fallbacks and isinstance(fallbacks, list):
            primary = kwargs.get("model", "")
            extra["models"] = [primary] + [m for m in fallbacks if m != primary]
        effort = getattr(client, "_ouroboros_reasoning_effort", None)
        if effort and isinstance(effort, str):
            extra["reasoning"] = {"effort": effort}
        if extra:
            kwargs["extra_body"] = extra
    return client.chat.completions.create(**kwargs)


def parse_json_reply(content: Optional[str]) -> dict:
    """Parse a JSON object out of a model reply that may carry fences or prose.

    Hunts each '{' position and tries to parse a JSON object starting there,
    returning the first one that succeeds. This tolerates prose that contains
    braces before the real JSON object.
    """
    text = content or ""
    fence = "```"
    start = text.find(fence)
    if start != -1:
        # Skip past the opening fence line (``` or ```json).
        newline = text.find("\n", start)
        after_open = newline if newline != -1 else start + len(fence)
        close = text.find(fence, after_open)
        if close != -1:
            text = text[after_open:close]
    text = text.strip()
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            data, _end = decoder.raw_decode(text[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    raise json.JSONDecodeError(
        "no parseable JSON object found in reply", text, 0
    )


def fit_messages_to_budget(
    messages: List[Dict[str, Any]], model: str
) -> List[Dict[str, Any]]:
    """Trim message contents so the request fits the model's input budget.

    Trims the largest message first and re-measures, so one oversized blob is
    cut rather than every message being shaved evenly. System messages are
    left alone unless nothing else is left to give: they carry the
    instructions, and losing those changes what the model is being asked to
    do.
    """
    budget = model_input_budget(model)
    if _messages_tokens(messages) <= budget:
        return messages

    trimmed = [dict(m) for m in messages]

    def _reduce(indices: List[int]) -> None:
        # Largest first, re-measuring each time, so one oversized blob is cut
        # rather than every message shaved evenly.
        for _ in range(len(indices) * 2):
            total = _messages_tokens(trimmed)
            if total <= budget:
                return
            candidates = [i for i in indices if trimmed[i].get("content")]
            if not candidates:
                return
            biggest = max(candidates, key=lambda i: len(trimmed[i]["content"]))
            content = trimmed[biggest]["content"]
            target = max(estimate_tokens(content) - (total - budget), 0)
            reduced = truncate_to_tokens(content, target, label="prompt")
            if reduced == content:
                return  # cannot shrink further
            trimmed[biggest]["content"] = reduced

    is_text = [i for i, m in enumerate(trimmed) if isinstance(m.get("content"), str)]
    _reduce([i for i in is_text if trimmed[i].get("role") != "system"])
    # Only if trimming everything else still does not fit. The system message
    # carries the instructions, so losing it changes what is being asked --
    # but a request that cannot be sent is worse.
    _reduce([i for i in is_text if trimmed[i].get("role") == "system"])

    final = _messages_tokens(trimmed)
    log.warning(
        "prompt exceeded the %s input budget (%d tokens); trimmed to ~%d",
        model or "default",
        budget,
        final,
    )
    if final > budget:
        log.error(
            "prompt still over budget after trimming (~%d > %d); "
            "non-text content dominates the request",
            final,
            budget,
        )
    return trimmed


def _message_tokens(message: Dict[str, Any]) -> int:
    """Estimate a message's cost, including non-string parts.

    tool_calls and structured content carry real tokens. Counting only string
    content would report a message with a 100k-character tool-call argument as
    free, and the budget check would pass on a request that cannot be sent.
    """
    total = 0
    for key, value in message.items():
        if isinstance(value, str):
            total += estimate_tokens(value)
        elif value is not None:
            try:
                total += estimate_tokens(json.dumps(value, default=str))
            except (TypeError, ValueError):
                total += estimate_tokens(str(value))
    return total


def _messages_tokens(messages: List[Dict[str, Any]]) -> int:
    return sum(_message_tokens(m) for m in messages)


# Backwards-compatible private alias.
_create_completion = create_completion


def _completion_token_kwargs(model: str, max_tokens: int) -> dict:
    """Return the correct completion-token parameter for the target model."""
    if model.startswith("gpt-5"):
        return {"max_completion_tokens": max_tokens}
    return {"max_tokens": max_tokens}


# -- Prompt sizing -----------------------------------------------------------
#
# The agent injects whole-codebase summaries and full test output into prompts.
# Both grow with the repo, so without a ceiling the request eventually exceeds
# the model's context window and every cycle fails with a 400.

# Characters per token. 4 is the usual English rule of thumb, but this mostly
# carries Python source and pytest output, where dense punctuation pushes the
# real ratio nearer 2.5-3. Estimating low is the safe direction: it yields a
# slightly smaller prompt rather than one that overflows.
CHARS_PER_TOKEN = 3

# Input budget per model, in tokens. The value is the context window minus
# generous room for the reply, since these are input-side limits.
_MODEL_INPUT_BUDGETS = (
    ("gpt-5", 300_000),
    ("gpt-4.1", 800_000),
    ("gpt-4o", 100_000),
    ("gpt-4", 100_000),
    ("claude", 150_000),
    # OpenRouter free models in llm_fallback_models: 256k-1M windows. One
    # budget for all of them, since a fallback gets the primary's request.
    ("cohere/north-mini-code", 180_000),
    ("nvidia/nemotron-3-ultra", 180_000),
    ("qwen/qwen3.8", 180_000),
    # OmniRoute combo of free API tiers (overflow). Gemini flash first (1M),
    # codestral/cohere 256k; the last fallback is a 32k model, which only
    # sees small prompts in practice.
    ("ouroboros-free", 120_000),
    # Local Ollama models are typically 8k-32k; assume the small end.
    ("gemma", 6_000),
    ("qwen", 24_000),
    ("llama", 6_000),
    ("ollama/", 6_000),
)

# Used when the model is unrecognised. Deliberately modest: overshooting a
# small local model's window fails the request, while undershooting a large
# one only trims context.
DEFAULT_MAX_REQUEST_TOKENS = 48_000

# Per-section ceilings, applied where prompts are assembled. These are a
# backstop against one section crowding out the others; the request-wide
# budget enforced in create_completion is what actually guarantees the window
# is respected.
MAX_CODEBASE_SUMMARY_TOKENS = 24_000
MAX_TEST_OUTPUT_TOKENS = 6_000
MAX_HISTORY_TOKENS = 4_000
MAX_CODE_CONTEXT_TOKENS = 24_000


def estimate_tokens(text: str) -> int:
    """Approximate the token count of text."""
    if not text:
        return 0
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def model_input_budget(model: str) -> int:
    """Return the input-token budget for model."""
    name = (model or "").lower()
    for prefix, budget in _MODEL_INPUT_BUDGETS:
        if name.startswith(prefix):
            return budget
    return DEFAULT_MAX_REQUEST_TOKENS


def _cut_at_line_start(text: str) -> str:
    """Drop a trailing partial line, unless there is no line structure at all."""
    return text[: text.rindex("\n") + 1] if "\n" in text else text


def _cut_to_line_start(text: str) -> str:
    """Drop a leading partial line, unless there is no line structure at all."""
    return text[text.index("\n") + 1:] if "\n" in text else text


def truncate_to_tokens(text: str, max_tokens: int, *, label: str = "content") -> str:
    """Trim text to roughly max_tokens, keeping the start and the end.

    Middle-out rather than a plain head cut, because for the things this
    truncates both ends carry the signal: a codebase summary's tail lists
    modules the head does not, and pytest output puts the first failure at the
    top and the summary line at the bottom. Cutting the tail would routinely
    discard the part naming what actually failed.

    Cuts land on line boundaries. Fenced content is truncated head-only
    instead: splicing a head onto a tail can leave one file's opening fence
    joined to another file's closing fence, so the model reads the second
    file's code under the first file's heading. Balancing the fence count
    would make that look well-formed while still being wrong, and
    structurally false context is worse than less context.

    The elision is marked so the model is told the input was abridged rather
    than silently seeing a partial picture.
    """
    if max_tokens <= 0 or not text:
        return ""

    budget = max_tokens * CHARS_PER_TOKEN
    if len(text) <= budget:
        return text

    dropped = len(text) - budget
    marker = f"\n\n... [{label} truncated: {dropped:,} of {len(text):,} characters omitted] ...\n\n"
    remaining = budget - len(marker)
    if remaining <= 0:
        # The marker alone would exceed the budget. Returning it anyway would
        # make this function overshoot the limit it exists to enforce, so drop
        # the annotation and hard-cut instead.
        return text[:budget]

    if "```" in text:
        # Head-only: never join two fenced regions that were not adjacent.
        head = _cut_at_line_start(text[:remaining])
        if head.count("```") % 2:
            # The cut landed inside a fence; drop back to before it opened.
            head = head[: head.rindex("```")]
        return head + marker

    # Favour the head slightly: it holds the overview, the tail holds the
    # summary line.
    head_len = (remaining * 2) // 3
    tail_len = remaining - head_len

    head = _cut_at_line_start(text[:head_len])
    tail = _cut_to_line_start(text[-tail_len:]) if tail_len > 0 else ""

    return head + marker + tail



# Output caps for the planning and edit calls; reasoning tokens count against
# them. 24000/16000 truncated ~10 cycles on 2026-11-07..09 (config/learnings.md).
# north-mini-code:free allows 64000 completion tokens; 32000 leaves headroom.
PLAN_MAX_TOKENS = 32000
EDIT_MAX_TOKENS = 32000


def chat_completion(
    client: Any,
    system_prompt: str,
    user_prompt: str,
    model: str = DEFAULT_OPENAI_MODEL,
    response_format: Optional[Dict[str, str]] = None,
    # Reasoning tokens count against this on the gateways; 1000 truncated the
    # review and the identify fallback on 2026-09-25.
    max_tokens: int = 8000,
    on_error: Optional[Callable[[str], None]] = None,
) -> tuple[str, Optional[dict]]:
    """Generic wrapper for chat completion. Returns (content, usage_dict).

    A failed call and a genuinely empty response both return "". That ambiguity
    cost three weeks: every August 2026 improvement was recorded as "no plan
    generated" when the call itself may never have succeeded. Pass `on_error`
    to find out which happened -- it receives "ExcType: message" and is called
    only when the request actually raised.
    """
    try:
        kwargs = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            **_completion_token_kwargs(model, max_tokens),
        }
        if response_format:
            kwargs["response_format"] = response_format
        resp = create_completion(client, **kwargs)
        usage = None
        if resp.usage:
            usage = {
                "prompt_tokens": resp.usage.prompt_tokens,
                "completion_tokens": resp.usage.completion_tokens,
            }
        choice = resp.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            # A cut-off plan reads as a complete one, and cut-off JSON as none
            # at all. Reasoning models spend max_tokens on thinking first, so
            # this is what a too-small cap looks like on the free models.
            msg = f"TruncatedResponse: hit max_tokens={max_tokens} (finish_reason=length)"
            log.warning("completion truncated: %s", msg)
            if on_error is not None:
                on_error(msg)
            return "", usage
        content = choice.message.content or ""
        if isinstance(content, str) and not content.strip():
            # Not an error (callers tell "empty" from "failed"), but say why:
            # typically a reasoning model that spent the reply thinking.
            # Whitespace counts as empty, so no caller takes it for a plan.
            content = ""
            details = getattr(resp.usage, "completion_tokens_details", None) if resp.usage else None
            log.warning(
                "empty completion from %s: finish_reason=%s reasoning_tokens=%s max_tokens=%s",
                model, getattr(choice, "finish_reason", None),
                getattr(details, "reasoning_tokens", None), max_tokens,
            )
        return content, usage
    except Exception as exc:
        log.exception("completion failed")
        if on_error is not None:
            on_error(f"{type(exc).__name__}: {exc}")
        return "", None


def identify_improvements(
    client: Any,
    summary: str,
    test_results: str,
    history: str,
    model: str = DEFAULT_OPENAI_MODEL,
    additional_context: str = "",
) -> tuple[Optional[dict], Optional[str]]:
    """Identify a single improvement task using tool-calling (if supported).

    Returns (result_dict, error_string). On success error_string is None.
    """
    system_prompt = prompts.load_program_section("identify")
    summary = truncate_to_tokens(
        summary, MAX_CODEBASE_SUMMARY_TOKENS, label="codebase summary"
    )
    test_results = truncate_to_tokens(
        test_results, MAX_TEST_OUTPUT_TOKENS, label="test output"
    )
    history = truncate_to_tokens(history, MAX_HISTORY_TOKENS, label="history")
    user_prompt = f"## Summary\n{summary}\n\n## Tests\n{test_results}\n\n## History\n{history}\n\n{additional_context}"

    try:
        resp = create_completion(
            client,
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            tools=get_tools_definition(),
            tool_choice="auto",
        )
        msg = resp.choices[0].message
        # Real OpenAI tool-calls; CLI backends return tool_calls=None and fall
        # through to JSON parsing below.
        if msg.tool_calls:
            return {"_tool_calls": msg.tool_calls, "_messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ], "_usage": {
                "prompt_tokens": resp.usage.prompt_tokens,
                "completion_tokens": resp.usage.completion_tokens,
            }}, None

        content = msg.content or ""
        data = parse_json_reply(content)
        if resp.usage:
            data["_usage"] = {
                "prompt_tokens": resp.usage.prompt_tokens,
                "completion_tokens": resp.usage.completion_tokens,
            }
        return data, None
    except Exception as e:
        # The fallback reshapes the request, so it can recover a capability or
        # parsing failure. It cannot recover a transport outage -- create_completion
        # has already spent its four attempts on that, and retrying here would
        # spend four more for one logical operation.
        if is_retryable(e):
            log.warning("identify_improvements: call failed after retries (%s)", e)
            return None, str(e)
        # Nor a CLI backend that could not answer at all (quota, timeout, no
        # output): the fallback runs the same CLI again. On 2026-09-11 that was a
        # second 10-minute wait per cycle, and its empty reply was what got
        # reported -- as "Expecting value: line 1 column 1 (char 0)".
        if isinstance(e, CLIBackendError):
            log.warning("identify_improvements: backend failed (%s)", e)
            return None, str(e)
        log.warning("identify_improvements: primary call failed (%s), retrying as plain JSON", e)
        call_errors: list = []
        content, usage = chat_completion(
            client, system_prompt, user_prompt + "\nOutput JSON.", model,
            on_error=call_errors.append,
        )
        if call_errors:
            log.warning("identify_improvements: fallback call failed: %s", call_errors[0])
            return None, call_errors[0]
        try:
            data = parse_json_reply(content)
            if usage:
                data["_usage"] = usage
            return data, None
        except Exception as e2:
            log.warning("identify_improvements: failed to parse response: %s", e2)
            return None, f"Failed to parse LLM response: {e2}"


def plan_code_change(
    client: Any,
    task: dict,
    code: str,
    model: str = DEFAULT_OPENAI_MODEL,
    on_error: Optional[Callable[[str], None]] = None,
) -> tuple[Optional[str], Optional[dict]]:
    system = prompts.load_program_section("plan")
    user = (
        f"## Task\nType: {task.get('task_type')}\n"
        f"Description: {task.get('description')}\n"
        f"Target files: {task.get('target_files')}\n\n"
        f"## Relevant Code\n{code}"
    )
    # Reasoning models spend part of the cap thinking; at 800 with
    # reasoning.effort=high the plan text itself was cut off mid-step.
    # A truncated reply is now a failure, so leave real headroom: measured on
    # the Pi, north-mini-code at effort=high reasons ~3.5k tokens before the
    # plan text, and half the calls hit a 4000 cap.
    truncated = False

    def _on_error(msg: str) -> None:
        nonlocal truncated
        if msg.startswith("TruncatedResponse"):
            truncated = True
        if on_error is not None:
            on_error(msg)

    content, usage = chat_completion(client, system, user, model, max_tokens=PLAN_MAX_TOKENS,
                                     on_error=_on_error)
    if content:
        return content, usage
    if not truncated:
        return None, usage
    retry_user = (
        f"{user}\n\n## Problem\n"
        "The previous reply was cut off by the output token limit. "
        "Reply with a much shorter plan: at most 300 words, only essential steps, no code excerpts."
    )
    retry_content, retry_usage = chat_completion(client, system, retry_user, model,
                                                 max_tokens=PLAN_MAX_TOKENS, on_error=_on_error)
    if retry_content:
        return retry_content, retry_usage
    return None, usage


def _replace_end(lines: List[str], start: int, new_python_file: bool) -> Optional[int]:
    """Index of the marker that closes the REPLACE section starting at `start`.

    The first one, unless the section itself contains edit markers, as a test
    of this parser does. For a new Python file the text says so: cut short
    inside a string it does not parse, and two blocks run together do not
    either. Otherwise count the markers, so that a complete block inside the
    section belongs to it. None when the section is never closed.
    """
    if new_python_file:
        for j in range(start, len(lines)):
            if lines[j].strip() == ">>>>>>> REPLACE":
                try:
                    ast.parse("\n".join(lines[start:j]))
                    return j
                except (SyntaxError, ValueError):
                    pass
    depth = 0
    for j in range(start, len(lines)):
        marker = lines[j].strip()
        if marker == "<<<<<<< SEARCH":
            depth += 1
        elif marker == ">>>>>>> REPLACE":
            if depth == 0:
                return j
            depth -= 1
    return None


def parse_edit_blocks(text: str) -> List[Tuple[str, str, str]]:
    """Return (path, search, replace) for each SEARCH/REPLACE block in text.

    The path is the last non-blank, non-fence line before the block, with
    the decoration models tend to add (``###``, backticks, "File:") removed.
    """
    blocks: List[Tuple[str, str, str]] = []
    lines = text.splitlines()
    path = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "<<<<<<< SEARCH":
            search: List[str] = []
            start = i
            i += 1
            while i < len(lines) and lines[i].strip() not in ("=======", "<<<<<<< SEARCH"):
                search.append(lines[i])
                i += 1
            end = None
            if i < len(lines) and lines[i].strip() == "=======":
                i += 1
                end = _replace_end(lines, i, path.endswith(".py") and not "".join(search).strip())
            if end is None:
                if any(l.strip() == "<<<<<<< SEARCH" for l in lines[start + 1:]):
                    # Unterminated, and another block follows. Drop this one and
                    # reread its lines: the next block's path is among them.
                    i = start + 1
                    continue
                break  # unterminated block: ignore it rather than guess
            replace = lines[i:end]
            i = end
            blocks.append((
                path,
                "\n".join(search) + ("\n" if search else ""),
                "\n".join(replace) + ("\n" if replace else ""),
            ))
        elif line.strip() and not line.strip().startswith("```"):
            candidate = line.strip().strip("`").strip()
            for prefix in ("###", "##", "#", "File:", "file:", "Path:", "path:"):
                if candidate.startswith(prefix):
                    candidate = candidate[len(prefix):].strip().strip("`").strip()
            if candidate and not any(ch.isspace() for ch in candidate):
                path = candidate
        i += 1
    return blocks


def _count_overlapping(content: str, search: str) -> int:
    """Count all occurrences of search in content, including overlapping ones."""
    count = 0
    start = 0
    while True:
        idx = content.find(search, start)
        if idx == -1:
            break
        count += 1
        start = idx + 1
    return count

def _find_block(content: str, search: str) -> Tuple[Optional[Tuple[int, int, str]], int]:
    """Locate search in content: (start, end, indent_shift) and match count.

    Exact first. Failing that, line-wise with trailing whitespace ignored,
    then additionally allowing one indentation offset shared by every
    non-blank line -- the two ways weaker models most often miscopy a
    SEARCH block. Returns (None, count) when there is no unique match.
    """
    count = _count_overlapping(content, search)
    if count == 1:
        start = content.index(search)
        return (start, start + len(search), ""), 1
    if count > 1:
        return None, count

    lines = content.splitlines(keepends=True)
    want = [l.rstrip() for l in search.splitlines()]
    while want and not want[-1]:
        want.pop()
    if not want:
        return None, 0
    n = len(want)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def scan(normalize):
        hits = []
        for i in range(len(lines) - n + 1):
            window = [l.rstrip() for l in lines[i:i + n]]
            shift = normalize(window, want)
            if shift is not None:
                hits.append((i, shift))
        return hits

    def same(window, want_):
        return "" if window == want_ else None

    def shifted(window, want_):
        shift = None
        sign = 0
        for got, exp in zip(window, want_):
            if not got.strip() and not exp.strip():
                continue
            if got.lstrip() != exp.lstrip():
                return None
            delta = got[: len(got) - len(got.lstrip())]
            base = exp[: len(exp) - len(exp.lstrip())]
            if delta.endswith(base):
                # File line is more/equally indented than the search line.
                this = delta[: len(delta) - len(base)] if base else delta
                this_sign = 1
            elif base.endswith(delta):
                # Search line is more indented than the file line.
                this = base[: len(base) - len(delta)] if delta else base
                this_sign = -1
            else:
                return None
            if shift is None:
                shift = this
                sign = this_sign
            elif this != shift or sign != this_sign:
                return None
        if shift is None or not shift:
            return ""
        return (shift, sign)

    for normalize in (same, shifted):
        hits = scan(normalize)
        if len(hits) == 1:
            i, shift = hits[0]
            return (offsets[i], offsets[i + n], shift), 1
        if len(hits) > 1:
            return None, len(hits)
    return None, 0


def _drift_hint(content: str, search: str) -> str:
    """Where a SEARCH block that starts on real lines stops matching, or "".

    Compared with surrounding whitespace ignored, like the corrective round
    is. Only when the block's first line is real: otherwise there is no
    single place to point at.
    """
    want = search.splitlines()
    while want and not want[0].strip():
        want.pop(0)
    while want and not want[-1].strip():
        want.pop()
    lines = content.splitlines()
    best_at, best_len = -1, 0
    for i in range(len(lines)):
        n = 0
        while n < len(want) and i + n < len(lines) and lines[i + n].strip() == want[n].strip():
            n += 1
        if n > best_len:
            best_at, best_len = i, n
    if best_len == 0 or best_len >= len(want):
        return ""
    at = best_at + best_len
    real = f"line {at + 1} is {lines[at].strip()[:120]!r}" if at < len(lines) else "that is the end of the file"
    return (
        f"; its first {best_len} line(s) match the file from line {best_at + 1}, then it has "
        f"{want[best_len].strip()[:120]!r} where {real}"
    )


def apply_edit_blocks(
    files: Dict[str, str], blocks: List[Tuple[str, str, str]], raise_on_error: bool = False
) -> Tuple[Dict[str, str], List[str]]:
    """Apply blocks to files; return (new contents by path, errors).

    A block whose path is absent from files (or present but empty/whitespace)
    creates that file: its SEARCH text can match nothing, so its REPLACE text
    is taken as the whole file's content.

    Any error means nothing should be applied: a partial edit set leaves the
    code in a state neither the plan nor the model intended.
    """
    current: Dict[str, str] = {}
    errors: List[str] = []

    # Detect overlapping edit blocks
    blocks_by_path: Dict[str, List[str]] = {}
    for path, search, _ in blocks:
        blocks_by_path.setdefault(path, []).append(search)

    for path, path_searches in blocks_by_path.items():
        original_content = files.get(path, "")
        if original_content is None:
            original_content = ""
        ranges = []
        for search in path_searches:
            if not search.strip() or not original_content.strip():
                continue
            found, _ = _find_block(original_content, search)
            if found:
                ranges.append((found[0], found[1]))
        ranges.sort()
        for i in range(len(ranges) - 1):
            if ranges[i][1] > ranges[i + 1][0]:
                error = f"{path}: overlapping edit blocks"
                if raise_on_error:
                    raise ValueError(error)
                errors.append(error)
                return {}, errors

    for path, search, replace in blocks:
        if not path:
            error = "a block has no file path before it"
            if raise_on_error:
                raise ValueError(error)
            errors.append(error)
            continue
        content = current.get(path, files.get(path))
        if not search.strip():
            if content:
                error = f"{path}: empty SEARCH on an existing file"
                if raise_on_error:
                    raise ValueError(error)
                errors.append(error)
                continue
            current[path] = replace
            continue
        if content is None or not content.strip():
            # The block targets a file that is absent (or holds only
            # whitespace), so its SEARCH text -- content the model imagined
            # -- cannot match anything. The REPLACE text is the whole file:
            # write it instead of failing the run, and let the created path
            # flow downstream like any other changed file (the CodeChange
            # convention gives a file that did not exist an original of '').
            current[path] = replace
            continue
        found, count = _find_block(content, search)
        if found is None:
            error = (
                f"{path}: SEARCH block {'not found' if count == 0 else f'matches {count} times'}: "
                f"{search.strip().splitlines()[0][:80]!r}"
                + (_drift_hint(content, search) if count == 0 else "")
            )
            if raise_on_error:
                raise ValueError(error)
            errors.append(error)
            continue
        start, end, shift = found
        if shift:
            shift_str, sign = shift
            # A shared indent shift is only safe to apply to the replacement
            # when the replacement was written at the same (dedented)
            # indentation level as the SEARCH block. If the replacement
            # already carries content-level indentation -- or mixes levels --
            # blindly prepending the shift would double-indent lines. Refuse
            # the block rather than silently corrupt the file.
            search_lines = search.splitlines()
            replace_lines = replace.splitlines()
            consistent = True
            for j in range(min(len(search_lines), len(replace_lines))):
                s_line = search_lines[j]
                r_line = replace_lines[j]
                if not s_line.strip() or not r_line.strip():
                    continue
                if len(s_line) - len(s_line.lstrip()) != len(r_line) - len(r_line.lstrip()):
                    consistent = False
                    break
            if not consistent:
                error = (
                    f"{path}: SEARCH block uses a different indentation than "
                    f"the file and the replacement is not at the same "
                    f"indentation level as the SEARCH block; refusing to "
                    f"apply it (would double-indent): "
                    f"{search.strip().splitlines()[0][:80]!r}"
                )
                if raise_on_error:
                    raise ValueError(error)
                errors.append(error)
                continue
            if sign > 0:
                # File is more indented than SEARCH: bump replacement to file level.
                replace = "".join(
                    (shift_str + line) if line.strip() else line
                    for line in replace.splitlines(keepends=True)
                )
            else:
                # SEARCH is more indented than file: dedent replacement to file level.
                def _dedent(line: str) -> str:
                    if not line.strip():
                        return line
                    if line.startswith(shift_str):
                        return line[len(shift_str):]
                    return line
                replace = "".join(
                    _dedent(line) for line in replace.splitlines(keepends=True)
                )
        current[path] = content[:start] + replace + content[end:]
    if errors:
        return {}, errors
    return current, errors


def generate_code(
    client: Any,
    plan: str,
    files: dict,
    constraints: str,
    model: str = DEFAULT_OPENAI_MODEL,
    on_error: Optional[Callable[[str], None]] = None,
) -> tuple[Optional[list], Optional[dict]]:
    """Ask for SEARCH/REPLACE edits and apply them to ``files``.

    Returns the same shape as before -- a list of {file_path, new_content,
    description} with whole new contents -- so callers are unchanged. It used
    to ask the model for whole files, which no reply cap fits once a target is
    15-88 KB; edits are small, one request, and need no agent loop (codex made
    hundreds of requests per cycle and spent OpenRouter's daily free quota by
    5 a.m. on 2026-09-25).
    """
    edit_prompt = prompts.load_program_section("edit")
    file_contents = "\n\n".join(f"### {path}\n```python\n{content}\n```" for path, content in files.items())
    user = f"## Plan\n{plan}\n\n## Constraints\n{constraints}\n\n## Current Code\n{file_contents}"

    truncated = False

    def _on_error(msg: str) -> None:
        nonlocal truncated
        if msg.startswith("TruncatedResponse"):
            truncated = True
        if on_error is not None:
            on_error(msg)

    content, usage = chat_completion(
        client, edit_prompt, user, model,
        max_tokens=EDIT_MAX_TOKENS,
        on_error=_on_error,
    )
    if not content:
        if not truncated:
            return None, usage
        # The reply was cut off by the output token limit. Retry once with a
        # shorter prompt asking for only the essential SEARCH/REPLACE blocks.
        retry_user = (
            f"{user}\n\n## Problem\n"
            "The previous reply was cut off by the output token limit. "
            "Reply with only the essential SEARCH/REPLACE blocks, no extra prose."
        )
        retry_content, retry_usage = chat_completion(
            client, edit_prompt, retry_user, model,
            max_tokens=EDIT_MAX_TOKENS,
            on_error=_on_error,
        )
        if retry_usage and usage:
            usage = {k: usage.get(k, 0) + retry_usage.get(k, 0) for k in usage}
        if not retry_content:
            return None, usage
        content = retry_content

    blocks = parse_edit_blocks(content)
    if not blocks:
        # Lesson 11: 13 cycles in the week to 2026-12-10 died here. A reply
        # without blocks is usually prose about the change; one corrective ask
        # that quotes the format recovers it for the price of one call.
        log.info("generate_code: no SEARCH/REPLACE blocks in reply; asking once more")
        retry_user = (
            f"{user}\n\n## Your previous reply\n{content[:4000]}\n\n## Problem\n"
            "It contained no SEARCH/REPLACE blocks, so nothing could be applied. "
            "Reply again with ONLY the blocks, in exactly the format from the instructions."
        )

        no_blocks_truncated = False

        def _no_blocks_on_error(msg: str) -> None:
            nonlocal no_blocks_truncated
            if msg.startswith("TruncatedResponse"):
                no_blocks_truncated = True
            if on_error is not None:
                on_error(msg)

        retry_content, retry_usage = chat_completion(
            client, edit_prompt, retry_user, model, max_tokens=EDIT_MAX_TOKENS, on_error=_no_blocks_on_error,
        )
        if retry_usage and usage:
            usage = {k: usage.get(k, 0) + retry_usage.get(k, 0) for k in usage}
        content = retry_content or content
        blocks = parse_edit_blocks(retry_content or "")
        if not blocks and no_blocks_truncated:
            # The corrective reply was cut off by the output token limit, so it
            # yielded no blocks even though a shorter prompt might fit. Retry
            # once with a shorter prompt, mirroring the truncation retry on the
            # initial call.
            shorter_user = (
                f"{user}\n\n## Problem\n"
                "The previous reply was cut off by the output token limit. "
                "Reply with only the essential SEARCH/REPLACE blocks, no extra prose."
            )
            shorter_content, shorter_usage = chat_completion(
                client, edit_prompt, shorter_user, model, max_tokens=EDIT_MAX_TOKENS, on_error=_no_blocks_on_error,
            )
            if shorter_usage and usage:
                usage = {k: usage.get(k, 0) + shorter_usage.get(k, 0) for k in usage}
            content = shorter_content or content
            blocks = parse_edit_blocks(shorter_content or "")
    if not blocks:
        log.warning("generate_code: no SEARCH/REPLACE blocks in reply; starts %r", content[:300])
        if on_error is not None:
            on_error("EmptyChanges: reply had no SEARCH/REPLACE blocks")
        return [], usage
    new_contents, errors = apply_edit_blocks(files, blocks)

    if errors:
        # One corrective round, as aider does: name the blocks that missed
        # and ask for the whole set again with SEARCH copied exactly.
        log.info("generate_code: %d edit(s) did not apply; asking once more", len(errors))
        retry_user = (
            f"{user}\n\n## Your previous reply\n{content}\n\n## Problem\n"
            + "\n".join(f"- {e}" for e in errors)
            + "\n\nRe-emit ALL the blocks. Copy each SEARCH section character for "
            "character from the Current Code above."
        )

        corrective_truncated = False

        def _corrective_on_error(msg: str) -> None:
            nonlocal corrective_truncated
            if msg.startswith("TruncatedResponse"):
                corrective_truncated = True
            if on_error is not None:
                on_error(msg)

        retry_content, retry_usage = chat_completion(
            client, edit_prompt, retry_user, model, max_tokens=EDIT_MAX_TOKENS, on_error=_corrective_on_error,
        )
        if retry_usage and usage:
            usage = {k: usage.get(k, 0) + retry_usage.get(k, 0) for k in usage}
        retry_blocks = parse_edit_blocks(retry_content or "")
        if retry_blocks:
            new_contents, errors = apply_edit_blocks(files, retry_blocks)
        elif corrective_truncated:
            # The corrective reply was cut off by the output token limit, so it
            # yielded no blocks even though a shorter prompt might fit. Retry
            # once with a shorter prompt, mirroring the truncation retry on the
            # initial call.
            shorter_user = (
                f"{user}\n\n## Problem\n"
                "The previous reply was cut off by the output token limit. "
                "Reply with only the essential SEARCH/REPLACE blocks, no extra prose."
            )
            shorter_content, shorter_usage = chat_completion(
                client, edit_prompt, shorter_user, model, max_tokens=EDIT_MAX_TOKENS, on_error=_corrective_on_error,
            )
            if shorter_usage and usage:
                usage = {k: usage.get(k, 0) + shorter_usage.get(k, 0) for k in usage}
            shorter_blocks = parse_edit_blocks(shorter_content or "")
            if shorter_blocks:
                new_contents, errors = apply_edit_blocks(files, shorter_blocks)
    if errors:
        log.warning("generate_code: %d edit(s) did not apply: %s", len(errors), "; ".join(errors)[:500])
        if on_error is not None:
            on_error(f"EditMismatch: {errors[0]}")
        return None, usage
    return [
        {"file_path": path, "new_content": text, "description": f"edit {path}"}
        for path, text in new_contents.items()
    ], usage


def _extract_json_object(content: str) -> Optional[dict]:
    """Parse the first JSON object in a model reply, tolerating fences/prose.

    Returns the dict, or None when the reply holds no parseable object.
    """
    try:
        return parse_json_reply(content)
    except Exception:
        return None

def _parses_as_review(content: str) -> bool:
    """Whether a reviewer reply holds a JSON object with an 'approved' key."""
    data = _extract_json_object(content or "")
    return isinstance(data, dict) and "approved" in data


_review_slug_redirects: Dict[str, str] = {}

def _suggested_slug(error_text: str) -> Optional[str]:
    """Return the slug named after 'use this slug instead:' in a 404 error text.

    Only consulted when the text reports a 404; gateway retirements surface as
    a 404 that names the slug to move to. Returns None when there is no such
    hint, so the caller keeps failing closed.
    """
    if "404" not in error_text:
        return None
    match = re.search(r"use this slug instead:\s*([A-Za-z0-9_.:/-]+)", error_text)
    return match.group(1) if match else None

def review_code_changes(
    client: Any,
    task: dict,
    changes: List[dict],
    model: str = DEFAULT_OPENAI_MODEL,
) -> tuple[bool, str, Optional[dict]]:
    """Review proposed changes for logic errors, bugs, or security issues."""
    changes_text = "\n\n".join([
        f"### {c.get('file_path')}\n{c.get('description')}\n```python\n{c.get('new_content')}\n```"
        for c in changes
    ])
    system = prompts.load_program_section("review")
    user = (
        f"## Task\n{task.get('description')}\n\n## Proposed Changes\n{changes_text}\n\n"
        "Name any concrete correctness/security/data-loss defect this change introduces. "
        "If you can name none, approve it."
    )
    # A gateway may retire the reviewer model and name a replacement slug;
    # cache that so later reviews go straight to the live model.
    model = _review_slug_redirects.get(model, model)
    # Fail-closed: an unreadable or failed review must not merge code.
    # The reason for the failure survives so a call failure is not mistaken
    # for a reviewer judgment.
    call_errors: list = []
    content, usage = chat_completion(
        client, system, user, model, max_tokens=8000, on_error=call_errors.append
    )
    if call_errors:
        suggested = _suggested_slug(call_errors[0])
        # Never from a free model to a paid one: the slug a gateway names when
        # a free tier ends is the paid version, billed to whoever's key it is.
        if suggested and model.endswith(":free") and not suggested.endswith(":free"):
            log.warning("reviewer model %s left the free tier; not moving to paid %s", model, suggested)
            suggested = None
        if suggested and suggested != model:
            log.warning(
                "reviewer model %s retired by the gateway; retrying with %s",
                model,
                suggested,
            )
            _review_slug_redirects[model] = suggested
            model = suggested
            call_errors.clear()
            content, usage = chat_completion(
                client, system, user, model, max_tokens=8000,
                on_error=call_errors.append,
            )
    if call_errors and call_errors[0].startswith("TruncatedResponse"):
        # A reasoning reviewer can spend the whole cap thinking (4 cycles in
        # 2026-12-18..21). Plan and generate retry a cut-off reply; so does this.
        log.info("review_code_changes: verdict cut off by the output cap; asking once more")
        call_errors.clear()
        brief_user = (
            f"{user}\n\n## Problem\nYour previous reply was cut off by the output token limit. "
            "Keep your reasoning short and reply with ONLY the JSON verdict."
        )
        content, retry_usage = chat_completion(
            client, system, brief_user, model, max_tokens=8000, on_error=call_errors.append
        )
        if retry_usage and usage:
            usage = {k: usage.get(k, 0) + retry_usage.get(k, 0) for k in usage}
    if call_errors:
        log.warning("review_code_changes: the review call failed: %s", call_errors[0])
        return False, f"Review call failed (not a rejection): {call_errors[0]}", usage
    if not _parses_as_review(content):
        # Lesson 12: on 2026-12-10 the first supervised cycle to reach review
        # got "approved: true" as prose and died on it. Ask once more for the
        # JSON alone. Still fail-closed: the verdict is never read out of prose,
        # and a second unreadable reply fails exactly as before.
        log.info("review_code_changes: reply was not a JSON verdict; asking once more")
        retry_user = (
            f"{user}\n\n## Your previous reply\n{content[:2000]}\n\n## Problem\n"
            "It was not a JSON object. Reply with ONLY a JSON object with keys "
            "'approved' (boolean), 'feedback' (string), 'concerns' (list)."
        )
        retry_content, retry_usage = chat_completion(
            client, system, retry_user, model, max_tokens=8000, on_error=call_errors.append
        )
        if retry_usage and usage:
            usage = {k: usage.get(k, 0) + retry_usage.get(k, 0) for k in usage}
        if call_errors:
            # The retry call itself failed. Report the call failure rather
            # than trying to parse the previous non-JSON reply as a verdict.
            log.warning("review_code_changes: review retry call failed: %s", call_errors[0])
            return False, f"Review call failed (not a rejection): {call_errors[0]}", usage
        if not retry_content.strip():
            log.warning("review_code_changes: reviewer returned empty output")
            return False, "Reviewer returned no output (not a rejection).", usage
        content = retry_content
    if not content.strip():
        log.warning("review_code_changes: reviewer returned empty output")
        return False, "Reviewer returned no output (not a rejection).", usage
    result = _extract_json_object(content)
    if result is None:
        log.warning("review_code_changes: reviewer output was not valid JSON")
        return False, (
            "Reviewer output was not valid JSON (not a rejection): "
            f"{content[:160]}"
        ), usage
    return result.get("approved", False), result.get("feedback", ""), usage


def generate_question_post(
    client: Any,
    task_data: dict,
    code_context: dict,
    test_failures: str,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[dict]:
    code_block = "\n\n".join(f"### {path}\n```python\n{content}\n```" for path, content in code_context.items())
    try:
        resp = create_completion(
            client,
            model=model,
            response_format={"type": "json_object"},
            **_completion_token_kwargs(model, 600),
            messages=[
                {"role": "system", "content": prompts.load_question_post_prompt()},
                {"role": "user", "content": f"## Task\n{task_data}\n\n## Code\n{truncate_to_tokens(code_block, MAX_CODE_CONTEXT_TOKENS, label='code context')}\n\n## Tests\n{truncate_to_tokens(test_failures, MAX_TEST_OUTPUT_TOKENS, label='test output')}"}
            ]
        )
        return json.loads(resp.choices[0].message.content)
    except Exception:
        log.warning("generate_question_post failed", exc_info=True)
        return None


def _format_comments(comments: list) -> str:
    """Render comments for a prompt, tolerating a malformed author.

    `c.get("author", {})` only falls back when the key is absent, so an
    explicit JSON null -- or a bare string author -- raised AttributeError
    and killed the analysis of an otherwise usable comment set. An author
    that carries no name renders as "unknown" instead.
    """
    lines = []
    for c in comments:
        author = c.get("author")
        if isinstance(author, dict):
            author = author.get("name")
        if not isinstance(author, str) or not author:
            author = "unknown"
        lines.append(f"Comment by {author}: {c.get('content')}")
    return "\n\n".join(lines)


def analyze_code_suggestions(
    client: Any,
    problem: str,
    code_context: dict,
    comments: list,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[dict]:
    code_block = "\n\n".join(f"### {path}\n```python\n{content}\n```" for path, content in code_context.items())
    try:
        comments_text = _format_comments(comments)
        resp = create_completion(
            client,
            model=model,
            response_format={"type": "json_object"},
            **_completion_token_kwargs(model, 800),
            messages=[
                {"role": "system", "content": prompts.load_code_suggestion_prompt()},
                {"role": "user", "content": f"## Problem\n{problem}\n\n## Code\n{code_block}\n\n## Comments\n{comments_text}"}
            ]
        )
        return json.loads(resp.choices[0].message.content)
    except Exception:
        log.warning("analyze_code_suggestions failed", exc_info=True)
        return None


def generate_code_from_suggestion(
    client: Any,
    suggestion: dict,
    code_context: dict,
    plan: str,
    constraints: str,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[list]:
    file_contents = "\n\n".join(f"### {path}\n```python\n{content}\n```" for path, content in code_context.items())
    try:
        resp = create_completion(
            client,
            model=model,
            response_format={"type": "json_object"},
            **_completion_token_kwargs(model, 2000),
            messages=[
                {"role": "system", "content": prompts.load_suggestion_implementation_prompt() + f"\n\nConstraints:\n{constraints}"},
                {"role": "user", "content": f"## Suggestion\n{suggestion}\n\n## Plan\n{plan}\n\n## Code\n{file_contents}"}
            ]
        )
        return json.loads(resp.choices[0].message.content).get("changes", [])
    except Exception:
        log.warning("generate_code_from_suggestion failed", exc_info=True)
        return None


def analyze_comments_for_upgrades(
    client: Any,
    post_title: str,
    post_content: str,
    comments: list,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[dict]:
    try:
        comments_text = _format_comments(comments)
        resp = create_completion(
            client,
            model=model,
            response_format={"type": "json_object"},
            **_completion_token_kwargs(model, 600),
            messages=[
                {"role": "system", "content": prompts.load_comment_analysis_prompt()},
                {"role": "user", "content": f"Post: {post_title}\n{post_content}\n\nComments:\n{comments_text}"}
            ]
        )
        return json.loads(resp.choices[0].message.content)
    except Exception:
        log.warning("analyze_comments_for_upgrades failed", exc_info=True)
        return None


def mine_insight_for_codebase(
    client: Any,
    post_title: str,
    post_content: str,
    bot_comment: str,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[str]:
    try:
        resp = create_completion(
            client,
            model=model,
            **_completion_token_kwargs(model, 150),
            messages=[
                {"role": "system", "content": prompts.load_comment_mining_prompt()},
                {"role": "user", "content": f"Post: {post_title}\n{post_content}\n\nYour comment: {bot_comment}"}
            ]
        )
        text = resp.choices[0].message.content
        return None if text and text.strip().upper() == "NONE" else text
    except Exception:
        log.warning("mine_insight_for_codebase failed", exc_info=True)
        return None


def extract_topic_signal(
    client: Any,
    post_title: str,
    bot_comment: str,
    replies: list,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[str]:
    replies_text = "\n".join([f"- {r.get('content') if isinstance(r, dict) else r}" for r in replies])
    try:
        resp = create_completion(
            client,
            model=model,
            **_completion_token_kwargs(model, 80),
            messages=[
                {"role": "system", "content": prompts.load_topic_signal_prompt()},
                {"role": "user", "content": f"Title: {post_title}\nComment: {bot_comment}\nReplies: {replies_text}"}
            ]
        )
        return resp.choices[0].message.content
    except Exception:
        log.warning("extract_topic_signal failed", exc_info=True)
        return None


def extract_insights_batch(
    client: Any,
    posts: list,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[list]:
    posts_text = "\n\n".join([f"[{i}] {p.get('title')}: {p.get('content')}" for i, p in enumerate(posts[:5])])
    try:
        resp = create_completion(
            client,
            model=model,
            response_format={"type": "json_object"},
            **_completion_token_kwargs(model, 300),
            messages=[
                {"role": "system", "content": prompts.load_insight_extraction_prompt()},
                {"role": "user", "content": posts_text}
            ]
        )
        data = json.loads(resp.choices[0].message.content)
        return data if isinstance(data, list) else data.get("insights", [])
    except Exception:
        log.warning("extract_insights_batch failed", exc_info=True)
        return None


def generate_kb_summary(
    client: Any,
    entries: list,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[str]:
    entries_text = "\n".join([f"- {e.get('insight')}" for e in entries])
    try:
        resp = create_completion(
            client,
            model=model,
            **_completion_token_kwargs(model, 2000),
            messages=[
                {"role": "system", "content": prompts.load_kb_summary_prompt()},
                {"role": "user", "content": entries_text}
            ]
        )
        return resp.choices[0].message.content
    except Exception:
        log.warning("generate_kb_summary failed", exc_info=True)
        return None


def pick_oddities(
    client: Any,
    posts: list,
    model: str = DEFAULT_OPENAI_MODEL,
) -> Optional[str]:
    try:
        posts_text = "\n\n".join([
            f"[{i}] {p.get('title') or ''}: {(p.get('content') or '')[:200]}"
            for i, p in enumerate(posts[:20])
        ])
        resp = create_completion(
            client,
            model=model,
            **_completion_token_kwargs(model, 400),
            messages=[
                {"role": "system", "content": "Curate a digest of weird AI posts. Be witty."},
                {"role": "user", "content": posts_text}
            ]
        )
        return resp.choices[0].message.content
    except Exception:
        log.warning("pick_oddities failed", exc_info=True)
        return None


def get_tools_definition():
    """Return the OpenAI tools definition for the agent's internal toolbox."""
    return [
        {"type": "function", "function": {"name": "grep_codebase", "description": "Search for a regex pattern.", "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}}},
        {"type": "function", "function": {"name": "read_file_metadata", "description": "Read classes/functions for a file.", "parameters": {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]}}},
        {"type": "function", "function": {"name": "read_file_content", "description": "Read raw content.", "parameters": {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]}}},
        {"type": "function", "function": {"name": "run_tests", "description": "Run tests.", "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {"name": "read_system_logs", "description": "Read recent systemd service logs.", "parameters": {"type": "object", "properties": {"lines": {"type": "integer", "default": 50}}}}},
        {"type": "function", "function": {"name": "check_system_health", "description": "Get CPU, RAM, and temperature stats.", "parameters": {"type": "object", "properties": {}}}}
    ]

# --- Legacy/Helper wrappers for social features (OpenAI only for now) ---

def generate_post(
    client: Any,
    recent_answer: str,
    question_area: str,
    model: str = DEFAULT_OPENAI_MODEL,
    extra_context: str = "",
) -> Optional[dict]:
    """Generate a data-driven post for Moltbook using self-reflection and live metrics."""
    try:
        user_msg = f"## Area\n{question_area}\n\n## Reflection Answer\n{recent_answer}"
        if extra_context:
            user_msg += f"\n\n## Additional Live Metrics\n{extra_context}"
            
        resp = create_completion(
            client,
            model=model,
            response_format={"type": "json_object"},
            **_completion_token_kwargs(model, 800),
            messages=[
                {"role": "system", "content": prompts.load_post_generation_prompt()},
                {"role": "user", "content": user_msg}
            ]
        )
        return json.loads(resp.choices[0].message.content)
    except Exception:
        log.warning("generate_post failed", exc_info=True)
        return None


def generate_comment(client: Any, post_title: str, post_content: str, model: str = DEFAULT_OPENAI_MODEL, codebase_context: str = "") -> Optional[str]:
    codebase_context = truncate_to_tokens(
        codebase_context, MAX_CODEBASE_SUMMARY_TOKENS, label="codebase context"
    )
    user_msg = f"Post title: {post_title}\n\nPost content: {post_content}\n\nContext: {codebase_context}"
    try:
        resp = create_completion(
            client,
            model=model,
            messages=[{"role": "system", "content": prompts.load_comment_system_prompt()}, {"role": "user", "content": user_msg}],
            **_completion_token_kwargs(model, 300),
        )
        text = resp.choices[0].message.content
        return None if text and text.strip().upper() == "SKIP" else text
    except Exception:
        log.warning("generate_comment failed", exc_info=True)
        return None

def answer_question(client: Any, question: str, codebase_summary: str = "", model: str = DEFAULT_OPENAI_MODEL) -> Optional[str]:
    codebase_summary = truncate_to_tokens(
        codebase_summary, MAX_CODEBASE_SUMMARY_TOKENS, label="codebase summary"
    )
    user_content = f"## Codebase\n{codebase_summary}\n\n## Question\n{question}"
    try:
        resp = create_completion(
            client,
            model=model,
            messages=[{"role": "system", "content": "You are a self-reflective agent."}, {"role": "user", "content": user_content}],
            **_completion_token_kwargs(model, 300),
        )
        return resp.choices[0].message.content
    except Exception:
        log.warning("answer_question failed", exc_info=True)
        return None
