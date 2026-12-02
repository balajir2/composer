"""Small Markdown helpers: headings, anchors and plain text, with no Markdown library.

Anchor ids must equal what the frontend's rehype-slug (github-slugger) produces, so a
table-of-contents link built here lands on the rendered heading.
"""

import re
import unicodedata
from dataclasses import dataclass

_FENCE = re.compile(r"^\s*(```|~~~)")
_ATX = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_INLINE = re.compile(r"[`*_~]")
_HTML = re.compile(r"<[^>]+>")


def _inline_text(s: str) -> str:
    s = _LINK.sub(r"\1", s)
    s = _HTML.sub("", s)
    return _INLINE.sub("", s).strip()


def slugify_heading(text: str) -> str:
    """github-slugger: lowercase; keep letters, marks, numbers, connector punctuation,
    hyphens and spaces; every space becomes a hyphen."""
    out: list[str] = []
    for ch in text.lower():
        cat = unicodedata.category(ch)
        if ch == " ":
            out.append("-")
        elif ch == "-" or cat[0] in ("L", "M", "N") or cat == "Pc":
            out.append(ch)
    return "".join(out)


class Slugger:
    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def slug(self, text: str) -> str:
        base = slugify_heading(text)
        if base not in self._seen:
            self._seen[base] = 0
            return base
        self._seen[base] += 1
        candidate = f"{base}-{self._seen[base]}"
        while candidate in self._seen:
            self._seen[base] += 1
            candidate = f"{base}-{self._seen[base]}"
        self._seen[candidate] = 0
        return candidate


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    id: str


def _lines_outside_fences(markdown: str) -> list[str]:
    lines: list[str] = []
    in_fence = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return lines


def extract_headings(markdown: str) -> list[Heading]:
    slugger = Slugger()
    headings: list[Heading] = []
    for line in _lines_outside_fences(markdown):
        m = _ATX.match(line)
        if m:
            text = _inline_text(m.group(2))
            headings.append(Heading(len(m.group(1)), text, slugger.slug(text)))
    return headings


def first_heading(markdown: str) -> str | None:
    hs = extract_headings(markdown)
    return hs[0].text if hs else None


def plain_text(markdown: str) -> str:
    words: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if _FENCE.match(stripped) or re.fullmatch(r"\|?[\s:|-]+\|?", stripped or "x"):
            continue
        stripped = re.sub(r"^#{1,6}\s+|^[>*+-]\s+|^\d+\.\s+", "", stripped)
        stripped = _inline_text(stripped).replace("|", " ")
        if stripped:
            words.append(stripped)
    return re.sub(r"\s+", " ", " ".join(words)).strip()
