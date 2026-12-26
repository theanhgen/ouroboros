"""mergecheck BASE HEAD: does this change help, do nothing, or break something?"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report as text
from .change import git
from .check import run_check
from .wording import reword


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mergecheck", description=__doc__)
    ap.add_argument("base", nargs="?", help="the code before the change (any git revision)")
    ap.add_argument("head", nargs="?", default="HEAD", help="the code after the change")
    ap.add_argument("--github-event", type=Path, help="take base, head and claim from a pull request event file")
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--claim", help="what the change says it does; default: its commit messages")
    ap.add_argument("--claim-file", type=Path, help="read the claim (pull request title, then text) from a file")
    ap.add_argument("--python", default=sys.executable, help="the Python that has the project's dependencies and pytest")
    ap.add_argument("--seconds", type=int, default=300, help="time limit for each run of the tests")
    ap.add_argument("--tests", nargs="*", help="old test files to replay; default: those that mention the changed code")
    ap.add_argument("--max-test-files", type=int, default=30)
    ap.add_argument("--pythonpath", nargs="*", help="import roots inside the repository; default: src, lib and the top")
    ap.add_argument("--application", action="store_true", help="not a library: only calls inside the project count as callers")
    ap.add_argument("--no-sandbox", action="store_true", help="run without isolation (only for code you trust)")
    ap.add_argument("--allow-unsandboxed", action="store_true", help="carry on when bubblewrap is not available")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--json", type=Path, help="also write the full result here")
    ap.add_argument("--summary", type=Path, help="append a Markdown summary to this file")
    ap.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    ap.add_argument("--never-fail", action="store_true", help="exit 0 whatever the answer")
    args = ap.parse_args(argv)

    from . import sandbox
    isolated = None
    if args.no_sandbox:
        isolated = False
    elif not sandbox.works():
        if not args.allow_unsandboxed:
            print("mergecheck: bubblewrap (bwrap) is not usable here, so the project's tests cannot be isolated.\n"
                  "Install it, or pass --allow-unsandboxed if this machine holds nothing private.", file=sys.stderr)
            return 2
        isolated = False
    claim = args.claim_file.read_text(encoding="utf-8") if args.claim_file else args.claim
    base, head, repo = args.base, args.head, args.repo.resolve()
    if args.github_event:
        event = json.loads(args.github_event.read_text(encoding="utf-8"))
        pull = event.get("pull_request")
        if not pull:
            print("mergecheck: this event is not a pull request; nothing to check")
            return 0
        base, head = pull["base"]["sha"], pull["head"]["sha"]
        claim = claim or f"{pull.get('title') or ''}\n\n{pull.get('body') or ''}"
    if not base:
        ap.error("say what to compare with: a base revision or --github-event")
    try:
        # Compare with the point where the change branched off, not with what others merged since.
        base = git(repo, "merge-base", base, head).strip()
        result = run_check(repo, base, head, claim=claim, python=args.python, seconds=args.seconds,
                           tests=args.tests, limit=args.max_test_files, application=args.application, isolated=isolated,
                           pythonpath=args.pythonpath, jobs=args.jobs)
    except RuntimeError as exc:
        print(f"mergecheck: {exc}", file=sys.stderr)
        return 2
    reword(result)
    if args.json:
        args.json.write_text(json.dumps(result.as_dict(), indent=2) + "\n", encoding="utf-8")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(text.markdown(result) + "\n")
    print({"text": text.plain, "markdown": text.markdown, "json": lambda r: json.dumps(r.as_dict(), indent=2)}[args.format](result))
    return 1 if result.block and not args.never_fail else 0


if __name__ == "__main__":
    sys.exit(main())
