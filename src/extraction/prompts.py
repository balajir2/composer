"""The prompts the Extract step sends. Domain-free: everything specific comes from the user."""

import json
from dataclasses import dataclass
from typing import Any

from src.extraction.pages import Page, page_range_label


@dataclass(frozen=True)
class Guide:
    instructions: str
    schema: dict[str, Any] | None
    example: Any | None


def _dump(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


def _guide(guide: Guide) -> str:
    parts: list[str] = []
    if guide.instructions.strip():
        parts.append(f"## Instructions\n{guide.instructions.strip()}")
    if guide.schema is not None:
        parts.append(f"## Output schema\n{_dump(guide.schema)}")
    if guide.example is not None:
        parts.append(f"## Example of a good result\n{_dump(guide.example)}")
    return "\n\n".join(parts)


def _pages(pages: list[Page]) -> str:
    return "\n\n".join(f"--- {p.kind} {p.number} ---\n{p.text}" for p in pages)


def whole_prompt(guide: Guide, document: str) -> str:
    return (
        "Extract structured data from the document below and answer with JSON only.\n\n"
        f"{_guide(guide)}\n\n## Document\n{document}"
    )


def read_prompt(guide: Guide, context: Page | None, pages: list[Page]) -> str:
    context_block = (
        f"## Context only, do not extract from this {context.kind}\n"
        f"--- {context.kind} {context.number} ---\n{context.text}\n\n"
        if context is not None
        else ""
    )
    return (
        f"You are reading {page_range_label(pages)} of a longer document. Extract only what "
        "appears on these pages, shaped like the output schema; leave out anything not on them. "
        "Where an item can carry a page number, give the page it is on. If a table or heading "
        "continues from the context page, say so in the item. Answer with JSON only.\n\n"
        f"{_guide(guide)}\n\n{context_block}## Pages to extract\n{_pages(pages)}"
    )


def assemble_prompt(guide: Guide, fragments: list[tuple[str, Any]]) -> str:
    listed = "\n\n".join(f"### From {label}\n{_dump(data)}" for label, data in fragments)
    return (
        "The fragments below were extracted from consecutive parts of one document, in order. "
        "Merge them into one result that follows the output schema: join items split across "
        "pages, apply headings that are in force from earlier pages, keep the document's order, "
        "and drop duplicates. Answer with JSON only.\n\n"
        f"{_guide(guide)}\n\n## Fragments\n{listed}"
    )


def repair_prompt(guide: Guide, previous: Any, errors: list[dict[str, str]]) -> str:
    listed = "\n".join(f"- {e['path']}: {e['message']}" for e in errors)
    return (
        "Your previous result does not match the output schema. Correct it and answer with the "
        "whole corrected result as JSON only.\n\n"
        f"{_guide(guide)}\n\n## Previous result\n{_dump(previous)}\n\n## Problems\n{listed}"
    )


__all__ = ["Guide", "assemble_prompt", "read_prompt", "repair_prompt", "whole_prompt"]
