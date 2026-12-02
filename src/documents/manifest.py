"""The curated documents manifest: the single place deciding what appears in-app."""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_SLUG = r"^[a-z0-9-]+(/[a-z0-9-]+)*$"


class ManifestPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str = Field(pattern=_SLUG)
    title: str = Field(min_length=1)
    file: str = Field(min_length=1)


class ManifestSection(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    pages: list[ManifestPage]


class Manifest(BaseModel):
    model_config = ConfigDict(frozen=True)

    sections: list[ManifestSection]


def load_manifest(docs_root: Path) -> Manifest:
    """Parse and validate ``docs_root/manifest.json``.

    Raises ValueError for malformed JSON/shape, duplicate slugs, missing files and any
    file that resolves outside ``docs_root``.
    """
    path = docs_root / "manifest.json"
    try:
        manifest = Manifest.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"invalid documents manifest {path}: {exc}") from exc

    root = docs_root.resolve()
    seen: set[str] = set()
    for section in manifest.sections:
        for page in section.pages:
            if page.slug in seen:
                raise ValueError(f"duplicate slug in manifest: {page.slug}")
            seen.add(page.slug)
            resolved = (root / page.file).resolve()
            if not resolved.is_relative_to(root):
                raise ValueError(f"manifest file escapes docs root: {page.file}")
            if not resolved.is_file():
                raise ValueError(f"manifest file does not exist: {page.file}")
    return manifest
