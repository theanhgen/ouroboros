"""Fixed before any project was looked at: which half of the exam a project is in.

`tune` projects may be read while building. `sealed` projects may not: only counts
and set-up errors are looked at until the one scoring run."""
import hashlib
from pathlib import Path

PROJECTS = [l.strip() for l in (Path(__file__).with_name("projects.txt")).read_text().splitlines() if l.strip()]


def half(project: str) -> str:
    digest = hashlib.sha256(f"mergecheck-split-v1:{project.lower()}".encode()).digest()
    return "sealed" if digest[0] % 2 else "tune"


if __name__ == "__main__":
    for p in PROJECTS:
        print(half(p), p)
