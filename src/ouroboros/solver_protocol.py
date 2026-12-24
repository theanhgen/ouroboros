"""How a model's reply becomes actions, and how history is shown back to it.

Free models differ in everything here: some return native tool calls, some
write the call into the text in their training format because the server did
not parse it, some send broken JSON, some have no tools at all. Whatever the
shape, a reply ends up as the same list of Actions; whatever mode the next
request uses, the same history can be rendered for it. That is what lets the
loop change format, or model, in the middle of a job.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import llm


@dataclass
class Action:
    name: str
    args: Dict[str, Any] = field(default_factory=dict)
    # Why it cannot be run (broken arguments, unknown tool), told to the model.
    problem: str = ""


@dataclass
class Reply:
    say: str = ""
    actions: List[Action] = field(default_factory=list)
    # Something looked like an action and was not one; the model is told.
    problems: List[str] = field(default_factory=list)
    native: bool = False
    truncated: bool = False

    @property
    def empty(self) -> bool:
        return not self.say.strip() and not self.actions


def _tool(name: str, description: str, required: List[str], **props: str) -> dict:
    kinds = {"start": "integer", "end": "integer"}
    return {"type": "function", "function": {
        "name": name, "description": description, "parameters": {
            "type": "object", "required": required,
            "properties": {k: {"type": kinds.get(k, "string"), "description": v} for k, v in props.items()},
        }}}


TOOLS = [
    _tool("read", "Show a file with line numbers. A long file without a range gives its outline.",
          ["path"], path="file path", start="first line", end="last line"),
    _tool("grep", "Search the code and the tests with a regular expression.",
          ["pattern"], pattern="regular expression", path="file, directory or glob to search in; default all"),
    _tool("edit", "Replace lines in a file. old must match the file exactly and occur once.",
          ["path", "old", "new"], path="file path", old="the exact current lines", new="the lines to put there"),
    _tool("create", "Create a new file.", ["path", "content"], path="file path", content="the whole file"),
    _tool("test", "Run tests and see every failure in full.", [],
          target="test file or test id such as tests/test_x.py::test_y; empty runs the whole suite"),
    _tool("python", "Run a short Python script against the current code and see what it prints.",
          ["code"], code="the script"),
    _tool("undo", "Put a file back as it was at the start.", ["path"], path="file path, or all"),
    _tool("done", "Say the work is finished. It is checked, and you hear what is missing.",
          ["summary"], summary="what was wrong and what you changed, in one or two sentences",
          claim="only if the bug you proved is not the one you were given: name it"),
    _tool("give_up", "Stop because the task cannot or should not be done.", ["reason"], reason="why"),
]
NAMES = tuple(t["function"]["name"] for t in TOOLS)

_NAME_ALIASES = {
    "read_file": "read", "read_file_content": "read", "open": "read", "view": "read", "cat": "read",
    "search": "grep", "grep_codebase": "grep", "search_code": "grep", "find": "grep",
    "str_replace": "edit", "replace": "edit", "edit_file": "edit", "apply_edit": "edit",
    "write": "create", "write_file": "create", "create_file": "create",
    "run_tests": "test", "run_test": "test", "tests": "test", "pytest": "test",
    "run_python": "python", "revert": "undo", "finish": "done", "submit": "done", "giveup": "give_up",
}
_ARG_ALIASES = {
    "file_path": "path", "file": "path", "filename": "path", "filepath": "path", "directory": "path",
    "start_line": "start", "line_start": "start", "from": "start", "end_line": "end", "line_end": "end", "to": "end",
    "old_str": "old", "old_string": "old", "search": "old", "old_text": "old",
    "new_str": "new", "new_string": "new", "replace": "new", "replacement": "new", "new_text": "new",
    "regex": "pattern", "query": "pattern", "text": "content", "file_text": "content",
    "targets": "target", "test": "target", "tests": "target", "test_id": "target", "script": "code",
    "message": "summary", "why": "reason",
}
_REQUIRED = {t["function"]["name"]: t["function"]["parameters"]["required"] for t in TOOLS}


def make_action(name: Any, args: Any) -> Action:
    """An Action from whatever name and arguments a model came up with."""
    raw = str(name or "")
    # "functions.read", "read<|channel|>commentary", "Read"
    words = re.findall(r"[a-z_]+", raw.lower().split("<|")[0])
    clean = next((w for w in reversed(words) if w in NAMES or w in _NAME_ALIASES), "")
    clean = _NAME_ALIASES.get(clean, clean)
    if not clean:
        return Action(raw[:40] or "?", {}, f"there is no tool {raw[:40]!r}; you have {', '.join(NAMES)}")
    if isinstance(args, str):
        parsed = _loads(args)
        if parsed is None:
            return Action(clean, {}, "its arguments were not valid JSON, so nothing was run; send it again")
        args = parsed
    if not isinstance(args, dict):
        args = {}
    out: Dict[str, Any] = {}
    for key, value in args.items():
        key = str(key)
        key = key if key in ("path", "content") else _ARG_ALIASES.get(key, key)
        if key in ("start", "end"):
            digits = re.search(r"-?\d+", str(value))
            if digits:
                out[key] = int(digits.group())
        elif isinstance(value, list):
            out[key] = " ".join(map(str, value))
        elif value is not None:
            out[key] = value if isinstance(value, str) else str(value)
    missing = [k for k in _REQUIRED[clean] if k not in out and k not in ("summary", "reason", "path" if clean == "undo" else "")]
    problem = f"it needs {', '.join(missing)}" if missing else ""
    return Action(clean, out, problem)


def _loads(text: str) -> Optional[dict]:
    text = (text or "").strip()
    if not text:
        return {}
    for attempt in (text, re.sub(r"^```\w*\n?|\n?```$", "", text)):
        try:
            data = json.loads(attempt, strict=False)  # raw newlines inside strings
            if isinstance(data, str):  # encoded twice
                data = json.loads(data, strict=False)
            return data if isinstance(data, dict) else None
        except ValueError:
            continue
    return None


# -- text replies ------------------------------------------------------------

_THINK = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.S | re.I)
_COMMAND = re.compile(
    r"^\s{0,3}(?:[-*>$]\s+|\d+[.)]\s+)?[`*]*(READ|GREP|EDIT|CREATE|TEST|PYTHON|UNDO|DONE|GIVE[ _]UP)\b[`*]*:?(?:\s+(.*?))?\s*$")
_SEARCH = re.compile(r"^\s*<{5,9}\s*(?:SEARCH|ORIGINAL|HEAD)?\s*$")
_MIDDLE = re.compile(r"^\s*={5,9}\s*$")
_REPLACE = re.compile(r"^\s*>{5,9}\s*(?:REPLACE|UPDATED)?\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*[\w+-]*\s*$")
_TOOL_TAG = re.compile(r"<tool_call>(.*?)(?:</tool_call>|\Z)", re.S)
_FUNCTION_TAG = re.compile(r"<function=([\w.-]+)>(.*?)(?:</function>|\Z)", re.S)
_INVOKE_TAG = re.compile(r"<(?:\w+:)?invoke name=\"([\w.-]+)\">(.*?)(?:</(?:\w+:)?invoke>|\Z)", re.S)
_PARAMETER = re.compile(r"<(?:\w+:)?parameter(?:=| name=\")([\w-]+)\"?>\n?(.*?)\n?</(?:\w+:)?parameter>", re.S)
_ARG_PAIR = re.compile(r"<arg_key>\s*([\w-]+)\s*</arg_key>\s*<arg_value>\n?(.*?)\n?</arg_value>", re.S)


def parse_text(text: str) -> Reply:
    """Actions written into a reply's text, in any of the shapes models use."""
    text = _THINK.sub("", text or "")
    if re.match(r"\s*<think", text, re.I):  # never closed: all of it was thinking
        text = ""
    reply = Reply(say=text.strip())
    if _parse_tags(text, reply) or _parse_commands(text, reply) or _parse_bare(text, reply):
        return reply
    return reply


def _parse_tags(text: str, reply: Reply) -> bool:
    spans = []
    for rx in (_FUNCTION_TAG, _INVOKE_TAG):
        for m in rx.finditer(text):
            spans.append((m.start(), make_action(m.group(1), dict(_PARAMETER.findall(m.group(2))))))
    if not spans:
        for m in _TOOL_TAG.finditer(text):
            body = m.group(1).strip()
            pairs = _ARG_PAIR.findall(body)
            if pairs or not body.startswith("{"):
                name = re.split(r"[\s<]", body, maxsplit=1)[0]
                spans.append((m.start(), make_action(name, dict(pairs))))
            else:
                action = _json_action(_loads(body))
                if action is None:
                    reply.problems.append("a <tool_call> did not hold valid JSON")
                else:
                    spans.append((m.start(), action))
    if spans:
        spans.sort(key=lambda s: s[0])
        reply.say = text[:spans[0][0]].replace("<tool_call>", "").strip()
        reply.actions = [a for _, a in spans]
    return bool(spans or reply.problems)


def _json_action(data: Any) -> Optional[Action]:
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("function"), dict):
        data = data["function"]
    name = next((data[k] for k in ("name", "tool", "action", "command", "function")
                 if isinstance(data.get(k), str)), None)
    if name is None:
        return None
    args = next((data[k] for k in ("arguments", "args", "parameters", "input", "params") if k in data), None)
    if args is None:
        args = {k: v for k, v in data.items() if k not in ("name", "tool", "action", "function")}
    return make_action(name, args)


def _parse_commands(text: str, reply: Reply) -> bool:
    lines = text.splitlines()
    say: List[str] = []
    i = 0
    while i < len(lines):
        m = _COMMAND.match(lines[i])
        if not m:
            if not reply.actions:
                say.append(lines[i])
            i += 1
            continue
        verb, rest = m.group(1).replace(" ", "_"), (m.group(2) or "").strip()
        i += 1
        if verb == "EDIT":
            i = _take_edits(lines, i, _bare(rest), reply)
        elif verb == "CREATE":
            body, i = _take_body(lines, i)
            if body is None:
                reply.problems.append(f"CREATE {_bare(rest)} was not followed by a complete ``` block")
            else:
                reply.actions.append(make_action("create", {"path": _bare(rest), "content": body}))
        elif verb == "PYTHON":
            body, i = _take_body(lines, i) if not rest else (rest.strip("`"), i)
            if body is None:
                reply.problems.append("PYTHON was not followed by a complete ``` block")
            else:
                reply.actions.append(make_action("python", {"code": body}))
        elif verb in ("DONE", "GIVE_UP"):
            more = []
            while i < len(lines) and not _COMMAND.match(lines[i]):
                more.append(lines[i])
                i += 1
            words = "\n".join([rest, *more]).strip().strip("`")
            args = {"summary" if verb == "DONE" else "reason": words}
            claim = re.search(r"^\s*CLAIM:\s*(.+)$", words, re.M)
            if verb == "DONE" and claim:
                args = {"summary": words.replace(claim.group(0), "").strip(), "claim": claim.group(1)}
            reply.actions.append(make_action(verb.lower(), args))
        else:
            reply.actions.append(_one_line(verb, rest))
    if reply.actions or reply.problems:
        reply.say = "\n".join(say).strip()
        return True
    return False


def _bare(rest: str) -> str:
    """The path in "`src/x.py`:" or "src/x.py (the parser)"."""
    return (rest.strip().split() or [""])[0].strip("`'\"*:,")


def _one_line(verb: str, rest: str) -> Action:
    if verb == "READ":
        m = re.match(r"[`'\"]?([^\s:`'\"]+)[`'\"]?(?:[\s:,(]+(?:lines?\s+)?(\d+)(?:\s*(?:-|–|to|,|:|\s)\s*(\d+))?)?", rest)
        if not m:
            return Action("read", {}, "it needs a path")
        args: Dict[str, Any] = {"path": m.group(1)}
        if m.group(2):
            start = int(m.group(2))
            # One number is a place to look at, not one line of text.
            args.update(start=start if m.group(3) else max(1, start - 30), end=int(m.group(3) or start + 60))
        return Action("read", args)
    if verb == "GREP":
        m = re.match(r"(.+?)\s+(?:IN|in)\s+[`'\"]?([\w./*-]+)[`'\"]?$", rest)
        pattern, path = (m.group(1), m.group(2)) if m else (rest, "")
        if len(pattern) > 1 and pattern[0] == pattern[-1] and pattern[0] in "`'\"":
            pattern = pattern[1:-1]
        return Action("grep", {"pattern": pattern, "path": path}, "" if pattern else "it needs a pattern")
    if verb == "UNDO":
        return Action("undo", {"path": _bare(rest) or "all"})
    return Action("test", {"target": "" if rest.strip("`").lower() in ("", "all") else rest.strip("`")})


def _take_edits(lines: List[str], i: int, path: str, reply: Reply) -> int:
    found = False
    while i < len(lines) and not _COMMAND.match(lines[i]):
        if not _SEARCH.match(lines[i]):
            i += 1
            continue
        parts: Tuple[List[str], List[str]] = ([], [])
        side, i, closed = 0, i + 1, False
        while i < len(lines):
            if side == 0 and _MIDDLE.match(lines[i]):
                side = 1
            elif side == 1 and _REPLACE.match(lines[i]):
                closed = True
                i += 1
                break
            elif _SEARCH.match(lines[i]):
                break  # the last block was never closed, and this one starts over
            else:
                parts[side].append(lines[i])
            i += 1
        found = True
        if closed:
            old, new = ("".join(l + "\n" for l in part) for part in parts)
            reply.actions.append(make_action("edit", {"path": path, "old": old, "new": new}))
        else:
            reply.problems.append(f"an EDIT block for {path} was never closed, so it was not applied")
    if not found:
        reply.problems.append(f"EDIT {path} was not followed by a SEARCH/REPLACE block")
    return i


def _take_body(lines: List[str], i: int) -> Tuple[Optional[str], int]:
    """The fenced block (or SEARCH/REPLACE with an empty SEARCH) starting at i."""
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and _SEARCH.match(lines[i]):
        holder = Reply()
        i = _take_edits(lines, i, "x", holder)
        return (holder.actions[0].args["new"] if holder.actions else None), i
    fence = _FENCE.match(lines[i]) if i < len(lines) else None
    if not fence:
        return None, i
    for j in range(i + 1, len(lines)):
        if lines[j].strip() == fence.group(1):
            return "".join(l + "\n" for l in lines[i + 1:j]), j + 1
    return None, len(lines)


def _parse_bare(text: str, reply: Reply) -> bool:
    """SEARCH/REPLACE blocks under a file name, or a JSON tool call as text."""
    blocks = llm.parse_edit_blocks(text)
    if blocks:
        reply.actions = [make_action("edit", {"path": p, "old": s, "new": r}) for p, s, r in blocks]
        return True
    decoder = json.JSONDecoder(strict=False)
    at = 0
    while (at := text.find("{", at)) != -1:
        try:
            data, end = decoder.raw_decode(text, at)
        except ValueError:
            at += 1
            continue
        action = _json_action(data)
        if action is not None and not action.problem.startswith("there is no tool"):
            if not reply.actions:
                reply.say = text[:at].strip().removesuffix("```json").strip()
            reply.actions.append(action)
        at = end
    return bool(reply.actions)


def read_reply(resp: Any) -> Reply:
    """A completion as a Reply. Never raises on an odd shape: that is an empty reply."""
    choices = getattr(resp, "choices", None)
    if not isinstance(choices, (list, tuple)) or not choices:
        return Reply()
    msg = getattr(choices[0], "message", None)
    truncated = getattr(choices[0], "finish_reason", None) == "length"
    content = getattr(msg, "content", None)
    if isinstance(content, list):  # some gateways return content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    calls = getattr(msg, "tool_calls", None) or []
    if calls and isinstance(calls, (list, tuple)):
        reply = Reply(say=_THINK.sub("", content or "").strip(), native=True, truncated=truncated)
        for call in calls:
            fn = getattr(call, "function", None)
            reply.actions.append(make_action(getattr(fn, "name", None), getattr(fn, "arguments", None) or ""))
        return reply
    reply = parse_text(content if isinstance(content, str) else "")
    reply.truncated = truncated
    return reply


# -- history -----------------------------------------------------------------

@dataclass
class Step:
    """One reply and what came of it."""

    reply: Reply
    results: List[str]
    note: str = ""
    folded: bool = False  # results and edits already shown once, now left out


def action_line(action: Action) -> str:
    a = action.args
    if action.name == "read":
        span = f" {a['start']}-{a.get('end', '')}" if a.get("start") else ""
        return f"READ {a.get('path', '')}{span}"
    if action.name == "grep":
        return f"GREP {a.get('pattern', '')}" + (f" IN {a['path']}" if a.get("path") else "")
    if action.name == "test":
        return f"TEST {a.get('target') or 'all'}"
    if action.name in ("edit", "create", "undo"):
        return f"{action.name.upper()} {a.get('path', '')}"
    if action.name in ("done", "give_up"):
        return f"{action.name.upper().replace('_', ' ')} {a.get('summary') or a.get('reason') or ''}".strip()
    return action.name.upper()


def action_text(action: Action) -> str:
    """An action in the plain-text command format, whole."""
    a, head = action.args, action_line(action)
    if action.name == "edit":
        old, new = (t if not t or t.endswith("\n") else t + "\n" for t in (a.get("old", ""), a.get("new", "")))
        return f"{head}\n<<<<<<< SEARCH\n{old}=======\n{new}>>>>>>> REPLACE"
    if action.name in ("create", "python"):
        return f"{head}\n```python\n{(a.get('content') or a.get('code') or '').rstrip()}\n```"
    return head


def render_step(step: Step, number: int) -> List[Dict[str, Any]]:
    """The messages that show one step, in the format it was made in."""
    reply = step.reply
    results = [_folded(a, r) if step.folded else r for a, r in zip(reply.actions, step.results)]
    if reply.native:
        calls, answers = [], []
        for i, (action, result) in enumerate(zip(reply.actions, results)):
            call_id = f"c{number:04d}{i:04d}"  # nine characters: Mistral takes no other length
            args = action.args
            if step.folded:
                args = {k: (v if len(str(v)) < 200 else "(left out)") for k, v in args.items()}
            name = action.name if action.name in NAMES else "read"
            calls.append({"id": call_id, "type": "function",
                          "function": {"name": name, "arguments": json.dumps(args)}})
            answers.append({"role": "tool", "tool_call_id": call_id, "name": name, "content": result})
        if answers:
            # In the last answer, not a message of its own: some chat templates
            # accept nothing but an assistant after a tool.
            answers[-1]["content"] += f"\n\n{step.note}" if step.note else ""
            return [{"role": "assistant", "content": reply.say[:4_000], "tool_calls": calls}, *answers]
    body = [reply.say[:4_000]] + [action_line(a) if step.folded else action_text(a) for a in reply.actions]
    said = "\n".join(filter(None, body)) or "(empty reply)"
    heard = [f"[{action_line(a)}]\n{r}" for a, r in zip(reply.actions, results)] + [step.note]
    return [{"role": "assistant", "content": said},
            {"role": "user", "content": "\n\n".join(filter(None, heard)) or "Go on."}]


def _folded(action: Action, result: str) -> str:
    if len(result) <= 300:
        return result
    return f"{result.splitlines()[0][:200]}\n(left out to save space; ask again if you need it)"


def render(opening: List[Dict[str, Any]], steps: List[Step], budget: int, keep: int = 3) -> List[Dict[str, Any]]:
    """The whole conversation, within `budget` tokens.

    Over budget, the oldest steps are folded, down to 60% so that it does not
    happen again on every request; the last `keep` stay whole. What still does
    not fit goes oldest first.
    """
    def size(parts: List[List[Dict[str, Any]]]) -> int:
        return sum(llm._messages_tokens(p) for p in parts)

    def build() -> List[List[Dict[str, Any]]]:
        return [render_step(s, n) for n, s in enumerate(steps, 1)]

    fixed = llm._messages_tokens(opening)
    parts = build()
    if fixed + size(parts) > budget:
        goal = int(budget * 0.6)
        for n, step in enumerate(steps[:-keep] if keep else steps):
            if fixed + size(parts) <= goal:
                break
            if not step.folded:
                step.folded = True
                parts[n] = render_step(step, n + 1)
        dropped = 0
        while fixed + size(parts[dropped:]) > budget and dropped < len(parts) - 1:
            dropped += 1
        if dropped:
            log_lines = [action_line(a)[:120] for s in steps[:dropped] for a in s.reply.actions]
            gap = "Earlier you did, results left out:\n" + "\n".join(log_lines[-40:])
            parts = [[{"role": "assistant", "content": gap}, {"role": "user", "content": "Go on."}],
                     *parts[dropped:]]
    return opening + [m for part in parts for m in part]
