"""Tests for the /documents routes (real docs/ store; DB-free)."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import documents as documents_mod
from src.api.documents import router
from src.db.repos import users as users_repo
from src.documents.content import get_store
from src.security.jwt import create_access_token
from src.security.rate_limit import RateLimiter
from tests.unit.db_fakes import FakeSessionmaker, make_user, override_session


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("COMPOSER_DEPLOYMENT_MODE", "standalone")
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("COMPOSER_DOCS_ROOT", raising=False)
    get_store.cache_clear()
    from src.config import get_settings

    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    override_session(app)
    app.state.db_sessionmaker = FakeSessionmaker()
    monkeypatch.setattr(users_repo, "get_by_id", AsyncMock(return_value=make_user(id="u1")))
    app.state.rate_limiter = RateLimiter()
    return TestClient(app)


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token('u1')}"}


_PATHS = [
    "/documents",
    "/documents/page/manuals/getting-started",
    "/documents/search-index",
    "/documents/assets/anything.png",
    "/documents/steps",
    "/documents/steps/http",
    "/documents/workflows",
    "/documents/workflows/w1",
]


@pytest.mark.parametrize("path", _PATHS)
def test_every_route_requires_sign_in(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


def test_nav_lists_five_sections(client: TestClient) -> None:
    resp = client.get("/documents", headers=_auth())
    assert resp.status_code == 200, resp.text
    sections = resp.json()["sections"]
    assert len(sections) == 5
    page = sections[0]["pages"][0]
    assert {"slug", "title"} <= set(page)


def test_page_has_headings_and_camel_case(client: TestClient) -> None:
    resp = client.get("/documents/page/manuals/getting-started", headers=_auth())
    assert resp.status_code == 200, resp.text
    body: dict[str, Any] = resp.json()
    assert body["headings"] and {"level", "text", "id"} <= set(body["headings"][0])
    assert "sectionId" in body and "sectionTitle" in body


def test_traversal_and_unknown_slug_are_404(client: TestClient) -> None:
    headers = _auth()
    assert client.get("/documents/page/../../pyproject.toml", headers=headers).status_code == 404
    assert client.get("/documents/page/x/y", headers=headers).status_code == 404


def test_search_index_includes_pages_and_steps_with_stable_etag(client: TestClient) -> None:
    first = client.get("/documents/search-index", headers=_auth())
    assert first.status_code == 200
    slugs = {e["slug"] for e in first.json()}
    assert "manuals/getting-started" in slugs
    assert "flows/steps/http" in slugs
    step = next(e for e in first.json() if e["slug"] == "flows/steps/http")
    assert step["section"] == "Flow definitions"
    assert first.headers["cache-control"] == "private, max-age=300"
    etag = first.headers["etag"]
    assert client.get("/documents/search-index", headers=_auth()).headers["etag"] == etag
    again = client.get("/documents/search-index", headers={**_auth(), "If-None-Match": etag})
    assert again.status_code == 304


def test_asset_traversal_is_404(client: TestClient) -> None:
    assert client.get("/documents/assets/../../.env", headers=_auth()).status_code == 404
    assert client.get("/documents/assets/not-listed.png", headers=_auth()).status_code == 404


def test_asset_headers(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from src.documents.content import DocumentStore

    svg = tmp_path / "a.svg"
    svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    png = tmp_path / "b.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")
    store = DocumentStore(sections=(), pages={}, assets={"a.svg": svg, "b.png": png})
    monkeypatch.setattr(documents_mod, "get_store", lambda: store)
    r = client.get("/documents/assets/a.svg", headers=_auth())
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-security-policy"] == (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'"
    )
    assert r.headers["cache-control"] == "private, max-age=3600"
    p = client.get("/documents/assets/b.png", headers=_auth())
    assert p.status_code == 200
    assert p.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in p.headers


def test_steps(client: TestClient) -> None:
    headers = _auth()
    assert client.get("/documents/steps/http", headers=headers).status_code == 200
    assert client.get("/documents/steps/nope", headers=headers).status_code == 404
    listing = client.get("/documents/steps", headers=headers)
    assert listing.status_code == 200 and listing.json()[0]["type"]


def test_if_none_match_accepts_weak_list_and_star(client: TestClient) -> None:
    etag = client.get("/documents/search-index", headers=_auth()).headers["etag"]
    for value in (f"W/{etag}", f'"other", {etag}', f'W/"other" , W/{etag}', "*"):
        resp = client.get("/documents/search-index", headers={**_auth(), "If-None-Match": value})
        assert resp.status_code == 304, value
        assert resp.headers["etag"] == etag


def test_if_none_match_without_a_match_is_a_full_response(client: TestClient) -> None:
    resp = client.get(
        "/documents/search-index", headers={**_auth(), "If-None-Match": '"a", W/"b", "c"'}
    )
    assert resp.status_code == 200 and resp.json()


def test_anonymous_cannot_get_a_304(client: TestClient) -> None:
    etag = client.get("/documents/search-index", headers=_auth()).headers["etag"]
    assert client.get("/documents/search-index", headers={"If-None-Match": etag}).status_code == 401
