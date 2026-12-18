"""Azure AD JWT verification (Phase 10a).

Fetches JWKS from the tenant's OIDC discovery endpoint, caches keys in
memory (24h TTL), validates signature + issuer + audience + expiry.

The algorithm is pinned to RS256 here and never read from JWT_ALGORITHM
(which governs Composer's own HMAC session tokens), and the JWKS entry is
loaded as an RSA public key before verification, so an HS256 token signed
with the published public key cannot verify (algorithm confusion).

Public API: `verify_azure_jwt(token, tenant_id, expected_audience) -> claims`.
Raises AuthError on any failure.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import jwt as pyjwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from jwt.algorithms import RSAAlgorithm

from src.security.auth import AuthError

# Azure AD signs ID and access tokens with RS256. Pinned: never configurable.
_AZURE_ALGORITHMS = ["RS256"]

_JWKS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_JWKS_TTL_SECONDS = 24 * 60 * 60


async def _fetch_jwks(tenant_id: str) -> list[dict[str, Any]]:
    now = time.monotonic()
    cached = _JWKS_CACHE.get(tenant_id)
    if cached is not None and (now - cached[0]) < _JWKS_TTL_SECONDS:
        return cached[1]

    discovery_url = (
        f"https://login.microsoftonline.com/{tenant_id}/v2.0/.well-known/openid-configuration"
    )
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0)) as client:
        disc = await client.get(discovery_url)
        disc.raise_for_status()
        jwks_uri = disc.json()["jwks_uri"]
        jwks_resp = await client.get(jwks_uri)
        jwks_resp.raise_for_status()
        keys = jwks_resp.json()["keys"]

    _JWKS_CACHE[tenant_id] = (now, keys)
    return keys


def _find_key(keys: list[dict[str, Any]], kid: str) -> dict[str, Any] | None:
    for k in keys:
        if k.get("kid") == kid:
            return k
    return None


def _rsa_public_key(jwk: dict[str, Any]) -> RSAPublicKey:
    """Load a JWKS entry as an RSA public key; anything else is refused.

    Raises `jwt.InvalidKeyError` (or ValueError/TypeError on a malformed
    number) when the entry is not a usable RSA key.
    """
    key = RSAAlgorithm.from_jwk(jwk)
    if isinstance(key, RSAPrivateKey):
        # A JWKS should never publish private material; verify with the
        # public half only.
        return key.public_key()
    return key


async def verify_azure_jwt(
    token: str,
    *,
    tenant_id: str,
    expected_audience: str,
) -> dict[str, Any]:
    """Validate an Azure-issued JWT against the tenant's JWKS.

    Returns the decoded claims dict.  Raises AuthError on any validation
    failure (signature, issuer, audience, expiry).
    """
    try:
        unverified_header = pyjwt.get_unverified_header(token)
    except Exception as exc:
        # Broad on purpose: python-jose wrapped every header failure, and a
        # malformed token (including one that is not even encodable) must
        # surface as 401, never 500.
        raise AuthError(f"invalid Azure JWT header: {exc}") from exc

    kid = unverified_header.get("kid")
    if not kid:
        raise AuthError("Azure JWT missing kid header")

    keys = await _fetch_jwks(tenant_id)
    jwk = _find_key(keys, kid)
    if jwk is None:
        raise AuthError(f"unknown kid in Azure JWT: {kid}")

    issuer = f"https://login.microsoftonline.com/{tenant_id}/v2.0"

    try:
        public_key = _rsa_public_key(jwk)
    except (pyjwt.PyJWTError, ValueError, TypeError) as exc:
        raise AuthError(f"Azure JWT validation failed: unusable JWKS key: {exc}") from exc

    try:
        claims: dict[str, Any] = pyjwt.decode(
            token,
            public_key,
            algorithms=_AZURE_ALGORITHMS,
            audience=expected_audience,
            issuer=issuer,
        )
    except pyjwt.ExpiredSignatureError as exc:
        raise AuthError(f"Azure JWT expired: {exc}") from exc
    except pyjwt.PyJWTError as exc:
        raise AuthError(f"Azure JWT validation failed: {exc}") from exc

    if "at_hash" in claims:
        # python-jose refused this (no access token was given to check the
        # hash against); keep refusing it rather than silently ignore it.
        raise AuthError("Azure JWT validation failed: at_hash claim present but not checkable")
    return claims


__all__ = ["verify_azure_jwt"]
