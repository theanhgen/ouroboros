"""Tell a Rust file's tests from its code.

Rust keeps unit tests in the file they test, so "the test files of a commit"
does not separate the new test from the fix. This does: everything under a
top-level #[cfg(test)] is test, the rest is code. Text, not a parser; a file
it gets wrong does not compile, and the task is dropped.
"""

from __future__ import annotations

import re
from typing import Iterable, List, Set, Tuple

_CFG = re.compile(r"^#\[cfg\(test\)\]\s*$")


def blocks(text: str) -> List[Tuple[bool, str, str]]:
    """[(is test, name, text)] in order; the texts join back to the file."""
    lines = text.splitlines(keepends=True)
    out: List[Tuple[bool, str, str]] = []
    code: List[str] = []
    i = 0
    while i < len(lines):
        if not _CFG.match(lines[i]):
            code.append(lines[i])
            i += 1
            continue
        start = i
        i += 1
        while i < len(lines) and lines[i].startswith("#["):
            i += 1
        name = lines[i].strip() if i < len(lines) else ""
        # An item that opens a brace ends at the first "}" in column 0.
        if i < len(lines) and not lines[i].rstrip().endswith((";", "}")):
            while i < len(lines) and not lines[i].startswith("}"):
                i += 1
        i += 1
        if code:
            out.append((False, "", "".join(code)))
            code = []
        out.append((True, name, "".join(lines[start:i])))
    if code:
        out.append((False, "", "".join(code)))
    return out


def old_code_new_tests(old: str, new: str) -> str:
    """The old file's code with the new file's tests."""
    fresh = {name: text for is_test, name, text in blocks(new) if is_test}
    out = []
    for is_test, name, text in blocks(old):
        if not is_test:
            out.append(text)
        elif name in fresh:
            out.append(fresh.pop(name))
    joined = "".join(out)
    for text in fresh.values():
        joined += ("" if joined.endswith("\n\n") or not joined else "\n") + text
    return joined


def test_only_files(sources: Iterable[Tuple[str, str]]) -> Set[str]:
    """Files that are tests as a whole: declared `#[cfg(test)] mod name;`."""
    out = set()
    for path, text in sources:
        base, stem = path.rsplit("/", 1) if "/" in path else ("", path)
        stem = stem[: -len(".rs")]
        folder = base if stem in ("main", "lib", "mod") else f"{base}/{stem}".lstrip("/")
        for name in re.findall(r"^#\[cfg\(test\)\]\n(?:pub(?:\([^)]*\))? )?mod (\w+);", text, re.M):
            out |= {f"{folder}/{name}.rs", f"{folder}/{name}/mod.rs"}
    return out
