"""`ouroboros crew ...`, and the --target switch of `ouroboros improve`."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Optional

from . import target as crew

# Everything else (the moltbook loop, community and issue-driven work) reads
# other people's text or manages Ouroboros itself.
_ON_A_TARGET = {("improve", "run"), ("improve", "status"), ("improve", "history")}


def select_target(args: argparse.Namespace) -> Optional[str]:
    """Activate --target, or the one in the environment. Returns what is wrong."""
    ref = getattr(args, "target", None) or os.environ.get(crew.TARGET_ENV)
    if args.command == "crew":
        os.environ.pop(crew.TARGET_ENV, None)
        return None
    if not ref:
        return None
    if (args.command, getattr(args, "imp_command", None)) not in _ON_A_TARGET:
        return f"This command only works on Ouroboros itself; unset {crew.TARGET_ENV}."
    try:
        crew.activate(ref)
    except crew.TargetError as exc:
        return str(exc)
    return None


def cmd_onboard(args: argparse.Namespace) -> int:
    from .onboard import onboard, render
    from .sandbox import SandboxError

    try:
        report = onboard(Path(args.path), workers=args.workers, limit=args.max_fixes,
                         suite_timeout=args.suite_timeout, before=args.before)
    except (crew.TargetError, SandboxError) as exc:
        print(f"Cannot onboard {args.path}: {exc}")
        return 2
    print("\n" + render(report))
    return 0 if not report.blockers else 1


def cmd_permissions(args: argparse.Namespace) -> int:
    from . import permissions

    targets = [crew.resolve(args.name)] if args.name else crew.all_targets()
    if not targets:
        print("No repositories onboarded. Start with: ouroboros crew onboard <path>")
        return 0
    for target in targets:
        print(f"{target.name}  ({target.root})")
        for kind in permissions.KINDS:
            verdict = permissions.explain(target, kind)
            print(f"  {verdict['level']:8} {kind:13} {verdict['why']}")
    print(f"\nTo allow merging (it also needs a passed exam) or to switch a kind off, edit {permissions.owner_file()}:\n"
          '  {"<repository name>": {"fix_bug": {"level": "merge", "date": "YYYY-MM-DD"}, "refactor": "never"}}')
    return 0


def cmd_undone(args: argparse.Namespace) -> int:
    from . import permissions

    target = crew.resolve(args.name)
    if not permissions.record_undone(target, args.pr, "reported by the owner", kind=args.kind or ""):
        print("Nothing recorded: already known, or not a change merged here (then name its --kind).")
        return 1
    print(f"Recorded. That kind of change is back to proposals only in {target.name}.")
    return 0


def cmd_exam(args: argparse.Namespace) -> int:
    from .exam import sit

    try:
        result = sit(crew.resolve(args.name), args.kind, args.split, only=args.task, max_requests=args.max_requests)
    except crew.TargetError as exc:
        print(exc)
        return 2
    print(result.summary())
    return 0


def add_crew_commands(subparsers) -> None:
    parser = subparsers.add_parser("crew", help="Look after repositories other than Ouroboros")
    sub = parser.add_subparsers(dest="crew_command", required=True)

    p = sub.add_parser("onboard", help="Install, test and build an exam for a local repository")
    p.add_argument("path")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--max-fixes", type=int, default=200, help="How many past fixes to try, newest first")
    p.add_argument("--suite-timeout", type=int, default=300)
    p.add_argument("--before", action="append", default=[],
                   help="A command its tests need run first, when nothing in the repository says so")
    p.set_defaults(func=cmd_onboard)

    p = sub.add_parser("permissions", help="What may be merged where, and why not")
    p.add_argument("name", nargs="?")
    p.set_defaults(func=cmd_permissions)

    p = sub.add_parser("undone", help="Report that a merged change had to be undone")
    p.add_argument("name")
    p.add_argument("pr", help="Its URL or merge commit")
    p.add_argument("--kind")
    p.set_defaults(func=cmd_undone)

    p = sub.add_parser("exam", help="Let the improvement pipeline sit a repository's exam (uses the model)")
    p.add_argument("name")
    p.add_argument("--kind", default="fix_bug", choices=["fix_bug"])
    p.add_argument("--split", default="practice", choices=["practice", "sealed"])
    p.add_argument("--task", action="append", default=[], help="Only these practice tasks")
    p.add_argument("--max-requests", type=int, default=100)
    p.set_defaults(func=cmd_exam)
