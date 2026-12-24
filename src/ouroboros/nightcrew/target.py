"""Which repository a cycle works on.

Unset, the target is Ouroboros itself and nothing in this module changes any
path: state stays in <repo>/config as it always was. Set OUROBOROS_TARGET (or
pass `improve run --target`), the cycle works on that repository instead, and
its history, backlog, memory and learnings go to a directory outside it. A
target is somebody's project: the agent's own notes must not turn up in its
working tree or its commits.

This module imports nothing from the package, so anything can import it.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TARGET_ENV = "OUROBOROS_TARGET"
STATE_HOME_ENV = "OUROBOROS_STATE_HOME"
PROFILE = "target.json"


class TargetError(RuntimeError):
    """The target is set but unusable. Never fall back to self on this."""


def state_home() -> Path:
    """Where every target's state lives; one directory per target."""
    configured = os.environ.get(STATE_HOME_ENV)
    return Path(configured) if configured else Path.home() / ".local" / "share" / "ouroboros" / "targets"


@dataclass(frozen=True)
class Target:
    """A repository the agent looks after, as `onboard` recorded it."""

    name: str
    root: str
    state_dir: str
    env_dir: str = ""
    base_branch: str = "main"
    source_paths: Tuple[str, ...] = ()
    test_paths: Tuple[str, ...] = ()
    # Tests that already failed on the untouched checkout (they want the
    # network, a display, a service). Left out of every run: a cycle that sees
    # them drops everything else to "fix" them.
    known_failing: Tuple[str, ...] = ()
    # Files the project's build generates (a _version.py from the git tag).
    # A snapshot from git does not have them, so they are copied in.
    generated: Tuple[str, ...] = ()
    suite_seconds: float = 0.0
    # Commands the tests need run first that nothing in the repository says.
    before: Tuple[str, ...] = ()
    languages: Tuple[str, ...] = ("Python",)

    @property
    def root_path(self) -> Path:
        return Path(self.root)

    @property
    def state_path(self) -> Path:
        return Path(self.state_dir)

    def save(self) -> Path:
        path = self.state_path / PROFILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
        return path

    @classmethod
    def load(cls, state_dir: Path) -> "Target":
        path = state_dir / PROFILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            return cls(**{k: tuple(v) if isinstance(v, list) else v
                          for k, v in data.items() if k in known})
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise TargetError(f"cannot read target profile {path}: {exc}") from exc

    def safety_paths(self) -> Dict[str, Any]:
        """SafetyConfig path limits for this repository.

        SafetyConfig's own defaults name Ouroboros's files; a bare "config.py"
        there would lock every config.py of every other project. Build, CI and
        packaging files stay out by not being under an allowed path. conftest
        is refused because it can change what every other test means.
        """
        return {
            "allowed_modification_paths": tuple(self.source_paths) + tuple(self.test_paths),
            "forbidden_modification_paths": (".github", "setup.py", "conftest.py"),
        }


def slug(root: Path) -> str:
    """A name for a repository path: readable, and unique per location."""
    root = root.resolve()
    return f"{root.name}-{hashlib.sha256(str(root).encode()).hexdigest()[:6]}"


def state_dir_for(root: Path) -> Path:
    """The state directory of a repository; refuses one inside the repository."""
    root = root.resolve()
    state = (state_home() / slug(root)).resolve()
    if state == root or root in state.parents:
        raise TargetError(f"state directory {state} is inside the target {root}; "
                          f"point {STATE_HOME_ENV} somewhere else")
    return state


def resolve(ref: str) -> Target:
    """A target by repository path, or by the name `onboard` gave it."""
    by_name = state_home() / ref
    if "/" not in ref and (by_name / PROFILE).exists():
        return Target.load(by_name)
    root = Path(ref).expanduser()
    if not root.is_dir():
        raise TargetError(f"no onboarded target or repository at {ref!r}")
    state = state_dir_for(root)
    if not (state / PROFILE).exists():
        raise TargetError(f"{root} has not been onboarded; run: ouroboros crew onboard {root}")
    return Target.load(state)


def current() -> Optional[Target]:
    """The target this process works on, or None for Ouroboros itself.

    A target that is set but unreadable raises. Falling back to None would
    point the cycle, silently, at the agent's own source.
    """
    ref = os.environ.get(TARGET_ENV)
    return resolve(ref) if ref else None


def activate(ref: str) -> Target:
    """Make ref the target of this process and everything it spawns."""
    target = resolve(ref)
    os.environ[TARGET_ENV] = target.root
    return target


def for_repo(repo_root: Any) -> Optional[Target]:
    """The active target if repo_root is its checkout, else None."""
    if not os.environ.get(TARGET_ENV):
        return None
    target = current()
    if target is None or Path(repo_root).resolve() != target.root_path.resolve():
        return None
    return target


def state_root(repo_root: Any) -> Path:
    """The directory whose config/ holds repo_root's state.

    The repository itself, except for an active target.
    """
    target = for_repo(repo_root)
    return target.state_path if target else Path(repo_root)


def all_targets() -> List[Target]:
    home = state_home()
    if not home.is_dir():
        return []
    return [Target.load(d) for d in sorted(home.iterdir()) if (d / PROFILE).exists()]


def git(root: Path, *args: str, check: bool = True) -> str:
    """git in a target. Its hooks and local config are its own code: not run."""
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-C", str(root), *args],
        check=check, capture_output=True, text=True, errors="replace").stdout
