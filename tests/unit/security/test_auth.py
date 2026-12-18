"""Tests for the auth middleware primitives (Phase 7a, ADR-0014 + 0015).

Phase 1's jwt module uses PyJWT and `get_settings()` internally.
`create_access_token(user_id)` is the token factory (no settings param).

For embedded-mode tests that need custom claims (iss), we encode JWTs
directly via PyJWT's jwt.encode to avoid being constrained by Phase 1's helper.
"""

import time
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from src.db.models import UserRole
from src.db.repos import users as users_repo
from src.security.auth import (
    AuthError,
    _ensure_active,  # pyright: ignore[reportPrivateUsage]
    _extract_bearer,  # pyright: ignore[reportPrivateUsage]
    _verify_embedded_jwt,  # pyright: ignore[reportPrivateUsage]
    _verify_standalone_jwt,  # pyright: ignore[reportPrivateUsage]
    get_current_role,
    get_current_user_id,
    get_user_id_allow_password_change,
)
from tests.unit.db_fakes import FakeSessionmaker

# ─── Mock helpers ────────────────────────────────────────────────────────────


def _mock_request(auth_header: str | None = None) -> Any:
    req = MagicMock()

    def _get(key: str, default: str = "") -> str:
        if key.lower() == "authorization":
            return auth_header if auth_header is not None else default
        return default

    req.headers.get = _get
    req.app.state.db_sessionmaker = None  # no database attached: no live user check
    return req


def _mock_settings(
    *,
    deployment_mode: str = "standalone",
    environment: str = "production",
    jwt_secret: str = "test-secret-at-least-32-chars-long-for-hs256",
    jwt_algorithm: str = "HS256",
    iep_shared_secret: str = "",
    iep_jwt_issuer: str = "",
    iep_jwks_url: str = "",
    jwt_access_ttl_seconds: int = 3600,
    jwt_refresh_ttl_seconds: int = 604800,
) -> Any:
    s = MagicMock()
    s.deployment_mode = deployment_mode
    s.environment = environment
    s.jwt_secret = jwt_secret
    s.jwt_algorithm = jwt_algorithm
    s.iep_shared_secret = iep_shared_secret
    s.iep_jwt_issuer = iep_jwt_issuer
    s.iep_jwks_url = iep_jwks_url
    s.jwt_access_ttl_seconds = jwt_access_ttl_seconds
    s.jwt_refresh_ttl_seconds = jwt_refresh_ttl_seconds
    return s


def _make_token(
    *,
    sub: str,
    secret: str,
    algorithm: str = "HS256",
    iss: str | None = None,
    token_type: str | None = "access",
    exp_offset: int = 3600,
) -> str:
    """Encode a JWT directly with PyJWT for test control."""
    now = int(time.time())
    payload: dict[str, Any] = {"sub": sub, "iat": now, "exp": now + exp_offset}
    if iss is not None:
        payload["iss"] = iss
    if token_type is not None:
        payload["type"] = token_type
    return pyjwt.encode(payload, secret, algorithm=algorithm)


# ─── _extract_bearer ─────────────────────────────────────────────────────────


def test_extract_bearer_happy() -> None:
    req = _mock_request("Bearer abc.def.ghi")
    assert _extract_bearer(req) == "abc.def.ghi"


def test_extract_bearer_missing() -> None:
    req = _mock_request(None)
    assert _extract_bearer(req) is None


def test_extract_bearer_empty() -> None:
    req = _mock_request("")
    assert _extract_bearer(req) is None


def test_extract_bearer_wrong_scheme() -> None:
    req = _mock_request("Basic dXNlcjpwYXNz")
    assert _extract_bearer(req) is None


def test_extract_bearer_case_insensitive_scheme() -> None:
    req = _mock_request("bearer token.value.here")
    assert _extract_bearer(req) == "token.value.here"


# ─── _verify_standalone_jwt ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_verify_standalone_jwt_happy() -> None:
    """Token created with the Composer secret round-trips correctly."""
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(jwt_secret=secret)
    token = _make_token(sub="user-1", secret=secret)
    user_id = await _verify_standalone_jwt(token, settings)
    assert user_id == "user-1"


@pytest.mark.asyncio
async def test_verify_standalone_jwt_bad_token() -> None:
    settings = _mock_settings()
    with pytest.raises(AuthError):
        await _verify_standalone_jwt("not.a.jwt", settings)


@pytest.mark.asyncio
async def test_verify_standalone_jwt_wrong_secret() -> None:
    """Token signed with a different secret must be rejected."""
    token = _make_token(sub="user-x", secret="wrong-secret-padded-to-32chars-xx")
    settings = _mock_settings(jwt_secret="right-secret-padded-to-32chars-xx")
    with pytest.raises(AuthError):
        await _verify_standalone_jwt(token, settings)


@pytest.mark.asyncio
async def test_verify_standalone_jwt_via_phase1_helper() -> None:
    """Tokens issued by Phase 1's create_access_token verify through _verify_standalone_jwt.

    create_access_token reads get_settings() internally, so we patch it to
    use the same secret the verifier sees.
    """
    from src.config import Settings
    from src.security.jwt import create_access_token

    secret = "test-secret-at-least-32-chars-long-for-hs256"
    fake_settings = Settings(
        jwt_secret=secret,
        database_url="postgresql://x:x@localhost/x",
    )
    with patch("src.security.jwt.get_settings", return_value=fake_settings):
        token = create_access_token("phase1-user")

    settings = _mock_settings(jwt_secret=secret)
    user_id = await _verify_standalone_jwt(token, settings)
    assert user_id == "phase1-user"


@pytest.mark.asyncio
async def test_verify_standalone_jwt_rejects_refresh_token() -> None:
    """A 30-day refresh token must never authenticate an API request."""
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(jwt_secret=secret)
    token = _make_token(sub="user-1", secret=secret, token_type="refresh")
    with pytest.raises(AuthError, match="access token"):
        await _verify_standalone_jwt(token, settings)


def _user(
    *, active: bool = True, must_change: bool = False, role: UserRole = UserRole.MEMBER
) -> users_repo.UserRecord:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return users_repo.UserRecord(
        id="user-1",
        email="u@example.com",
        password_hash="h",
        display_name=None,
        role=role,
        is_active=active,
        must_change_password=must_change,
        created_at=now,
        updated_at=now,
    )


def test_ensure_active_rejects_missing_user() -> None:
    with pytest.raises(AuthError, match="user no longer exists"):
        _ensure_active(None)


def test_ensure_active_rejects_deactivated_account() -> None:
    with pytest.raises(AuthError, match="account is deactivated"):
        _ensure_active(_user(active=False))


def test_ensure_active_allows_active_user() -> None:
    user = _user()
    assert _ensure_active(user) is user


def patch_user(
    monkeypatch: pytest.MonkeyPatch,
    req: Any,
    *,
    active: bool = True,
    must_change: bool = False,
    role: UserRole = UserRole.MEMBER,
) -> FakeSessionmaker:
    """Attach a fake database to ``req`` whose users lookup returns one user."""
    sessionmaker = FakeSessionmaker()
    req.app.state.db_sessionmaker = sessionmaker
    monkeypatch.setattr(
        users_repo,
        "get_by_id",
        AsyncMock(return_value=_user(active=active, must_change=must_change, role=role)),
    )
    return sessionmaker


# ─── _verify_embedded_jwt ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_verify_embedded_jwt_no_config_raises() -> None:
    settings = _mock_settings(deployment_mode="embedded", iep_shared_secret="")
    with pytest.raises(AuthError, match="no IEP JWT verification configured"):
        await _verify_embedded_jwt("anything", settings)


@pytest.mark.asyncio
async def test_verify_embedded_jwt_happy() -> None:
    """Valid IEP token with correct iss verifies successfully."""
    iep_secret = "iep-shared-secret-padded-to-32chars"
    settings = _mock_settings(
        deployment_mode="embedded",
        iep_shared_secret=iep_secret,
        iep_jwt_issuer="https://iep.test",
    )
    token = _make_token(sub="u2", secret=iep_secret, iss="https://iep.test")
    user_id = await _verify_embedded_jwt(token, settings)
    assert user_id == "u2"


@pytest.mark.asyncio
async def test_verify_embedded_jwt_wrong_issuer() -> None:
    """Token with wrong iss claim must be rejected."""
    iep_secret = "iep-shared-secret-padded-to-32chars"
    settings = _mock_settings(
        deployment_mode="embedded",
        iep_shared_secret=iep_secret,
        iep_jwt_issuer="https://iep.test",
    )
    token = _make_token(sub="u3", secret=iep_secret, iss="https://attacker.example")
    with pytest.raises(AuthError, match="issuer mismatch"):
        await _verify_embedded_jwt(token, settings)


@pytest.mark.asyncio
async def test_verify_embedded_jwt_no_issuer_check_when_unconfigured() -> None:
    """When iep_jwt_issuer is empty, any iss (or none) is accepted."""
    iep_secret = "iep-shared-secret-padded-to-32chars"
    settings = _mock_settings(
        deployment_mode="embedded",
        iep_shared_secret=iep_secret,
        iep_jwt_issuer="",  # no issuer configured → skip check
    )
    token = _make_token(sub="u4", secret=iep_secret, iss="https://anything.example")
    user_id = await _verify_embedded_jwt(token, settings)
    assert user_id == "u4"


@pytest.mark.asyncio
async def test_verify_embedded_jwt_bad_secret() -> None:
    token = _make_token(sub="u5", secret="wrong-secret-padded-to-32chars-xx")
    settings = _mock_settings(
        deployment_mode="embedded",
        iep_shared_secret="right-secret-padded-to-32chars-xx",
    )
    with pytest.raises(AuthError):
        await _verify_embedded_jwt(token, settings)


# ─── get_current_user_id ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_current_user_id_dev_fallback() -> None:
    """ADR-0015: no Authorization header + environment=development → 'dev'."""
    req = _mock_request(None)
    settings = _mock_settings(environment="development")
    user_id = await get_current_user_id(req, settings)
    assert user_id == "dev"


@pytest.mark.asyncio
async def test_get_current_user_id_production_no_header_raises() -> None:
    """Production requires Authorization header; missing → 401."""
    req = _mock_request(None)
    settings = _mock_settings(environment="production")
    with pytest.raises(HTTPException) as excinfo:
        await get_current_user_id(req, settings)
    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_id_standalone_happy() -> None:
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(
        deployment_mode="standalone", jwt_secret=secret, environment="development"
    )
    token = _make_token(sub="u1", secret=secret)
    req = _mock_request(f"Bearer {token}")
    assert await get_current_user_id(req, settings) == "u1"


@pytest.mark.asyncio
async def test_get_current_user_id_routes_to_embedded_verifier() -> None:
    """deployment_mode=embedded routes to _verify_embedded_jwt."""
    iep_secret = "iep-shared-secret-padded-to-32chars"
    settings = _mock_settings(
        deployment_mode="embedded",
        iep_shared_secret=iep_secret,
        iep_jwt_issuer="",
        environment="production",
    )
    token = _make_token(sub="embedded-user", secret=iep_secret)
    req = _mock_request(f"Bearer {token}")
    assert await get_current_user_id(req, settings) == "embedded-user"


@pytest.mark.asyncio
async def test_get_current_user_id_invalid_token_raises_401() -> None:
    """Bad token in standalone mode → 401, not 500."""
    settings = _mock_settings(deployment_mode="standalone")
    req = _mock_request("Bearer not.valid.jwt")
    with pytest.raises(HTTPException) as excinfo:
        await get_current_user_id(req, settings)
    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_id_rejects_pending_password_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A still-valid access token must not authorize a user whose password
    change is pending — an admin-forced reset must cut off the session
    immediately rather than waiting for the token to expire naturally.

    Mirrors get_user_id_allow_password_change's deactivation-guard test: the
    live user row is checked whenever an app has a database
    attached (request.app.state.db_sessionmaker).
    """
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(deployment_mode="standalone", jwt_secret=secret)
    token = _make_token(sub="u1", secret=secret)
    req = _mock_request(f"Bearer {token}")
    patch_user(monkeypatch, req, active=True, must_change=True)

    with pytest.raises(AuthError, match="password change required"):
        await get_current_user_id(req, settings)


async def test_get_user_id_allow_password_change_accepts_access_token() -> None:
    from src.security.jwt import create_access_token

    token = create_access_token("u1")
    req = _mock_request(f"Bearer {token}")
    user_id = await get_user_id_allow_password_change(
        req, _mock_settings(environment="development")
    )
    assert user_id == "u1"


async def test_get_user_id_allow_password_change_accepts_password_change_token() -> None:
    from src.security.jwt import create_password_change_token

    token = create_password_change_token("u1")
    req = _mock_request(f"Bearer {token}")
    user_id = await get_user_id_allow_password_change(
        req, _mock_settings(environment="development")
    )
    assert user_id == "u1"


async def test_get_user_id_allow_password_change_rejects_refresh_token() -> None:
    from src.security.jwt import create_refresh_token

    token = create_refresh_token("u1")
    req = _mock_request(f"Bearer {token}")
    with pytest.raises(AuthError):
        await get_user_id_allow_password_change(req, _mock_settings())


async def test_get_user_id_allow_password_change_rejects_missing_header() -> None:
    req = _mock_request(None)
    with pytest.raises(AuthError):
        await get_user_id_allow_password_change(req, _mock_settings())


async def test_get_user_id_allow_password_change_rejects_deactivated_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A still-valid access token must not authorize a deactivated account.

    Mirrors get_current_user_id's deactivation guarantee: the live user row
    is checked whenever an app has a database attached
    (request.app.state.db_sessionmaker).
    """
    from src.security.jwt import create_access_token

    token = create_access_token("u1")
    req = _mock_request(f"Bearer {token}")
    patch_user(monkeypatch, req, active=False)

    with pytest.raises(AuthError, match="deactivated"):
        await get_user_id_allow_password_change(req, _mock_settings())


async def test_get_user_id_allow_password_change_allows_pending_password_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Critical regression guard: a user with mustChangePassword=True must
    still be able to authenticate here — this is precisely the endpoint that
    completes an admin-forced reset (via /auth/change-password). It must NOT
    be rejected by the same guard that now cuts off get_current_user_id.
    """
    from src.security.jwt import create_access_token

    token = create_access_token("u1")
    req = _mock_request(f"Bearer {token}")
    patch_user(monkeypatch, req, active=True, must_change=True)

    user_id = await get_user_id_allow_password_change(req, _mock_settings())
    assert user_id == "u1"


async def test_live_checks_use_a_short_session_that_is_closed_before_returning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(deployment_mode="standalone", jwt_secret=secret)
    req = _mock_request(f"Bearer {_make_token(sub='u1', secret=secret)}")
    sessionmaker = patch_user(monkeypatch, req)
    entered: list[bool] = []

    original_call = FakeSessionmaker.__call__

    def _spy(self: FakeSessionmaker) -> Any:
        entered.append(True)
        return original_call(self)

    monkeypatch.setattr(FakeSessionmaker, "__call__", _spy)
    assert await get_current_user_id(req, settings) == "u1"
    assert entered == [True]
    assert sessionmaker is req.app.state.db_sessionmaker


async def test_get_current_user_id_rejects_missing_and_deactivated_users(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(deployment_mode="standalone", jwt_secret=secret)
    req = _mock_request(f"Bearer {_make_token(sub='u1', secret=secret)}")
    patch_user(monkeypatch, req, active=False)
    with pytest.raises(AuthError, match="account is deactivated"):
        await get_current_user_id(req, settings)
    monkeypatch.setattr(users_repo, "get_by_id", AsyncMock(return_value=None))
    with pytest.raises(AuthError, match="user no longer exists"):
        await get_current_user_id(req, settings)


async def test_get_current_role_reads_the_live_role(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(deployment_mode="standalone", jwt_secret=secret)
    req = _mock_request(f"Bearer {_make_token(sub='u1', secret=secret)}")
    patch_user(monkeypatch, req, role=UserRole.ADMIN)
    assert await get_current_role(req, settings) == ("u1", "admin")


async def test_get_current_role_is_member_without_a_database() -> None:
    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(
        deployment_mode="standalone", jwt_secret=secret, environment="development"
    )
    req = _mock_request(f"Bearer {_make_token(sub='u1', secret=secret)}")
    assert await get_current_role(req, settings) == ("u1", "member")


# --- fail closed unless environment == "development" -------------------------------------


@pytest.mark.parametrize("environment", ["production", "staging", "Production", "test"])
async def test_non_development_without_sessionmaker_fails_closed_for_every_dependency(
    environment: str,
) -> None:
    from src.security.jwt import create_access_token

    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(
        deployment_mode="standalone", jwt_secret=secret, environment=environment
    )
    req = _mock_request(f"Bearer {_make_token(sub='u1', secret=secret)}")
    with pytest.raises(AuthError, match="authentication unavailable"):
        await get_current_user_id(req, settings)
    with pytest.raises(AuthError, match="authentication unavailable"):
        await get_current_role(req, settings)
    req2 = _mock_request(f"Bearer {create_access_token('u1')}")
    with pytest.raises(AuthError, match="authentication unavailable"):
        await get_user_id_allow_password_change(req2, settings)


async def test_development_without_sessionmaker_skips_the_live_check() -> None:
    from src.security.jwt import create_access_token

    secret = "test-secret-at-least-32-chars-long-for-hs256"
    settings = _mock_settings(
        deployment_mode="standalone", jwt_secret=secret, environment="development"
    )
    req = _mock_request(f"Bearer {_make_token(sub='u1', secret=secret)}")
    assert await get_current_user_id(req, settings) == "u1"
    assert await get_current_role(req, settings) == ("u1", "member")
    req2 = _mock_request(f"Bearer {create_access_token('u1')}")
    assert await get_user_id_allow_password_change(req2, settings) == "u1"


@pytest.mark.asyncio
@pytest.mark.parametrize("algorithm", ["HS256", "HS384", "HS512"])
async def test_get_current_user_id_accepts_every_supported_jwt_algorithm(algorithm: str) -> None:
    """Regression (review I-1): the standalone check pinned HS256 while tokens are
    signed with JWT_ALGORITHM, so HS384/HS512 settings 401'd every request."""
    secret = "test-secret-at-least-64-chars-long-so-hs512-has-a-full-length-key"
    settings = _mock_settings(
        deployment_mode="standalone",
        jwt_secret=secret,
        jwt_algorithm=algorithm,
        environment="development",
    )
    token = _make_token(sub="u1", secret=secret, algorithm=algorithm)
    req = _mock_request(f"Bearer {token}")

    assert await get_current_user_id(req, settings) == "u1"


@pytest.mark.asyncio
async def test_get_current_user_id_refuses_an_algorithm_other_than_the_configured_one() -> None:
    secret = "test-secret-at-least-64-chars-long-so-hs512-has-a-full-length-key"
    settings = _mock_settings(
        deployment_mode="standalone",
        jwt_secret=secret,
        jwt_algorithm="HS512",
        environment="development",
    )
    token = _make_token(sub="u1", secret=secret, algorithm="HS256")
    req = _mock_request(f"Bearer {token}")

    with pytest.raises(HTTPException) as excinfo:
        await get_current_user_id(req, settings)
    assert excinfo.value.status_code == 401
