"""Cut a document's text into pages (from page markers) or sections (fixed size)."""

import math
from dataclasses import dataclass
from typing import Literal

from src.conversion.pdf_pages import PAGE_MARKER_PATTERN

SECTION_CHARS = 3000


@dataclass(frozen=True)
class Page:
    number: int
    kind: Literal["page", "section"]
    text: str


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def split_pages(text: str, *, section_chars: int = SECTION_CHARS) -> list[Page]:
    """Pages from `=== PAGE n OF m ===` markers when present, else sections."""
    if not text.strip():
        return []
    marks = list(PAGE_MARKER_PATTERN.finditer(text))
    if marks:
        pages: list[Page] = []
        for i, mark in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            pages.append(Page(int(mark.group(1)), "page", text[mark.end() : end].strip()))
        before = text[: marks[0].start()].strip()
        if before:  # text ahead of the first marker belongs with the first page
            first = pages[0]
            pages[0] = Page(first.number, first.kind, f"{before}\n\n{first.text}".strip())
        return pages
    return [
        Page(i, "section", chunk) for i, chunk in enumerate(_sections(text, section_chars), start=1)
    ]


def page_range_label(pages: list[Page]) -> str:
    kind = pages[0].kind
    if len(pages) == 1:
        return f"{kind} {pages[0].number}"
    return f"{kind}s {pages[0].number}\u2013{pages[-1].number}"


def _sections(text: str, limit: int) -> list[str]:
    out: list[str] = []
    rest = text
    while len(rest) > limit:
        window = rest[:limit]
        cut = window.rfind("\n\n")
        if cut <= 0:
            cut = window.rfind("\n")
        if cut <= 0:
            cut = limit
        out.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    if rest.strip():
        out.append(rest)
    return out


__all__ = ["SECTION_CHARS", "Page", "estimate_tokens", "page_range_label", "split_pages"]
