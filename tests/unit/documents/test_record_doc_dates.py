import json
from pathlib import Path

from scripts.record_doc_dates import manifest_files, record_dates


def test_manifest_files_lists_every_page_file_in_order(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "sections": [
                    {"pages": [{"file": "a.md"}, {"file": "ops/b.md"}]},
                    {"pages": [{"file": "c.md"}]},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert manifest_files(tmp_path) == ["a.md", "ops/b.md", "c.md"]


def test_record_dates_skips_files_without_history(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(
        json.dumps({"sections": [{"pages": [{"file": "a.md"}, {"file": "new.md"}]}]}),
        encoding="utf-8",
    )
    seen: list[str] = []

    def fake_date(path: str) -> str:
        seen.append(path)
        return "2026-01-02T03:04:05+00:00" if path.endswith("a.md") else ""

    dates = record_dates(tmp_path, fake_date)
    assert dates == {"a.md": "2026-01-02T03:04:05+00:00"}
    assert json.loads((tmp_path / ".dates.json").read_text(encoding="utf-8")) == dates
    assert seen == [f"{tmp_path.as_posix()}/a.md", f"{tmp_path.as_posix()}/new.md"]
