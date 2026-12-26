"""Line up the same call in the old and the new run and say, in plain words, what differs."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

CRASHES = {"TypeError", "AttributeError", "NameError", "UnboundLocalError", "KeyError", "IndexError", "ZeroDivisionError",
           "RecursionError", "AssertionError", "ImportError", "ModuleNotFoundError", "UnicodeDecodeError", "UnicodeEncodeError",
           "NotImplementedError", "StopIteration", "OverflowError", "MemoryError", "FileNotFoundError", "ValueError"}


def same(a, b) -> bool:
    """Equal, not counting an attribute that only one side's object has."""
    if a == b:
        return True
    if isinstance(a, dict) and isinstance(b, dict):
        if a.get("$") == "object" and b.get("$") == "object" and a.get("t") == b.get("t"):
            left, right = a.get("v", {}), b.get("v", {})
            return all(same(left[k], right[k]) for k in left.keys() & right.keys()) and same(a.get("items"), b.get("items"))
        if a.get("$") == "cut" or b.get("$") == "cut":
            return True
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return False


def _size(x) -> int:
    if x is None or x is False or x == "" or x == [] or x == 0:
        return 0
    if isinstance(x, dict) and x.get("$") in ("dict", "tuple", "set", "frozenset") and not x.get("v"):
        return 0
    return 1


def lost(old, new) -> bool:
    """The new value is the old one with something left out, and nothing put in its place."""
    if same(old, new):
        return False
    return _reduced(old, new)


def _reduced(old, new) -> bool:
    if same(old, new):
        return True
    if not _size(new):
        return _size(old) > 0
    if isinstance(old, str) and isinstance(new, str):
        if len(new) >= len(old):
            return False
        have = old.splitlines()
        rest = iter(have)
        return len(have) > 1 and all(any(line == other for other in rest) for line in new.splitlines())
    if isinstance(old, list) and isinstance(new, list):
        if len(new) == len(old):
            return all(_reduced(a, b) for a, b in zip(old, new))
        if len(new) < len(old):
            rest = iter(old)
            return all(any(same(x, other) for other in rest) for x in new)
        return False
    if isinstance(old, dict) and isinstance(new, dict) and old.get("$") == new.get("$") and old.get("t") == new.get("t"):
        if old.get("$") == "object":
            keys = old["v"].keys() & new["v"].keys()
            return all(_reduced(old["v"][k], new["v"][k]) for k in keys)
        if old.get("$") in ("tuple", "dict", "set", "frozenset"):
            return _reduced(old["v"], new["v"])
        if old.keys() == new.keys():
            return all(_reduced(old[k], new[k]) for k in old)
    return False


@dataclass
class Difference:
    kind: str           # crash, hang, refuse, lost, changed, crash-fixed, hang-fixed
    part: str           # answer, error, sent, input, printed
    function: str
    test: str
    recorded: bool      # a real call made by a test, as opposed to a variation of one
    how: str
    where: str
    input: object
    old: dict
    new: dict
    nth: int = 0
    varied: object = None
    called: bool = False            # with the fixed values the project's own calls pass


def judge(old: dict, new: dict) -> Optional[Tuple[str, str]]:
    """(kind, part) of the difference between two outcomes, or None when they agree."""
    if new.get("timeout") or old.get("timeout"):
        if new.get("timeout") and old.get("timeout"):
            return None
        return ("hang", "time") if new.get("timeout") else ("hang-fixed", "time")
    e_old, e_new = old.get("error"), new.get("error")
    if e_new and not e_old:
        if new.get("where") == "raise" or e_new not in CRASHES:
            return "refuse", "error"
        return "crash", "error"
    if e_old and not e_new:
        return ("crash-fixed" if old.get("where") != "raise" else "accepts"), "error"
    if e_old and e_new:
        if e_old != e_new:
            return "changed", "error"
        if not same(old.get("sent"), new.get("sent")):
            return "changed", "sent"
        return None
    if old.get("stopped") or new.get("stopped"):
        if old.get("stopped") != new.get("stopped"):
            return "changed", "effect"
        return None
    for key, part in (("value", "answer"), ("sent", "sent"), ("after", "input"), ("printed", "printed")):
        a, b = old.get(key), new.get(key)
        if not same(a, b):
            return ("lost" if lost(a, b) else "changed"), part
    return None


def pairs(old_calls: Iterable[dict], new_calls: Iterable[dict]):
    """(old call, new call) made by the same test, in the same place, with the same input."""
    index: Dict[tuple, dict] = {(c["function"], c["test"], c["nth"]): c for c in new_calls}
    for call in old_calls:
        other = index.get((call["function"], call["test"], call["nth"]))
        if other is not None and same(call["input"], other["input"]):
            yield call, other


@dataclass
class Compared:
    differences: List[Difference]
    recorded: int = 0           # real calls compared
    generated: int = 0          # variations compared
    as_called: Dict[str, int] = field(default_factory=dict)     # function -> variations tried with its callers' fixed values
    unsteady: int = 0           # calls left out because the same code gave two answers


def compare(old_calls: List[dict], new_calls: List[dict]) -> Compared:
    out = Compared([])
    for old, new in pairs(old_calls, new_calls):
        rows_old, rows_new = old.get("replays") or [], new.get("replays") or []
        steady = all(not r or r[0].get("steady", True) for r in (rows_old, rows_new))
        if not steady:
            out.unsteady += 1
            continue
        if "out" in old and "out" in new:
            out.recorded += 1
            found = judge(old["out"], new["out"])
            if found:
                out.differences.append(Difference(*found, old["function"], old["test"], True, "as recorded", "", old["input"],
                                                  old["out"], new["out"], old["nth"]))
        index = {r.get("plan"): r for r in rows_new[1:]}
        for row in rows_old[1:]:
            other = index.get(row.get("plan"))
            if other is None:
                continue
            hung = row["out"].get("timeout") or other["out"].get("timeout")
            if not hung and not (row["how"] == other["how"] and row["where"] == other["where"] and same(row["input"], other["input"])):
                continue
            row = {**row, "input": row["input"] or other["input"] or old["input"]}
            out.generated += 1
            if row.get("called"):
                out.as_called[old["function"]] = out.as_called.get(old["function"], 0) + 1
            found = judge(row["out"], other["out"])
            if found:
                out.differences.append(Difference(*found, old["function"], old["test"], False, row["how"], row["where"],
                                                  row["input"], row["out"], other["out"], old["nth"], row.get("varied"), bool(row.get("called"))))
    return out


# ---------------------------------------------------------------- plain words

def show(value, limit: int = 160) -> str:
    text = _show(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _show(v) -> str:
    if isinstance(v, dict) and "$" in v:
        kind = v["$"]
        if kind == "tuple":
            return "(" + ", ".join(map(_show, v["v"])) + ("," if len(v["v"]) == 1 else "") + ")"
        if kind == "dict":
            return "{" + ", ".join(f"{_show(k)}: {_show(x)}" for k, x in v["v"]) + "}"
        if kind in ("set", "frozenset"):
            return "{" + ", ".join(map(_show, v["v"])) + "}" if v["v"] else "set()"
        if kind == "object":
            if v.get("r"):
                return v["r"]
            inner = ", ".join(f"{k}={_show(x)}" for k, x in list(v.get("v", {}).items())[:5])
            return f"<{v['t']}{' ' + inner if inner else ''}>"
        if kind in ("fake",):
            return "<fake>"
        if kind == "bytes":
            return "b" + repr(v["v"])
        if kind in ("float", "int"):
            return str(v["v"])
        if kind in ("class", "function", "module"):
            return f"<{kind} {v.get('t', '')}>"
        if kind == "more":
            return f"... {v['n']} more"
        if "v" in v:
            return str(v["v"])
        return f"<{v.get('t', kind)}>"
    if isinstance(v, list):
        return "[" + ", ".join(map(_show, v)) + "]"
    return repr(v)


def show_input(described) -> str:
    if isinstance(described, dict) and described.get("$") == "dict":
        return ", ".join(f"{k}={show(x, 120)}" for k, x in described["v"] if k not in ("self", "cls")) or "no arguments"
    return show(described)


def show_out(out: dict, part: str = "answer", other: Optional[dict] = None) -> str:
    if out.get("timeout"):
        return "does not finish in time"
    if out.get("error"):
        return f"stops with {out['error']}: {out.get('message', '')[:140]}"
    if out.get("stopped"):
        return f"tries to {out['stopped'][:140]}"
    if part == "sent":
        mine, theirs = out.get("sent") or [], (other or {}).get("sent") or []
        for i, row in enumerate(mine):
            if i >= len(theirs) or not same(row, theirs[i]):
                call = row.get("call", row.get("effect", "?"))
                return f"calls {call} with " + _around(show(row.get("args"), 4000) + " " + show(row.get("kwargs"), 4000),
                                                      (show(theirs[i].get("args"), 4000) + " " + show(theirs[i].get("kwargs"), 4000)) if i < len(theirs) else "")
        return "makes no such call"
    if part == "input":
        return "leaves its input as " + _around(show(out.get("after"), 4000), show((other or {}).get("after"), 4000))
    if part == "printed":
        return "prints " + repr(out.get("printed", ""))[:140]
    return "gives " + _around(show(out.get("value"), 4000), show((other or {}).get("value"), 4000))


def _around(text: str, other: str, width: int = 180) -> str:
    """The part of text near its first difference from other."""
    if len(text) <= width:
        return text
    i = 0
    while i < min(len(text), len(other)) and text[i] == other[i]:
        i += 1
    start = max(0, min(i, len(text)) - 40)
    return ("..." if start else "") + text[start:start + width] + ("..." if start + width < len(text) else "")
