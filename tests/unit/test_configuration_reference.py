"""docs/operations/configuration-reference.md must document every backend setting.

Composer is live; operators configure it from that page. A setting added to
`Settings` without a row there is invisible to them, so this test keeps the
page in lockstep with `src/config.py`.
"""

from __future__ import annotations

import re
from pathlib import Path

from src.config import Settings

_DOC = Path(__file__).resolve().parents[2] / "docs" / "operations" / "configuration-reference.md"


def _documented_variables(text: str) -> set[str]:
    """Variable names in the first column of the page's tables."""
    return set(re.findall(r"^\| `([A-Z][A-Z0-9_]*)`", text, re.MULTILINE))


def _env_name(field_name: str) -> str:
    alias = Settings.model_fields[field_name].validation_alias
    return (alias if isinstance(alias, str) else field_name).upper()


def test_every_setting_has_a_row() -> None:
    documented = _documented_variables(_DOC.read_text(encoding="utf-8"))
    missing = sorted(
        _env_name(name) for name in Settings.model_fields if _env_name(name) not in documented
    )
    assert not missing, f"Add these settings to {_DOC.name} (purpose and default): {missing}"


def test_no_row_for_a_setting_that_no_longer_exists() -> None:
    text = _DOC.read_text(encoding="utf-8")
    backend = text.split("## Backend (FastAPI)", 1)[1].split("### Read outside `Settings`", 1)[0]
    settings = {_env_name(name) for name in Settings.model_fields}
    stale = sorted(_documented_variables(backend) - settings)
    assert not stale, f"Remove or move these rows in {_DOC.name}; they are not settings: {stale}"
