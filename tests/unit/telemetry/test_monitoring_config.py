"""Guard the monitoring documents: SLO structure and resolvable links."""

import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[3]


def test_monitoring_docs_separate_availability_and_execution_slos() -> None:
    slos = (ROOT / "docs/operations/telemetry-slos.md").read_text(encoding="utf-8")
    assert "Service availability SLI" in slos
    assert "Successful execution SLI" in slos
    assert "burn" in slos.lower()
    assert "minimum" in slos.lower()
    assert "runbook" in slos.lower()


def test_monitoring_document_links_resolve() -> None:
    documents = [
        ROOT / "docs/operations/monitoring.md",
        ROOT / "docs/operations/incident-response.md",
        ROOT / "docs/operations/telemetry-slos.md",
    ]
    pattern = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
    for document in documents:
        for raw_target in pattern.findall(document.read_text(encoding="utf-8")):
            target = urlsplit(raw_target)
            if target.scheme or target.netloc or not target.path:
                continue
            linked_path = (document.parent / target.path).resolve()
            assert linked_path.exists(), f"{document.relative_to(ROOT)}: missing {raw_target}"
