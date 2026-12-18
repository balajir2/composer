"""IEP_JWKS_URL was removed on 2026-12-18 (architect decision Q13, PR C).

It was accepted as configuration but never implemented: embedded mode only
verifies IEP tokens with IEP_SHARED_SECRET. `Settings` ignores unknown
variables, so deleting the field alone would let a leftover value be dropped
silently. These tests pin that the setting is neither advertised nor accepted:
startup refuses it from the environment or `.env`, in either deployment mode.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from src.config import (
    RETIRED_SETTINGS,
    Settings,
    get_settings,
    refuse_retired_settings,
    retired_settings_in_use,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _fresh_settings() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _create_app(monkeypatch: pytest.MonkeyPatch, mode: str) -> Any:
    monkeypatch.setenv("COMPOSER_DEPLOYMENT_MODE", mode)
    monkeypatch.setenv("IEP_JWT_ISSUER", "https://iep.test")
    monkeypatch.setenv("IEP_SHARED_SECRET", "i" * 64)
    from src.main import create_app

    return create_app()


def test_the_setting_is_not_a_field() -> None:
    assert "iep_jwks_url" not in Settings.model_fields
    assert not hasattr(get_settings(), "iep_jwks_url")


@pytest.mark.parametrize(
    "relative",
    ["docs/operations/configuration-reference.md", ".env.example", "docs/saas/multi-tenancy.md"],
)
def test_active_configuration_docs_do_not_offer_it(relative: str) -> None:
    text = (ROOT / relative).read_text(encoding="utf-8")
    offered = [
        line for line in text.splitlines() if "IEP_JWKS_URL" in line and "removed" not in line
    ]
    assert not offered, f"{relative} still offers IEP_JWKS_URL: {offered}"


@pytest.mark.parametrize("mode", ["standalone", "embedded"])
def test_startup_refuses_it_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setenv("IEP_JWKS_URL", "https://iep.test/.well-known/jwks.json")
    with pytest.raises(RuntimeError, match=r"IEP_JWKS_URL was removed"):
        _create_app(monkeypatch, mode)


def test_embedded_with_only_a_jwks_url_cannot_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """The old startup check accepted IEP_JWKS_URL alone, then refused every token."""
    monkeypatch.setenv("COMPOSER_DEPLOYMENT_MODE", "embedded")
    monkeypatch.setenv("IEP_JWT_ISSUER", "https://iep.test")
    monkeypatch.delenv("IEP_SHARED_SECRET", raising=False)
    monkeypatch.setenv("IEP_JWKS_URL", "https://iep.test/.well-known/jwks.json")
    from src.main import create_app

    with pytest.raises(RuntimeError, match="IEP_JWKS_URL was removed"):
        create_app()
    monkeypatch.delenv("IEP_JWKS_URL")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="requires IEP_SHARED_SECRET"):
        create_app()


def test_startup_refuses_it_from_the_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("IEP_JWKS_URL", raising=False)
    (tmp_path / ".env").write_text("IEP_JWKS_URL=https://iep.test/jwks\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match=r"IEP_JWKS_URL was removed"):
        _create_app(monkeypatch, "standalone")


def test_names_are_matched_case_insensitively_like_settings() -> None:
    assert retired_settings_in_use({"iep_jwks_url": "https://x"}, None) == ["IEP_JWKS_URL"]


def test_a_blank_value_is_the_same_as_unset(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("IEP_JWKS_URL=\n", encoding="utf-8")
    assert retired_settings_in_use({"IEP_JWKS_URL": "  "}, env_file) == []
    refuse_retired_settings({"IEP_JWKS_URL": ""}, env_file)


def test_the_refusal_explains_what_to_do() -> None:
    message = RETIRED_SETTINGS["IEP_JWKS_URL"]
    assert "never implemented" in message
    assert "IEP_SHARED_SECRET" in message
    assert "Unset IEP_JWKS_URL" in message


def test_embedded_auth_error_no_longer_suggests_it() -> None:
    source = (ROOT / "src/security/auth.py").read_text(encoding="utf-8")
    assert "set IEP_JWKS_URL" not in source
    assert "settings.iep_jwks_url" not in source
