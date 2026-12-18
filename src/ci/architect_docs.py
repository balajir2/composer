"""Lightweight validation of docs/architect/, run on every CI commit.

The architect documents are the one path allowed to skip heavy CI, so the job that
still runs on them checks the things that can go wrong in a document alone:

- only Markdown files live in docs/architect/;
- each is UTF-8 and opens with a `# ` title;
- each relative link points at a file that exists in the repository.

    python -m src.ci.architect_docs
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ARCHITECT_DIR = ROOT / "docs" / "architect"

# [text](target) with a relative target; skips URLs, mail links and pure anchors.
_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#)", re.IGNORECASE)
_CODE_FENCE = re.compile(r"^(```|~~~)")


def _links(text: str) -> list[str]:
    targets: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _CODE_FENCE.match(line.strip()):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        stripped = re.sub(r"`[^`]*`", "", line)  # links inside inline code are examples
        targets.extend(m.group(1) for m in _LINK.finditer(stripped))
    return targets


def problems_in(directory: Path = ARCHITECT_DIR, root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    if not directory.is_dir():
        return []  # no notes, nothing to validate
    for path in sorted(directory.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(root).as_posix()
        if path.suffix != ".md":
            problems.append(f"{rel}: only Markdown files belong in docs/architect/")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{rel}: not valid UTF-8")
            continue
        if not text.lstrip("\ufeff").startswith("# "):
            problems.append(f"{rel}: must start with a '# ' title")
        for target in _links(text):
            if _EXTERNAL.match(target):
                continue
            file_part = target.split("#", 1)[0]
            if not file_part:
                continue
            resolved = (path.parent / file_part).resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                problems.append(f"{rel}: link {target!r} leaves the repository")
                continue
            if not resolved.exists():
                problems.append(f"{rel}: link {target!r} points at a missing file")
    return problems


def main() -> int:
    problems = problems_in()
    for problem in problems:
        print(f"::error::{problem}")
    count = sum(1 for p in ARCHITECT_DIR.rglob("*") if p.is_file()) if ARCHITECT_DIR.is_dir() else 0
    print(f"architect docs: {count} file(s), {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
