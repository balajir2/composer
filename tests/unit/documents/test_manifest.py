import json
from pathlib import Path

import pytest

from src.documents.manifest import load_manifest

REAL_DOCS = Path(__file__).resolve().parents[3] / "docs"


def _write(root: Path, sections: list[dict[str, object]]) -> None:
    (root / "manifest.json").write_text(json.dumps({"sections": sections}), encoding="utf-8")


def _section(pages: list[dict[str, str]]) -> list[dict[str, object]]:
    return [{"id": "s", "title": "S", "pages": pages}]


def test_valid_manifest_loads(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("# A\n", encoding="utf-8")
    _write(tmp_path, _section([{"slug": "s/a", "title": "A", "file": "a.md"}]))
    m = load_manifest(tmp_path)
    assert m.sections[0].pages[0].slug == "s/a"


def test_duplicate_slug_raises(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("# A\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# B\n", encoding="utf-8")
    _write(
        tmp_path,
        _section(
            [
                {"slug": "s/a", "title": "A", "file": "a.md"},
                {"slug": "s/a", "title": "B", "file": "b.md"},
            ]
        ),
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_manifest(tmp_path)


def test_missing_file_raises_naming_the_file(tmp_path: Path) -> None:
    _write(tmp_path, _section([{"slug": "s/a", "title": "A", "file": "nope.md"}]))
    with pytest.raises(ValueError, match=r"nope.md"):
        load_manifest(tmp_path)


@pytest.mark.parametrize("bad", ["../pyproject.toml", "/etc/passwd", "C:/Windows/win.ini"])
def test_file_escaping_docs_root_raises(tmp_path: Path, bad: str) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (tmp_path / "pyproject.toml").write_text("x", encoding="utf-8")
    _write(docs, _section([{"slug": "s/a", "title": "A", "file": bad}]))
    with pytest.raises(ValueError):
        load_manifest(docs)


@pytest.mark.parametrize("slug", ["Bad", "a b", "a//b", "/a", "a/", "a_b"])
def test_invalid_slug_raises(tmp_path: Path, slug: str) -> None:
    (tmp_path / "a.md").write_text("# A\n", encoding="utf-8")
    _write(tmp_path, _section([{"slug": slug, "title": "A", "file": "a.md"}]))
    with pytest.raises(ValueError):
        load_manifest(tmp_path)


def test_real_manifest_loads() -> None:
    m = load_manifest(REAL_DOCS)
    assert m.sections
