#!/usr/bin/env python3
"""The results page: one self-contained HTML file, made only from recorded files.

  python bench/exam/page.py [--out bench/results/exam.html]

It reads the exams' rows, the list of changes, the outer loop's experiments and
the spending ledger. What has not happened is said to be missing. There is no
sample data, and no way to give the page a number that is not in those files.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import allowance  # noqa: E402
import examlib as lib  # noqa: E402
import race  # noqa: E402

EXPERIMENTS = lib.HERE.parent / "experiments.tsv"
CHANGES = lib.HERE / "changes.json"
REPO_URL = "https://github.com/theanhgen/ouroboros"
esc = html.escape


def experiments() -> list[dict]:
    if not EXPERIMENTS.exists():
        return []
    lines = EXPERIMENTS.read_text().splitlines()
    head = lines[0].split("\t")
    return [dict(zip(head, ln.split("\t"))) for ln in lines[1:] if ln.strip()]


def table(head: list[str], rows: list[list[str]]) -> str:
    """Cells are ready-made HTML: escape before calling."""
    return ('<div class="wrap"><table class="stack"><thead><tr>' + "".join(f"<th>{h}</th>" for h in head)
            + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
            + "</tbody></table></div>")


def empty(lead: str, rest: str) -> str:
    return f'<div class="empty"><b>{lead}</b> {rest}</div>'


def points(x: float) -> str:
    return f"{100 * x:+.1f}"


def answer(verdicts: dict, weeks: list[dict], cfg: dict, started: str | None) -> tuple[str, str]:
    v = verdicts["agent"]
    if verdicts["final"]:
        word = {"yes": "Yes", "no": "No", "can't tell": "Can’t tell"}[v["answer"]]
        lead = (f"It fixed {v['wins']} bugs its frozen twin did not, and missed {v['losses']} the twin fixed, out of "
                f"{v['n']}. That is a lead of {points(v['lead'])} bugs per 100 (90% range {points(v['low'])} to "
                f"{points(v['high'])}, p = {v['p']:.3f}).") if v["n"] else ""
        return word, f"<p>{lead}</p><p>{esc(v['why'][0].upper() + v['why'][1:])}.</p>"
    if weeks:
        return "Too early to say", (
            f"<p>{len(weeks)} of {cfg['weeks']} weekly exams are in. So far the copy that keeps its own changes fixed "
            f"{v['wins']} bugs its twin did not, and missed {v['losses']} the twin fixed.</p>"
            "<p>The one test that decides runs after the last exam. A lead before then is not an answer.</p>")
    first = ("The race started on " + esc(started) + "; its first exam is drawn from bugs that were not fixed yet then."
             if started else "The race has not started.")
    return "No results yet", (
        "<p>Two copies of the same agent will sit the same exam every week: real bugs from other people’s Python "
        "projects. One copy keeps the changes it makes to itself. Its twin is frozen.</p>"
        f"<p>{first} When it has run, the answer will be here, whatever it is.</p>")


def curve(weeks: list[dict], cfg: dict) -> str:
    if not weeks:
        return empty("No weekly exam has been sat.", f"{cfg['weeks']} are planned.")
    return ('<figure><svg id="curve" role="img" aria-label="Share of bugs solved per week; the same numbers are in the '
            'table below"></svg><figcaption class="tip" id="tip"></figcaption></figure><details><summary>The numbers'
            "</summary>" + table(
                ["Week", "Bugs", "Keeps its own changes", "Twin", "Everything", "Left out"],
                [[str(i + 1), str(w["of"]), str(w["agent"]), str(w["twin"]), str(w["main"]), str(w["dropped"])]
                 for i, w in enumerate(weeks)]) + "</details>")


def older(exam: dict | None) -> str:
    if exam is None:
        return empty("The first exam has not been sat.", "It scores every month’s version since February 2026, and "
                     "today’s twice, to see how much is luck.")
    of = len(exam["sat"])
    if not of:
        return empty("The first exam is running.", "No bug has been sat by every version yet.")
    note = "" if exam["complete"] else f"<p>Still running: {of} of {exam['drawn']} bugs so far.</p>"
    names = sorted(exam["scores"], key=lambda v: (not v[:2].isdigit(), v))
    label = {"main": "Now", "main again": "Now, again"}
    top = max(s["solved"] for s in exam["scores"].values()) or 1
    return note + '<div class="bars">' + "".join(
        f'<div class="bar"><span>{esc(label.get(v, v))}</span><i style="width:{100 * s["solved"] / top:.1f}%"></i>'
        f'<span>{s["solved"]} of {s["of"]}</span></div>' for v, s in ((v, exam["scores"][v]) for v in names)) + "</div>"


def changes(started: str | None) -> tuple[str, str]:
    rows = []
    merged = json.loads(CHANGES.read_text()) if started and CHANGES.exists() else []
    for c in merged:
        rows.append((c["date"], ["Kept", esc(c["date"]), "Ouroboros" if c["by"] == "agent" else "People",
                                 f'<a href="{REPO_URL}/commit/{esc(c["commit"])}">{esc(c["subject"][:110])}</a>',
                                 "In both racing copies" if c["arm"] == "agent and main" else
                                 "Not in the self-changing copy" + (": needs people’s changes to apply"
                                                                    if c["by"] == "agent" else "")]))
    last: dict[str, dict] = {}
    for e in experiments():
        if e["exp_id"] != "-" and e["step"] != "meta":
            last[e["exp_id"]] = {**last.get(e["exp_id"], {}), **{k: v for k, v in e.items() if v}}
    words = {"screen_pass": "Being tested", "confirming": "Being tested", "keep": "Kept, last check to come",
             "heldout_pass": "Kept", "heldout_fail": "Dropped", "discard": "Dropped", "invalid_edit": "Dropped",
             "abandoned": "Dropped"}
    for e in last.values():
        if e["decision"] in words:
            score = f"{e['cand']} solved against {e['main']}" if e.get("cand") and e.get("main") else ""
            rows.append((e["date"], [words[e["decision"]], esc(e["date"]), "Prompt experiment",
                                     esc(e.get("hypothesis", "") or "no usable edit"), esc(score)]))
    failed = [e for e in experiments() if e["exp_id"] == "-" and e["decision"] == "out_of_budget"]
    say = (f"{len(merged)} changes merged since the race started, and {len(last)} prompt experiments."
           if rows else "Changes merged during the race, and the nightly experiments on its prompts.")
    if not rows:
        extra = f"The nightly loop last stopped on {esc(failed[-1]['date'])}: {esc(failed[-1]['note'])}." if failed else ""
        return say, empty("Nothing to show yet.", extra)
    rows.sort(key=lambda r: r[0], reverse=True)
    return say, table(["", "Date", "By", "Change", "Result"], [r[1] for r in rows])


def cost(exams: list[dict]) -> str:
    # What was spent off the exams (the nightly loop) comes from the local ledger.
    other = sum(usd for source, usd in allowance.by_source().items() if not source.startswith("exam "))
    if not exams and not other:
        return empty("Nothing has been spent.", "No exam or nightly experiment has run.")
    runs = sum(len(e["last"]) for e in exams)
    total = sum(e["usd"] for e in exams)
    out = (f'<div class="nums"><div><b>${total + other:,.2f}</b><span>in all</span></div>'
           f'<div><b>{runs:,}</b><span>bug attempts</span></div>'
           f'<div><b>${total / runs if runs else 0:.3f}</b><span>per attempt</span></div>'
           f'<div><b>{sum(e["requests"] for e in exams):,}</b><span>requests in exams</span></div></div>')
    return out + "<details><summary>By exam</summary>" + table(
        ["Exam", "Requests", "Cost"], [[esc(e["exam"]["name"]), f"{e['requests']:,}", f"${e['usd']:.2f}"] for e in exams]
        + ([["Prompt experiments", "", f"${other:.2f}"]] if other else [])) + "</details>"


def bugs() -> tuple[str, str]:
    tasks, projects = lib.load_tasks(), lib.projects()
    if not tasks:
        return "Real bugs, already fixed in public projects.", empty("None are proven yet.", "")
    by: dict[str, int] = {}
    for t in tasks:
        by[t["project"]] = by.get(t["project"], 0) + 1
    lines = []
    for mode, says in (("gold", "With the real fixes the exam scores {solved} of {tasks}."),
                       ("null", "With no change it scores {solved} of {tasks}.")):
        f = lib.TASKS / f"CONTROL-{mode}.json"
        c = json.loads(f.read_text()) if f.exists() else None
        if c and {t["id"] for t in tasks} <= set(c["right"]):  # says nothing about bugs it did not check
            lines.append(says.format(solved=len(tasks) if mode == "gold" else 0, tasks=len(tasks)))
    say = (f"{len(tasks)} real bugs from {len(by)} public Python projects, fixed since "
           f"{min(t['date'] for t in tasks)}. " + " ".join(lines) + " Weekly exams use newer ones.")
    rows = [[f'<a href="{esc(projects[p]["url"])}">{esc(p)}</a>', esc(projects[p]["license"]), str(n)]
            for p, n in sorted(by.items(), key=lambda kv: (-kv[1], kv[0]))]
    return say, "<details><summary>All projects</summary>" + table(["Project", "License", "Bugs"], rows) + "</details>"


def rules(cfg: dict) -> str:
    n = cfg["bugs_per_week"] * cfg["weeks"]
    return table(["Answer", "When"], [
        ["Yes", "The copy that keeps its changes solves more, by more than luck explains (p of 0.05 or less)."],
        ["No", "A lead of 5 bugs in 100 or more is ruled out."],
        ["Can’t tell", "Anything else, or too few bugs were scored."]]) + (
        f"<p>One test, after {cfg['weeks']} exams of {cfg['bugs_per_week']} bugs, {n} in all. Same bugs, same model "
        f"(<code>{esc(cfg['model'])}</code>) and at most {cfg['requests_per_bug']} requests per bug for every copy. "
        f'<a href="{REPO_URL}/blob/main/bench/exam/PREREGISTRATION.md">The full rules</a>.</p>')


def build() -> str:
    cfg = race.settings()
    arms = json.loads((lib.HERE / "arms.json").read_text())
    started = (arms.get("race") or {}).get("frozen")
    paths = sorted(p for p in race.EXAMS.iterdir() if (p / "exam.json").exists()) if race.EXAMS.exists() else []
    exams = [race.scores(p) for p in paths]
    weeks = []
    for e in exams:
        if e["exam"]["kind"] == "race" and e["complete"] and e["sat"]:
            weeks.append({"of": len(e["sat"]), "dropped": e["drawn"] - len(e["sat"]),
                          **{a: e["scores"][a]["solved"] for a in ("twin", "agent", "main")}})
    verdict = race.verdicts(cfg)
    word, say = answer(verdict, weeks, cfg, started)
    changes_say, changes_html = changes(started)
    bugs_say, bugs_html = bugs()
    data = json.dumps({"weeks": weeks, "planned": cfg["weeks"]}).replace("<", "\\u003c")
    drawn = sum(e["drawn"] for e in exams)
    unscored = drawn - sum(len(e["sat"]) for e in exams)
    missing = ("No exam data exists yet." if not exams else f"All {drawn} drawn bugs are scored." if not unscored else
               f"{unscored} of {drawn} drawn bugs are not scored, because a copy could not sit them or the exam is "
               "still running.")
    text = (lib.HERE / "page.html").read_text()
    if not exams and "Nothing to show yet." in changes_html:
        # Four empty sections say less than one short table.
        a, b = text.index("<!--results-->"), text.index("<!--/results-->")
        tried = [e for e in experiments() if e["decision"] == "out_of_budget"]
        text = text[:a] + '<section class="band"><h2>Where it stands</h2><p>Each line becomes a section of its own once there is something to show.</p>' + table(
            ["", "So far", "Next"], [
                ["Weekly exams", f"None of {cfg['weeks']}", "Three copies on the same bugs, every week"],
                ["Older versions", "Not scored", "The last version of each month since February 2026"],
                ["Prompt experiments", f"None ran. The last try, on {esc(tried[-1]['date'])}: {esc(tried[-1]['note'])}"
                 if tried else "None ran", "Every night, on an allowance of its own"],
                ["Waiting for", "A model key and a spending limit",
                 "Both are the owner’s to give; the limit is $0 until then"],
                ["Spent", "$0.00" if not allowance.spent()[1] else cost([]), "The bill of every exam"]]) + "</section>" + text[b:]
    history = next((e for e in exams if e["exam"]["kind"] == "history"), None)
    for key, value in {"ANSWER": word, "SAY": say, "CURVE": curve(weeks, cfg), "HISTORY": older(history),
                       "CHANGES_SAY": changes_say, "CHANGES": changes_html, "COST": cost(exams), "BUGS_SAY": bugs_say,
                       "BUGS": bugs_html, "RULES": rules(cfg), "DATA": data, "MISSING": missing,
                       "BUILT": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=lib.HERE.parent / "results" / "exam.html")
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(build())
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
