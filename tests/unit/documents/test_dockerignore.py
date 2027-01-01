"""The backend image must ship exactly the docs the manifest serves, and nothing else.

A small implementation of Docker's ignore rules (ordered, last match wins, ``!`` negation, ``*``
within one path segment, a pattern also covers everything under a matching directory), enough
for the patterns ``.dockerignore`` uses. A manifest page that the ignore file would drop fails
here, not in production.
"""

import fnmatch
import json
from pathlib import Path

import pytest

from src.documents.content import get_store

ROOT = Path(__file__).resolve().parents[3]


def _rules(text: str) -> list[tuple[bool, list[str]]]:
    rules: list[tuple[bool, list[str]]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        pattern = line[1:] if negate else line
        segments = [s for s in pattern.strip("/").split("/") if s]
        rules.append((negate, segments))
    return rules


def _matches(segments: list[str], path: list[str]) -> bool:
    """True when the pattern matches the path or any parent directory of it."""
    return any(
        len(segments) == n
        and all(fnmatch.fnmatchcase(p, s) for p, s in zip(path[:n], segments, strict=True))
        for n in range(1, len(path) + 1)
    )


def is_ignored(rules: list[tuple[bool, list[str]]], path: str) -> bool:
    parts = path.strip("/").split("/")
    ignored = False
    for negate, segments in rules:
        if _matches(segments, parts):
            ignored = not negate
    return ignored


@pytest.fixture(scope="module")
def rules() -> list[tuple[bool, list[str]]]:
    return _rules((ROOT / ".dockerignore").read_text(encoding="utf-8"))


def _manifest_files() -> list[str]:
    manifest = json.loads((ROOT / "docs" / "manifest.json").read_text(encoding="utf-8"))
    return [p["file"] for s in manifest["sections"] for p in s["pages"]]


def test_matcher_follows_docker_rules() -> None:
    r = _rules("a/*\n!a/keep.md\n*.md\n!README.md\nb/\n")
    assert is_ignored(r, "a/x.md")
    assert not is_ignored(r, "a/keep.md")
    assert is_ignored(r, "top.md") and not is_ignored(r, "README.md")
    assert is_ignored(r, "b/deep/file.txt")
    assert not is_ignored(r, "c/file.txt")
    assert is_ignored(_rules("a/*\n!a/d/f.md\n"), "a/d/g.md")
    assert not is_ignored(_rules("a/*\n!a/d/f.md\n"), "a/d/f.md")


@pytest.mark.parametrize("file", _manifest_files())
def test_every_manifest_page_ships(rules: list[tuple[bool, list[str]]], file: str) -> None:
    assert not is_ignored(rules, f"docs/{file}")


def test_manifest_and_dates_ship(rules: list[tuple[bool, list[str]]]) -> None:
    assert not is_ignored(rules, "docs/manifest.json")
    assert not is_ignored(rules, "docs/.dates.json")


def test_referenced_assets_ship(rules: list[tuple[bool, list[str]]]) -> None:
    for key in get_store().assets:
        assert not is_ignored(rules, f"docs/{key}"), key


@pytest.mark.parametrize(
    "path",
    [
        "docs/deferred-backlog.md",
        "docs/archive/audit-history/documentation-audit-2026-11-28.md",
        "docs/archive/audit-history/claude-improvement-backlog.md",
        "docs/saas/anything.md",
        "docs/superpowers/plans/x.md",
        "docs/archive/design-history/x.md",
        "docs/design/x.md",
    ],
)
def test_unlisted_docs_stay_out(rules: list[tuple[bool, list[str]]], path: str) -> None:
    assert is_ignored(rules, path)


def test_real_saas_files_stay_out(rules: list[tuple[bool, list[str]]]) -> None:
    files = [p for p in (ROOT / "docs" / "saas").rglob("*") if p.is_file()]
    assert files, "docs/saas is expected to exist"
    assert all(is_ignored(rules, p.relative_to(ROOT).as_posix()) for p in files)
