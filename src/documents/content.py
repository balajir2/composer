"""The immutable in-memory document store, built once from the manifest."""

import functools
import json
import os
from dataclasses import dataclass
from pathlib import Path

from src.documents.links import rewrite_links_collect
from src.documents.manifest import load_manifest
from src.documents.markdown import Heading, extract_headings, plain_text

_ASSET_EXTS = {".png", ".jpg", ".jpeg", ".svg", ".webp"}


@dataclass(frozen=True)
class PageRef:
    slug: str
    title: str


@dataclass(frozen=True)
class DocumentPage:
    slug: str
    title: str
    section_id: str
    section_title: str
    file: str
    markdown: str
    headings: tuple[Heading, ...]
    text: str
    prev: PageRef | None
    next: PageRef | None
    updated: str | None


@dataclass(frozen=True)
class SectionInfo:
    id: str
    title: str
    slugs: tuple[str, ...]


@dataclass(frozen=True)
class DocumentStore:
    sections: tuple[SectionInfo, ...]
    pages: dict[str, DocumentPage]
    assets: dict[str, Path]


def _read_dates(docs_root: Path) -> dict[str, str]:
    path = docs_root / ".dates.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def _collect_assets(docs_root: Path, referenced: set[str]) -> dict[str, Path]:
    """Images referenced from manifest pages that really live under ``docs_root``."""
    root = docs_root.resolve()
    assets: dict[str, Path] = {}
    for rel in sorted(referenced):
        path = root / rel
        if (
            path.suffix.lower() in _ASSET_EXTS
            and path.is_file()
            and path.resolve().is_relative_to(root)
        ):
            assets[rel] = path
    return assets


def build_store(docs_root: Path) -> DocumentStore:
    manifest = load_manifest(docs_root)
    file_to_slug = {page.file: page.slug for section in manifest.sections for page in section.pages}
    dates = _read_dates(docs_root)

    flat = [(section, page) for section in manifest.sections for page in section.pages]
    pages: dict[str, DocumentPage] = {}
    referenced: set[str] = set()
    for i, (section, page) in enumerate(flat):
        raw = (docs_root / page.file).read_text(encoding="utf-8")
        markdown, images = rewrite_links_collect(raw, page.file, file_to_slug)
        referenced |= images
        prev = PageRef(flat[i - 1][1].slug, flat[i - 1][1].title) if i > 0 else None
        nxt = PageRef(flat[i + 1][1].slug, flat[i + 1][1].title) if i + 1 < len(flat) else None
        pages[page.slug] = DocumentPage(
            slug=page.slug,
            title=page.title,
            section_id=section.id,
            section_title=section.title,
            file=page.file,
            markdown=markdown,
            headings=tuple(extract_headings(markdown)),
            text=plain_text(markdown),
            prev=prev,
            next=nxt,
            updated=dates.get(page.file),
        )
    sections = tuple(
        SectionInfo(s.id, s.title, tuple(p.slug for p in s.pages)) for s in manifest.sections
    )
    return DocumentStore(
        sections=sections, pages=pages, assets=_collect_assets(docs_root, referenced)
    )


@functools.cache
def get_store() -> DocumentStore:
    override = os.environ.get("COMPOSER_DOCS_ROOT")
    root = Path(override) if override else Path(__file__).resolve().parents[2] / "docs"
    return build_store(root)
