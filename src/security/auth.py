"""Auth middleware primitives for Phase 7a.

`get_current_user_id` is the FastAPI dependency every user-scoped route
uses.  It dispatches between standalone (HS256 with Composer's JWT_SECRET)
and embedded (IEP-signed JWT) verification based on `settings.deployment_mode`.

Dev-mode fallback (ADR-0015): when `environment=development` AND no
Authorization header is present, return user_id='dev' to keep existing
integration tests working.  Unreachable when `environment=production`.

Implementation note: Phase 1's jwt.py (_decode) reads settings via
get_settings() internally and only decodes with Composer's own secret.
For auth.py we need to decode with arbitrary secrets (IEP's shared secret,
or to avoid coupling to Phase 1's internal wiring), so we call
`decode_hmac_jwt` with the secret we need, the same PyJWT wrapper Phase 1 uses.
"""

import contextlib
from typing import Any

import jwt as pyjwt
from fastapi import Depends, HTTPException, Request, status
from starlette.requests import HTTPConnection

from src.config import Settings, get_settings
from src.db.repos import users as users_repo
from src.db.runtime import request_sessionmaker
from src.security.jwt import (
    TokenVerificationError,
    decode_hmac_jwt,
    verify_access_token,
    verify_password_change_token,
)


class AuthError(HTTPException):
    """401 Unauthorized with a plain-text detail string.

    Raised by all auth primitives.  FastAPI returns this as HTTP 401.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def _extract_bearer(request: Request) -> str | None:
    """Return the raw JWT from 'Authorization: Bearer <token>', or None.

    Scheme comparison is case-insensitive; empty token after stripping → None.
    """
    header: str = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[len("bearer ") :].strip()
    return token or None


def _decode_hmac(token: str, secret: str, algorithms: list[str] | None = None) -> dict[str, Any]:
    """Decode and validate an HMAC-signed JWT (HS256 unless told otherwise).

    Raises AuthError on any failure (expired, bad signature, malformed).
    """
    algs = algorithms or ["HS256"]
    try:
        return decode_hmac_jwt(token, secret, algs)
    except pyjwt.ExpiredSignatureError as exc:
        raise AuthError(f"JWT has expired: {exc}") from exc
    except pyjwt.PyJWTError as exc:
        raise AuthError(f"invalid JWT: {exc}") from exc
    except Exception as exc:
        raise AuthError(f"JWT decode error: {type(exc).__name__}: {exc}") from exc


async def _verify_standalone_jwt(token: str, settings: Any) -> str:
    """Verify a session JWT signed with Composer's own JWT_SECRET.

    Accepts exactly the algorithm tokens are issued with (`JWT_ALGORITHM`, one of
    HS256/HS384/HS512, validated at startup), so the signer and this check cannot
    disagree. Returns the 'sub' claim (user_id).  Raises AuthError on any failure.
    """
    claims = _decode_hmac(token, settings.jwt_secret, [settings.jwt_algorithm])
    if claims.get("type") != "access":
        raise AuthError("JWT must be an access token")
    sub = claims.get("sub")
    if not sub:
        raise AuthError("JWT missing 'sub' claim")
    return str(sub)


async def _live_user(
    request: HTTPConnection, user_id: str, settings: Settings
) -> tuple[bool, users_repo.UserRecord | None]:
    """(checked, user). checked=False when the app has no database attached.

    Uses its own short session so the pooled connection is released before the
    route body runs.
    """
    sessionmaker = request_sessionmaker(request)
    if sessionmaker is None:
        if settings.environment != "development":
            # Fail closed in every environment but development: without the live
            # check a deactivated or must-change user's still-valid JWT would be
            # accepted (e.g. during shutdown, after the lifespan detached the
            # sessionmaker).
            raise AuthError("authentication unavailable")
        return False, None
    async with sessionmaker() as session:
        return True, await users_repo.get_by_id(session, user_id)


def _ensure_active(user: users_repo.UserRecord | None) -> users_repo.UserRecord:
    """Reject credentials for a deactivated or deleted standalone user."""
    if user is None:
        raise AuthError("user no longer exists")
    if not user.is_active:
        raise AuthError("account is deactivated")
    return user


async def verify_user_token(token: str, settings: Any) -> str:
    """Verify a bearer JWT using the configured deployment-mode trust model."""
    if settings.deployment_mode == "embedded":
        return await _verify_embedded_jwt(token, settings)
    return await _verify_standalone_jwt(token, settings)


async def _verify_embedded_jwt(token: str, settings: Any) -> str:
    """Verify an IEP-signed JWT.

    Phase 7a: HS256 shared-secret path only.
    Phase 7b (future): adds JWKS/RS256 path via settings.iep_jwks_url.

    Raises AuthError when:
    - iep_shared_secret is not configured
    - the token fails signature/expiry verification
    - the 'iss' claim doesn't match settings.iep_jwt_issuer (when set)
    - the 'sub' claim is absent
    """
    if not settings.iep_shared_secret:
        raise AuthError(
            "embedded mode: no IEP JWT verification configured "
            "(set IEP_JWKS_URL or IEP_SHARED_SECRET)"
        )

    claims = _decode_hmac(token, settings.iep_shared_secret)

    # Issuer check — only enforced when iep_jwt_issuer is configured.
    if settings.iep_jwt_issuer and claims.get("iss") != settings.iep_jwt_issuer:
        raise AuthError("IEP JWT issuer mismatch")

    sub = claims.get("sub")
    if not sub:
        raise AuthError("JWT missing 'sub' claim")

    return str(sub)


async def get_current_user_id(
    request: Request,
    settings: Settings = Depends(get_settings),  # pyright: ignore[reportCallIssue]
) -> str:
    """FastAPI dependency — returns the authenticated user_id.

    Routing logic:
    1. Extract Bearer token from Authorization header.
    2. If no token AND environment=development → return 'dev' (ADR-0015 fallback).
    3. If no token AND environment=production → raise 401.
    4. If deployment_mode=embedded → _verify_embedded_jwt.
    5. Otherwise (standalone) → _verify_standalone_jwt.

    All failure paths raise AuthError (HTTP 401).  No other exception escapes.
    """
    token = _extract_bearer(request)

    if token is None:
        if settings.environment == "development":
            return "dev"
        raise AuthError("missing Authorization header")

    user_id = await verify_user_token(token, settings)
    if settings.deployment_mode == "embedded":
        return user_id

    # Standalone tokens remain cryptographically valid after an account is
    # deactivated, or after an admin forces a password change on the user.
    # Check the live user row when the app has a database attached so
    # both conditions take effect immediately on every JWT route — otherwise
    # an existing session could keep refreshing (and calling every other
    # route) for up to 30 days without ever hitting the forced-change gate.
    # A pending mustChangePassword must cut off existing sessions immediately.
    checked, user = await _live_user(request, user_id, settings)
    if checked and _ensure_active(user).must_change_password:
        raise AuthError("password change required")
    return user_id


async def get_user_id_allow_password_change(
    request: Request,
    settings: Settings = Depends(get_settings),  # pyright: ignore[reportCallIssue]
) -> str:
    """Standalone-mode only. Accepts EITHER a normal access token (self-service
    change while already logged in) OR a password_change token (completing an
    admin-forced reset). Raises AuthError (401) for anything else — including
    refresh tokens, which must never authorize this endpoint.

    Like `get_current_user_id`, this also checks the live user row when the
    app has a database attached, so a deactivated account can't
    authenticate here even with a still-valid token (see the "Standalone
    tokens remain cryptographically valid..." comment above).
    """
    token = _extract_bearer(request)
    if token is None:
        raise AuthError("missing Authorization header")

    user_id: str | None = None
    with contextlib.suppress(TokenVerificationError):
        user_id = verify_access_token(token).sub
    if user_id is None:
        try:
            user_id = verify_password_change_token(token).sub
        except TokenVerificationError as exc:
            raise AuthError(f"invalid token: {exc}") from exc

    checked, user = await _live_user(request, user_id, settings)
    if checked:
        _ensure_active(user)
    return user_id


async def get_current_role(
    request: Request,
    settings: Settings = Depends(get_settings),  # pyright: ignore[reportCallIssue]
) -> tuple[str, str]:
    """Returns (user_id, role).  role is 'admin' or 'member'.

    Fetches the User row to read role.  Dev-mode fallback ('dev' user_id)
    returns 'member' — dev-mode is never admin unless the 'dev' User row
    is explicitly seeded with role=admin in the DB (which Composer's
    standalone auth does NOT do automatically).
    """
    user_id = await get_current_user_id(request, settings)

    # Fetch role from DB — cheap single-row lookup keyed on primary id.
    checked, user = await _live_user(request, user_id, settings)
    if not checked:
        return user_id, "member"
    return user_id, user.role.value if user is not None else "member"


async def ensure_admin(
    user_and_role: tuple[str, str] = Depends(get_current_role),
) -> str:
    """Admin-only gate.  Returns caller user_id.  Raises 403 if not admin."""
    user_id, role = user_and_role
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin role required")
    return user_id


__all__ = [
    "AuthError",
    "ensure_admin",
    "get_current_role",
    "get_current_user_id",
    "get_user_id_allow_password_change",
    "verify_user_token",
]
