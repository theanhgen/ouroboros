"""The result in plain words, for a terminal and for a pull request page."""
from __future__ import annotations

from .check import NOTE, STRONG, Report

HIDE = ("log", "tests passing on the old code")
HEAD = {"helps": "Helps", "does nothing": "Does nothing", "breaks something": "Breaks something", "unclear": "Unclear",
        "nothing to check": "Nothing to check"}


def verdict(r: Report) -> str:
    if r.block:
        return f"{HEAD[r.answer]} - stop and look"
    return HEAD[r.answer]


def _example(e: dict) -> list:
    rows = [("Call", f"{e['call']}({e['input']})" if e.get("input") else e["call"]), ("Before", e["before"]), ("After", e["after"])]
    if e.get("varied"):
        rows.insert(1, ("Changed to", e["varied"]))
    if e.get("test") != e.get("call"):
        rows.append(("Input from", e["from"] + (f", in {e['test']}" if e.get("test") else "")))
    return rows


def plain(r: Report) -> str:
    out = [verdict(r).upper(), r.why, ""]
    if r.proof and not r.block:
        out += ["What it does:"] + [f"  {a}: {b}" for a, b in _example(r.proof)] + [""]
    for f in r.findings:
        out.append(f"[{'stops the merge' if f.weight == STRONG else 'note' if f.weight == NOTE else 'doubt'}] {f.text}")
        if f.example:
            out += [f"    {a}: {b}" for a, b in _example(f.example)]
    out += ["", ", ".join(f"{v} {k}" for k, v in r.counts.items() if k not in HIDE) + f". {r.seconds:g} seconds."]
    if not r.isolated:
        out.append("The tests ran without isolation.")
    return "\n".join(out)


def _cell(text: str) -> str:
    return "`" + str(text).replace("`", "'").replace("|", "\\|").replace("\n", " ") + "`"


def markdown(r: Report) -> str:
    out = [f"### Merge check: {verdict(r)}", "", r.why.replace("<", "&lt;"), ""]

    def table(e):
        return ["", "| | |", "|---|---|"] + [f"| {a} | {_cell(b)} |" for a, b in _example(e)] + [""]

    if r.proof and not r.block:
        out += ["**What it does**"] + table(r.proof)
    if r.findings:
        out += ["**What was found**", ""]
        for f in r.findings:
            mark = "Stops the merge" if f.weight == STRONG else "Note" if f.weight == NOTE else "Doubt"
            out.append(f"- **{mark}:** {f.text.replace('<', '&lt;')}")
            if f.example:
                out += table(f.example)
    out += ["", "<sub>" + ", ".join(f"{v} {k}" for k, v in r.counts.items() if k not in HIDE) + f". {r.seconds:g} seconds. "
            "Two doubts, or one finding marked as stopping, make the check fail.</sub>"]
    return "\n".join(out)
