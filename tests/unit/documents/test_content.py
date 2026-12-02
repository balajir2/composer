import json
from pathlib import Path

import pytest

from src.documents.content import build_store

REAL_DOCS = Path(__file__).resolve().parents[3] / "docs"


def _make_root(tmp_path: Path, dates: bool = True) -> Path:
    (tmp_path / "sub").mkdir()
    a_md = "# Alpha\n\nSee [b](sub/b.md#deep). ![l](logo.png) ![p](sub/pic.SVG)\n"
    (tmp_path / "a.md").write_text(a_md, encoding="utf-8")
    (tmp_path / "sub" / "b.md").write_text("# Beta\n\n## Usage\n\n## Usage\n", encoding="utf-8")
    (tmp_path / "c.md").write_text("# Gamma\n\nText with `code`.\n", encoding="utf-8")
    (tmp_path / "logo.png").write_bytes(b"x")
    (tmp_path / "sub" / "pic.SVG").write_bytes(b"x")
    (tmp_path / "archive").mkdir()
    (tmp_path / "archive" / "unreferenced.png").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("no", encoding="utf-8")
    manifest = {
        "sections": [
            {
                "id": "one",
                "title": "One",
                "pages": [
                    {"slug": "one/a", "title": "A page", "file": "a.md"},
                    {"slug": "one/b", "title": "B page", "file": "sub/b.md"},
                ],
            },
            {
                "id": "two",
                "title": "Two",
                "pages": [{"slug": "two/c", "title": "C page", "file": "c.md"}],
            },
        ]
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if dates:
        (tmp_path / ".dates.json").write_text(
            json.dumps({"a.md": "2026-11-01T10:00:00+00:00"}), encoding="utf-8"
        )
    return tmp_path


def test_prev_next_follow_flattened_order(tmp_path: Path) -> None:
    store = build_store(_make_root(tmp_path))
    a, b, c = store.pages["one/a"], store.pages["one/b"], store.pages["two/c"]
    assert a.prev is None and a.next is not None and a.next.slug == "one/b"
    assert b.prev is not None and b.prev.slug == "one/a"
    assert b.next is not None and b.next.slug == "two/c" and b.next.title == "C page"
    assert c.next is None


def test_title_headings_and_links(tmp_path: Path) -> None:
    store = build_store(_make_root(tmp_path))
    assert store.pages["one/a"].title == "A page"
    assert store.pages["one/a"].section_title == "One"
    assert "(/docs/one/b#deep)" in store.pages["one/a"].markdown
    assert [h.id for h in store.pages["one/b"].headings] == ["beta", "usage", "usage-1"]


def test_updated_from_dates_file(tmp_path: Path) -> None:
    store = build_store(_make_root(tmp_path))
    assert store.pages["one/a"].updated == "2026-11-01T10:00:00+00:00"
    assert store.pages["one/b"].updated is None


def test_updated_is_none_without_dates_file(tmp_path: Path) -> None:
    store = build_store(_make_root(tmp_path, dates=False))
    assert store.pages["one/a"].updated is None


def test_text_is_plain_text(tmp_path: Path) -> None:
    store = build_store(_make_root(tmp_path))
    assert store.pages["two/c"].text == "Gamma Text with code."


def test_assets_are_only_images_referenced_from_manifest_pages(tmp_path: Path) -> None:
    store = build_store(_make_root(tmp_path))
    assert set(store.assets) == {"logo.png", "sub/pic.SVG"}
    assert store.assets["logo.png"] == (tmp_path / "logo.png")


def test_real_docs_build_with_headings() -> None:
    store = build_store(REAL_DOCS)
    assert store.pages
    for page in store.pages.values():
        assert page.headings, page.slug


def test_symlinked_asset_escaping_root_is_refused(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"x")
    (docs / "a.md").write_text("# A\n\n![s](leak.png)\n", encoding="utf-8")
    page = {"slug": "s/a", "title": "A", "file": "a.md"}
    manifest = {"sections": [{"id": "s", "title": "S", "pages": [page]}]}
    (docs / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    try:
        (docs / "leak.png").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    assert build_store(docs).assets == {}
