"""Azure AD SSO was removed on 2026-12-18 (architect decision, PR C).

It was legacy and never enabled in production. These tests keep it from
coming back by accident: no route, no OpenAPI path or schema, no setting, no
module, no frontend provider or sign-in button. A future Azure integration must
be designed and reviewed as a new feature, and would update these tests on
purpose.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest

from src.config import Settings, get_settings

ROOT = Path(__file__).resolve().parents[2]
_AZURE = re.compile(r"azure|sso|entra|jwks", re.IGNORECASE)


def _app(monkeypatch: pytest.MonkeyPatch, mode: str) -> Any:
    monkeypatch.setenv("COMPOSER_DEPLOYMENT_MODE", mode)
    monkeypatch.setenv("IEP_JWT_ISSUER", "https://iep.test")
    monkeypatch.setenv("IEP_SHARED_SECRET", "i" * 64)
    get_settings.cache_clear()
    from src.main import create_app

    try:
        return create_app()
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("mode", ["standalone", "embedded"])
def test_no_azure_or_sso_route_or_schema_is_exposed(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    app = _app(monkeypatch, mode)
    spec: dict[str, Any] = app.openapi()
    path_items: dict[str, dict[str, Any]] = spec["paths"]
    assert "/auth/sso-exchange" not in path_items
    assert not [p for p in path_items if _AZURE.search(p)]
    components: dict[str, Any] = spec.get("components", {})
    schemas: dict[str, Any] = components.get("schemas", {})
    assert not [s for s in schemas if _AZURE.search(s)]
    operations: list[dict[str, Any]] = [
        op for item in path_items.values() for op in item.values() if isinstance(op, dict)
    ]
    operation_ids = [str(op.get("operationId", "")) for op in operations]
    assert not [o for o in operation_ids if _AZURE.search(o)]


@pytest.mark.parametrize("mode", ["standalone", "embedded"])
def test_sso_exchange_is_not_served(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(_app(monkeypatch, mode))
    response = client.post("/auth/sso-exchange", json={"azureToken": "x.y.z"})
    assert response.status_code in (404, 405)


def test_no_azure_or_sso_setting() -> None:
    assert not [name for name in Settings.model_fields if _AZURE.search(name) and "iep" not in name]


def test_azure_verifier_module_is_gone() -> None:
    assert importlib.util.find_spec("src.security.sso_azure") is None


def test_frontend_has_no_azure_provider_or_button() -> None:
    files = [
        ROOT / "frontend" / "auth.ts",
        ROOT / "frontend" / "app" / "(auth)" / "login" / "page.tsx",
        ROOT / "frontend" / "lib" / "composer-api.ts",
        ROOT / "frontend" / "lib" / "api" / "generated" / "schema.ts",
        ROOT / "frontend" / ".env.example",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"azure|sso-exchange|SsoExchange", text, re.IGNORECASE), path


def test_pyjwt_is_installed_without_the_crypto_extra() -> None:
    """No asymmetric JWT is verified any more, so the RSA/EC code paths stay out."""
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'"pyjwt[>=<~! ]', pyproject, re.IGNORECASE)
    assert "pyjwt[crypto]" not in pyproject.lower()
