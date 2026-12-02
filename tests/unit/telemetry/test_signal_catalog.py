"""Guard the log-field contract documented in the signal catalog."""

from pathlib import Path

CATALOG = Path(__file__).resolve().parents[3] / "docs/telemetry/signal-catalog.md"


def test_catalog_documents_log_exception_fields_and_privacy_rule() -> None:
    text = CATALOG.read_text(encoding="utf-8")
    section = text.split("## Log exception fields", 1)[1].split("## Correlation", 1)[0]
    for field in (
        "exception.type",
        "exception.chain",
        "exception.frames",
        "exception.root_frames",
    ):
        assert f"`{field}`" in section
    assert (
        "15 innermost" in section
        and "10 innermost" in section
        and "at most 5" in section
        and "4096" in section
    )
    assert "message (`str(exc)`)" in section and "never emitted" in section
