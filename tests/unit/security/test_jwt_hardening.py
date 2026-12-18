"""Hostile-token tests for every JWT verification path (PyJWT migration).

Covers Composer's own HMAC session tokens (`src.security.jwt`), the standalone
and embedded auth dependencies (`src.security.auth`), the embedded `/auth/me`
claims echo (`decode_hmac_jwt`), and Azure SSO (`src.security.sso_azure`).

Tokens that PyJWT refuses to *create* (alg=none with a signature slot, HS256
keyed with a public key) are assembled by hand so each test exercises the
verifier, not the encoder.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from src.config import get_settings
from src.security.auth import (
    AuthError,
    _verify_embedded_jwt,  # pyright: ignore[reportPrivateUsage]
    _verify_standalone_jwt,  # pyright: ignore[reportPrivateUsage]
)
from src.security.jwt import (
    TokenExpiredError,
    TokenVerificationError,
    create_access_token,
    decode_hmac_jwt,
    verify_access_token,
)
from src.security.sso_azure import (
    _JWKS_CACHE,  # pyright: ignore[reportPrivateUsage]
    verify_azure_jwt,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

# 64 bytes: long enough for HS512, so PyJWT emits no short-key warning.
_SECRET = "s" * 64
_IEP_SECRET = "i" * 64
_TENANT = "hardening-tenant"
_AUD = "api://composer"
_ISS = f"https://login.microsoftonline.com/{_TENANT}/v2.0"
_KID = "hardening-kid"


# ─── helpers ─────────────────────────────────────────────────────────────────


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _segment(obj: Any) -> str:
    return _b64(json.dumps(obj).encode())


def _hand_hmac(header: dict[str, Any], payload: dict[str, Any], key: bytes) -> str:
    """Build an HS256 token by hand, keyed with arbitrary bytes (e.g. a public key)."""
    signing_input = f"{_segment(header)}.{_segment(payload)}"
    sig = hmac.new(key, signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(sig)}"


def _unsigned(payload: dict[str, Any], header: dict[str, Any] | None = None) -> str:
    """An alg=none token with an empty signature segment."""
    head = {"alg": "none", "typ": "JWT"} if header is None else header
    return f"{_segment(head)}.{_segment(payload)}."


def _session_claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {"sub": "user-1", "type": "access", "iat": now, "exp": now + 600}
    claims.update(overrides)
    return claims


def _hs(claims: dict[str, Any], secret: str = _SECRET, algorithm: str = "HS256") -> str:
    return pyjwt.encode(claims, secret, algorithm=algorithm)


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Settings with a known 64-byte JWT_SECRET and HS256."""
    monkeypatch.setenv("JWT_SECRET", _SECRET)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _mock_settings(*, mode: str = "standalone", iep_issuer: str = "") -> Any:
    s = MagicMock()
    s.deployment_mode = mode
    s.environment = "production"
    s.jwt_secret = _SECRET
    # Set explicitly: a MagicMock attribute would make every decode refuse for the
    # wrong reason (bad allowlist) and hide whether each negative test really bites.
    s.jwt_algorithm = "HS256"
    s.iep_shared_secret = _IEP_SECRET
    s.iep_jwt_issuer = iep_issuer
    return s


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _public_pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def _public_der(key: rsa.RSAPrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def _private_pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _jwk(key: rsa.RSAPrivateKey, kid: str = _KID) -> dict[str, Any]:
    jwk: dict[str, Any] = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update({"kid": kid, "use": "sig"})
    return jwk


@pytest.fixture
def azure_jwks(rsa_key: rsa.RSAPrivateKey) -> Iterator[list[dict[str, Any]]]:
    """Seed the JWKS cache so no network call is made."""
    keys = [_jwk(rsa_key)]
    _JWKS_CACHE.clear()
    _JWKS_CACHE[_TENANT] = (time.monotonic(), keys)
    yield keys
    _JWKS_CACHE.clear()


def _azure_claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": _ISS,
        "aud": _AUD,
        "email": "alice@example.com",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


def _rs(key: rsa.RSAPrivateKey, claims: dict[str, Any], kid: str = _KID) -> str:
    return pyjwt.encode(claims, _private_pem(key), algorithm="RS256", headers={"kid": kid})


async def _azure(token: str) -> dict[str, Any]:
    return await verify_azure_jwt(token, tenant_id=_TENANT, expected_audience=_AUD)


_MALFORMED = [
    pytest.param("", id="empty"),
    pytest.param("garbage", id="garbage"),
    pytest.param("a.b", id="two-segments"),
    pytest.param("a.b.c.d", id="four-segments"),
    pytest.param("!!!!.@@@@.####", id="bad-base64"),
    pytest.param(
        f"{_b64(b'{not json')}.{_segment({'sub': 'x'})}.{_b64(b'x')}", id="bad-json-header"
    ),
    pytest.param(
        f"{_segment({'alg': 'HS256', 'typ': 'JWT'})}.{_b64(b'{not json')}.{_b64(b'x')}",
        id="bad-json-payload",
    ),
    pytest.param(f"{_segment(['alg'])}.{_segment({'sub': 'x'})}.{_b64(b'x')}", id="header-array"),
]


# ─── HMAC allowlist ──────────────────────────────────────────────────────────


def test_decode_hmac_jwt_refuses_non_hmac_allowlist() -> None:
    token = _hs(_session_claims())
    for bad in (["RS256"], ["HS256", "RS256"], ["none"], []):
        with pytest.raises(ValueError, match="HMAC decode"):
            decode_hmac_jwt(token, _SECRET, bad)


@pytest.mark.parametrize("algorithm", ["HS384", "HS512"])
def test_session_round_trip_with_other_hmac_algorithms(
    monkeypatch: pytest.MonkeyPatch, algorithm: str
) -> None:
    monkeypatch.setenv("JWT_SECRET", _SECRET)
    monkeypatch.setenv("JWT_ALGORITHM", algorithm)
    get_settings.cache_clear()
    try:
        token = create_access_token("user-9")
        assert pyjwt.get_unverified_header(token)["alg"] == algorithm
        assert verify_access_token(token).sub == "user-9"
    finally:
        get_settings.cache_clear()


# ─── session tokens (src.security.jwt) ───────────────────────────────────────


@pytest.mark.usefixtures("configured")
def test_session_valid_token_verifies() -> None:
    assert verify_access_token(_hs(_session_claims())).sub == "user-1"


def test_session_refuses_public_key_as_hmac_secret(
    monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey
) -> None:
    """Algorithm confusion (CVE-2026-85394 shape): the session decoder is keyed
    with the RSA public key itself and the token is a genuine HS256 MAC over
    those bytes, so the only thing that stops it is the refusal to use an
    asymmetric key as an HMAC secret. Review finding M-3: the previous version
    also checked a token against an unrelated secret, which proved nothing."""
    public = _public_pem(rsa_key)
    monkeypatch.setenv("JWT_SECRET", public.decode())
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    get_settings.cache_clear()
    try:
        token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), public)
        with pytest.raises(TokenVerificationError, match="asymmetric key"):
            verify_access_token(token)
    finally:
        get_settings.cache_clear()


def test_pyjwt_refuses_der_public_key_as_hmac_secret(rsa_key: rsa.RSAPrivateKey) -> None:
    """The DER form cannot be a JWT_SECRET (settings are text), so this pins the
    library behaviour python-jose lacked: a DER key passed as raw bytes is still
    refused, even though the token is a valid MAC over those bytes."""
    public = _public_der(rsa_key)
    token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), public)
    with pytest.raises(pyjwt.InvalidKeyError, match="asymmetric key"):
        pyjwt.decode(token, public, algorithms=["HS256"])


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("header_alg", ["none", "None", "NONE"])
def test_session_refuses_unsigned_token(header_alg: str) -> None:
    token = _unsigned(_session_claims(), {"alg": header_alg, "typ": "JWT"})
    with pytest.raises(TokenVerificationError):
        verify_access_token(token)


@pytest.mark.usefixtures("configured")
def test_session_refuses_unsigned_token_with_hs256_header() -> None:
    """alg says HS256 but the signature segment is empty."""
    token = _unsigned(_session_claims(), {"alg": "HS256", "typ": "JWT"})
    with pytest.raises(TokenVerificationError):
        verify_access_token(token)


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("algorithm", ["HS384", "HS512"])
def test_session_refuses_other_hmac_algorithm_than_configured(algorithm: str) -> None:
    token = _hs(_session_claims(), algorithm=algorithm)
    with pytest.raises(TokenVerificationError, match="alg"):
        verify_access_token(token)


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("aud", ["api://composer", "", ["a", "b"], []])
def test_session_refuses_any_audience(aud: Any) -> None:
    """No audience is expected, so any `aud` claim (even empty) is refused."""
    with pytest.raises(TokenVerificationError, match="audience"):
        verify_access_token(_hs(_session_claims(aud=aud)))


@pytest.mark.usefixtures("configured")
def test_session_refuses_at_hash() -> None:
    with pytest.raises(TokenVerificationError, match="at_hash"):
        verify_access_token(_hs(_session_claims(at_hash="abc")))


@pytest.mark.usefixtures("configured")
def test_session_refuses_expired() -> None:
    now = int(time.time())
    with pytest.raises(TokenExpiredError):
        verify_access_token(_hs(_session_claims(iat=now - 100, exp=now - 10)))


@pytest.mark.usefixtures("configured")
def test_session_refuses_not_yet_valid() -> None:
    with pytest.raises(TokenVerificationError, match="not yet valid"):
        verify_access_token(_hs(_session_claims(nbf=int(time.time()) + 3600)))


@pytest.mark.usefixtures("configured")
def test_session_refuses_future_iat() -> None:
    """PyJWT refuses an `iat` in the future; python-jose did not (tightening)."""
    with pytest.raises(TokenVerificationError, match="not yet valid"):
        verify_access_token(_hs(_session_claims(iat=int(time.time()) + 3600)))


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("claim", ["exp", "nbf", "iat"])
@pytest.mark.parametrize("value", ["soon", None, [1]])
def test_session_refuses_non_numeric_time_claims(claim: str, value: Any) -> None:
    """Never a TypeError (500): always a TokenVerificationError (401)."""
    with pytest.raises(TokenVerificationError):
        verify_access_token(_hs(_session_claims(**{claim: value})))


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("sub", [123, None, ["x"]])
def test_session_refuses_non_string_sub(sub: Any) -> None:
    with pytest.raises(TokenVerificationError):
        verify_access_token(_hs(_session_claims(sub=sub)))


@pytest.mark.usefixtures("configured")
def test_session_refuses_tampered_payload() -> None:
    header, _, sig = _hs(_session_claims()).split(".")
    forged = f"{header}.{_segment(_session_claims(sub='admin'))}.{sig}"
    with pytest.raises(TokenVerificationError, match="Signature"):
        verify_access_token(forged)


@pytest.mark.usefixtures("configured")
def test_session_refuses_tampered_signature() -> None:
    header, payload, sig = _hs(_session_claims()).split(".")
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    with pytest.raises(TokenVerificationError):
        verify_access_token(f"{header}.{payload}.{flipped}")


@pytest.mark.usefixtures("configured")
def test_session_refuses_wrong_secret() -> None:
    with pytest.raises(TokenVerificationError, match="Signature"):
        verify_access_token(_hs(_session_claims(), secret="w" * 64))


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("token", _MALFORMED)
def test_session_refuses_malformed(token: str) -> None:
    with pytest.raises(TokenVerificationError):
        verify_access_token(token)


@pytest.mark.usefixtures("configured")
def test_session_refuses_non_object_payload() -> None:
    signing_input = f"{_segment({'alg': 'HS256', 'typ': 'JWT'})}.{_segment(['sub'])}"
    sig = hmac.new(_SECRET.encode(), signing_input.encode(), hashlib.sha256).digest()
    with pytest.raises(TokenVerificationError, match="json object"):
        verify_access_token(f"{signing_input}.{_b64(sig)}")


# ─── auth dependencies (src.security.auth) ───────────────────────────────────


async def test_standalone_valid_token() -> None:
    assert await _verify_standalone_jwt(_hs(_session_claims()), _mock_settings()) == "user-1"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(_unsigned(_session_claims()), id="alg-none"),
        pytest.param(_hs(_session_claims(), algorithm="HS384"), id="hs384"),
        pytest.param(_hs(_session_claims(aud="x")), id="audience"),
        pytest.param(_hs(_session_claims(aud="")), id="empty-audience"),
        pytest.param(_hs(_session_claims(exp=int(time.time()) - 10)), id="expired"),
        pytest.param(_hs(_session_claims(nbf=int(time.time()) + 3600)), id="nbf-future"),
        pytest.param(_hs(_session_claims(exp=None)), id="exp-null"),
        pytest.param(_hs(_session_claims(), secret="w" * 64), id="wrong-secret"),
        *_MALFORMED,
    ],
)
async def test_standalone_and_embedded_refuse(token: str) -> None:
    with pytest.raises(AuthError):
        await _verify_standalone_jwt(token, _mock_settings())
    with pytest.raises(AuthError):
        await _verify_embedded_jwt(token, _mock_settings(mode="embedded"))


@pytest.mark.parametrize("encoding", ["pem", "der"])
async def test_standalone_and_embedded_refuse_public_key_hmac(
    rsa_key: rsa.RSAPrivateKey, encoding: str
) -> None:
    public = _public_pem(rsa_key) if encoding == "pem" else _public_der(rsa_key)
    token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), public)
    with pytest.raises(AuthError):
        await _verify_standalone_jwt(token, _mock_settings())
    with pytest.raises(AuthError):
        await _verify_embedded_jwt(token, _mock_settings(mode="embedded"))


async def test_standalone_refuses_rs256_token(rsa_key: rsa.RSAPrivateKey) -> None:
    token = _rs(rsa_key, _session_claims())
    with pytest.raises(AuthError, match="alg"):
        await _verify_standalone_jwt(token, _mock_settings())


async def test_embedded_valid_and_wrong_issuer() -> None:
    settings = _mock_settings(mode="embedded", iep_issuer="https://iep.test")
    good = _hs(_session_claims(iss="https://iep.test"), secret=_IEP_SECRET)
    assert await _verify_embedded_jwt(good, settings) == "user-1"
    bad = _hs(_session_claims(iss="https://attacker.test"), secret=_IEP_SECRET)
    with pytest.raises(AuthError, match="issuer mismatch"):
        await _verify_embedded_jwt(bad, settings)
    missing = _hs(_session_claims(), secret=_IEP_SECRET)
    with pytest.raises(AuthError, match="issuer mismatch"):
        await _verify_embedded_jwt(missing, settings)


# ─── Azure SSO (src.security.sso_azure) ──────────────────────────────────────


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_valid_token(rsa_key: rsa.RSAPrivateKey) -> None:
    claims = await _azure(_rs(rsa_key, _azure_claims()))
    assert claims["email"] == "alice@example.com"


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_ignores_jwt_algorithm_setting(
    monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey
) -> None:
    """RS256 stays pinned whatever JWT_ALGORITHM says; HS* never verifies here."""
    monkeypatch.setenv("JWT_ALGORITHM", "HS512")
    get_settings.cache_clear()
    try:
        assert (await _azure(_rs(rsa_key, _azure_claims())))["aud"] == _AUD
        hs512 = pyjwt.encode(_azure_claims(), _SECRET, algorithm="HS512", headers={"kid": _KID})
        with pytest.raises(AuthError, match="alg"):
            await _azure(hs512)
    finally:
        get_settings.cache_clear()


@pytest.mark.usefixtures("azure_jwks")
@pytest.mark.parametrize("material", ["pem", "der", "jwk-n"])
async def test_azure_refuses_hs256_signed_with_public_key(
    rsa_key: rsa.RSAPrivateKey, material: str
) -> None:
    """Algorithm confusion against the verifier that actually holds the public key."""
    if material == "pem":
        key = _public_pem(rsa_key)
    elif material == "der":
        key = _public_der(rsa_key)
    else:
        key = json.dumps(_jwk(rsa_key)).encode()
    token = _hand_hmac({"alg": "HS256", "typ": "JWT", "kid": _KID}, _azure_claims(), key)
    with pytest.raises(AuthError, match="alg"):
        await _azure(token)


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_plain_hs256(rsa_key: rsa.RSAPrivateKey) -> None:
    del rsa_key
    token = pyjwt.encode(_azure_claims(), _SECRET, algorithm="HS256", headers={"kid": _KID})
    with pytest.raises(AuthError, match="alg"):
        await _azure(token)


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_unsigned() -> None:
    token = _unsigned(_azure_claims(), {"alg": "none", "typ": "JWT", "kid": _KID})
    with pytest.raises(AuthError):
        await _azure(token)


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_unknown_kid(rsa_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(AuthError, match="unknown kid"):
        await _azure(_rs(rsa_key, _azure_claims(), kid="other-kid"))


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_missing_kid(rsa_key: rsa.RSAPrivateKey) -> None:
    token = pyjwt.encode(_azure_claims(), _private_pem(rsa_key), algorithm="RS256")
    with pytest.raises(AuthError, match="missing kid"):
        await _azure(token)


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_token_signed_by_another_key() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthError, match="Signature"):
        await _azure(_rs(other, _azure_claims()))


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"aud": "api://other"}, "audience|Audience"),
        ({"aud": ["api://other", "api://more"]}, "audience|Audience"),
        ({"aud": None}, "aud"),
        ({"iss": "https://login.microsoftonline.com/evil/v2.0"}, "issuer"),
        ({"iss": None}, "iss"),
        ({"exp": int(time.time()) - 10}, "expired"),
        ({"nbf": int(time.time()) + 3600}, "not yet valid"),
        ({"iat": int(time.time()) + 3600}, "not yet valid"),
        ({"exp": "later"}, "Expiration"),
        ({"at_hash": "abc"}, "at_hash"),
    ],
)
@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_bad_claims(
    rsa_key: rsa.RSAPrivateKey, overrides: dict[str, Any], match: str
) -> None:
    with pytest.raises(AuthError, match=match):
        await _azure(_rs(rsa_key, _azure_claims(**overrides)))


@pytest.mark.usefixtures("azure_jwks")
async def test_azure_refuses_tampered_payload(rsa_key: rsa.RSAPrivateKey) -> None:
    header, _, sig = _rs(rsa_key, _azure_claims()).split(".")
    forged = f"{header}.{_segment(_azure_claims(email='admin@example.com'))}.{sig}"
    with pytest.raises(AuthError, match="Signature"):
        await _azure(forged)


@pytest.mark.usefixtures("azure_jwks")
@pytest.mark.parametrize("token", [*_MALFORMED, pytest.param("\ud800.a.b", id="unencodable")])
async def test_azure_refuses_malformed(token: str) -> None:
    with pytest.raises(AuthError):
        await _azure(token)


@pytest.mark.parametrize(
    "jwk",
    [
        pytest.param({"kty": "oct", "kid": _KID, "k": _b64(_SECRET.encode())}, id="oct"),
        pytest.param({"kty": "RSA", "kid": _KID}, id="rsa-without-n-e"),
        pytest.param({"kty": "RSA", "kid": _KID, "n": 5, "e": "AQAB"}, id="rsa-bad-n"),
    ],
)
async def test_azure_refuses_unusable_jwks_entry(
    rsa_key: rsa.RSAPrivateKey, jwk: dict[str, Any]
) -> None:
    """A JWKS entry that is not an RSA public key is refused with 401, not 500."""
    _JWKS_CACHE.clear()
    _JWKS_CACHE[_TENANT] = (time.monotonic(), [jwk])
    try:
        with pytest.raises(AuthError, match="unusable JWKS key"):
            await _azure(_rs(rsa_key, _azure_claims()))
        hs = pyjwt.encode(_azure_claims(), _SECRET, algorithm="HS256", headers={"kid": _KID})
        with pytest.raises(AuthError):
            await _azure(hs)
    finally:
        _JWKS_CACHE.clear()


async def test_azure_verifies_with_public_half_of_private_jwk(
    rsa_key: rsa.RSAPrivateKey,
) -> None:
    private_jwk: dict[str, Any] = RSAAlgorithm.to_jwk(rsa_key, as_dict=True)
    private_jwk["kid"] = _KID
    _JWKS_CACHE.clear()
    _JWKS_CACHE[_TENANT] = (time.monotonic(), [private_jwk])
    try:
        assert (await _azure(_rs(rsa_key, _azure_claims())))["iss"] == _ISS
    finally:
        _JWKS_CACHE.clear()


# ─── embedded /auth/me claims echo ───────────────────────────────────────────


def test_claims_echo_decoder_refuses_hostile_tokens(rsa_key: rsa.RSAPrivateKey) -> None:
    """`/auth/me` re-decodes the IEP token with `decode_hmac_jwt(..., ["HS256"])`."""
    hostile = [
        _unsigned(_session_claims()),
        _hs(_session_claims(), secret=_IEP_SECRET, algorithm="HS512"),
        _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), _public_pem(rsa_key)),
        _rs(rsa_key, _session_claims()),
    ]
    for token in hostile:
        with pytest.raises(pyjwt.PyJWTError):
            decode_hmac_jwt(token, _IEP_SECRET, ["HS256"])


# ─── self-review regressions ─────────────────────────────────────────────────


def test_empty_secret_never_verifies() -> None:
    """python-jose would sign and verify with an empty HMAC key, so a server whose
    secret was blank accepted tokens anyone could mint. PyJWT refuses the key."""
    token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), b"")
    with pytest.raises(pyjwt.InvalidKeyError, match="empty"):
        decode_hmac_jwt(token, "", ["HS256"])


async def test_standalone_with_blank_secret_is_401_not_200() -> None:
    token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), b"")
    settings = _mock_settings()
    settings.jwt_secret = ""
    with pytest.raises(AuthError):
        await _verify_standalone_jwt(token, settings)


@pytest.mark.usefixtures("configured")
def test_session_refuses_unencoded_payload_header() -> None:
    """RFC 7797 `b64: false` with the payload moved out of the token is refused."""
    header = _segment({"alg": "HS256", "b64": False, "crit": ["b64"]})
    signing_input = f"{header}.".encode() + json.dumps(_session_claims()).encode()
    sig = _b64(hmac.new(_SECRET.encode(), signing_input, hashlib.sha256).digest())
    with pytest.raises(TokenVerificationError, match="detached_payload"):
        verify_access_token(f"{header}..{sig}")


@pytest.mark.usefixtures("configured")
def test_session_refuses_unknown_crit_extension() -> None:
    token = pyjwt.encode(
        _session_claims(), _SECRET, algorithm="HS256", headers={"crit": ["exp-ext"]}
    )
    with pytest.raises(TokenVerificationError):
        verify_access_token(token)


# ─── Intentional stricter-than-python-jose behaviour (architect Q10) ─────────
# Each change PyJWT brought is a deliberate security tightening. These tests
# pin it on every HMAC path (session decode, standalone, embedded/IEP) so a
# future dependency change cannot silently loosen it. A refusal must surface as
# TokenVerificationError (session decode) or AuthError (HTTP 401), never as a
# 500. Every token is otherwise valid for the path it is sent to, so each test
# fails if its protection is removed.


async def _refused_on_every_path(
    session_token: str, standalone_token: str, embedded_token: str
) -> None:
    with pytest.raises(TokenVerificationError):
        verify_access_token(session_token)
    with pytest.raises(AuthError) as standalone:
        await _verify_standalone_jwt(standalone_token, _mock_settings())
    assert standalone.value.status_code == 401
    with pytest.raises(AuthError) as embedded:
        await _verify_embedded_jwt(embedded_token, _mock_settings(mode="embedded"))
    assert embedded.value.status_code == 401


async def _accepted_on_every_path(claims: dict[str, Any]) -> None:
    assert verify_access_token(_hs(claims)).sub == "user-1"
    assert await _verify_standalone_jwt(_hs(claims), _mock_settings()) == "user-1"
    embedded = _mock_settings(mode="embedded")
    assert await _verify_embedded_jwt(_hs(claims, secret=_IEP_SECRET), embedded) == "user-1"


# (2) A future `iat` is refused.


@pytest.mark.usefixtures("configured")
async def test_q10_future_iat_is_refused_on_every_path() -> None:
    claims = _session_claims(iat=int(time.time()) + 3600)
    await _refused_on_every_path(_hs(claims), _hs(claims), _hs(claims, secret=_IEP_SECRET))


# (3) Expiry is enforced exactly at `exp` (python-jose allowed the whole second).


@pytest.mark.usefixtures("configured")
async def test_q10_token_expires_exactly_at_exp_on_every_path() -> None:
    now = int(time.time())
    at_exp = _session_claims(iat=now - 60, exp=now)
    await _refused_on_every_path(_hs(at_exp), _hs(at_exp), _hs(at_exp, secret=_IEP_SECRET))
    # The control: the same token a few seconds before `exp` is accepted.
    await _accepted_on_every_path(_session_claims(iat=now - 60, exp=now + 5))


# (4) Malformed time claims are a 401, never a 500.


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize("claim", ["exp", "nbf", "iat"])
@pytest.mark.parametrize("value", ["soon", None, [1], {"t": 1}, "1e999"])
async def test_q10_non_numeric_time_claims_are_401_on_every_path(claim: str, value: Any) -> None:
    claims = _session_claims(**{claim: value})
    await _refused_on_every_path(_hs(claims), _hs(claims), _hs(claims, secret=_IEP_SECRET))


@pytest.mark.parametrize("claim", ["exp", "nbf", "iat"])
@pytest.mark.parametrize("mode", ["standalone", "embedded"])
def test_q10_non_numeric_time_claims_are_http_401(claim: str, mode: str) -> None:
    """Through the real FastAPI dependency: the client sees 401, not 500."""
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from src.security.auth import get_current_user_id

    app = FastAPI()

    @app.get("/whoami")
    async def whoami(user_id: str = Depends(get_current_user_id)) -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"user_id": user_id}

    settings = _mock_settings(mode=mode)
    # No database is attached here; development skips the live-user lookup (which
    # would otherwise fail closed with its own 401) so the control below can pass.
    settings.environment = "development"
    app.dependency_overrides[get_settings] = lambda: settings
    secret = _IEP_SECRET if mode == "embedded" else _SECRET
    token = _hs(_session_claims(**{claim: "soon"}), secret=secret)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/whoami", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    # The control: a well-formed token for the same mode gets past verification.
    good = _hs(_session_claims(), secret=secret)
    with TestClient(app, raise_server_exceptions=False) as client:
        ok = client.get("/whoami", headers={"Authorization": f"Bearer {good}"})
    assert ok.status_code == 200
    assert ok.json() == {"user_id": "user-1"}


# (5) Unsupported `crit` extensions and RFC 7797 `b64: false` are refused.


def _crit_token(secret: str) -> str:
    return pyjwt.encode(_session_claims(), secret, algorithm="HS256", headers={"crit": ["exp-ext"]})


def _b64_false_token(secret: str) -> str:
    """An attached-payload b64:false token: a valid MAC over the raw payload."""
    header = _segment({"alg": "HS256", "b64": False, "crit": ["b64"]})
    payload = json.dumps(_session_claims())
    signing_input = f"{header}.".encode() + payload.encode()
    sig = _b64(hmac.new(secret.encode(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


@pytest.mark.usefixtures("configured")
async def test_q10_unsupported_crit_header_is_refused_on_every_path() -> None:
    await _refused_on_every_path(
        _crit_token(_SECRET), _crit_token(_SECRET), _crit_token(_IEP_SECRET)
    )


@pytest.mark.usefixtures("configured")
async def test_q10_b64_false_header_is_refused_on_every_path() -> None:
    await _refused_on_every_path(
        _b64_false_token(_SECRET), _b64_false_token(_SECRET), _b64_false_token(_IEP_SECRET)
    )


# (6) Empty and key-shaped HMAC secrets are refused. Each token is a genuine MAC
# keyed with the very same secret, so only the key-shape refusal stops it.


def _key_shaped_secrets(rsa_key: rsa.RSAPrivateKey) -> dict[str, str]:
    return {
        "pem-public": _public_pem(rsa_key).decode(),
        "pem-private": _private_pem(rsa_key).decode(),
        "ssh-public": "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC7 composer@test",
        "jwk-rsa": json.dumps(_jwk(rsa_key)),
        "jwk-oct": json.dumps({"kty": "oct", "k": _b64(b"k" * 32)}),
    }


@pytest.mark.parametrize("shape", ["pem-public", "pem-private", "ssh-public", "jwk-rsa", "jwk-oct"])
async def test_q10_key_shaped_secret_is_refused_on_every_path(
    monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey, shape: str
) -> None:
    secret = _key_shaped_secrets(rsa_key)[shape]
    token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), secret.encode())
    monkeypatch.setenv("JWT_SECRET", secret)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    get_settings.cache_clear()
    try:
        with pytest.raises(TokenVerificationError):
            verify_access_token(token)
    finally:
        get_settings.cache_clear()
    standalone = _mock_settings()
    standalone.jwt_secret = secret
    with pytest.raises(AuthError):
        await _verify_standalone_jwt(token, standalone)
    embedded = _mock_settings(mode="embedded")
    embedded.iep_shared_secret = secret
    with pytest.raises(AuthError):
        await _verify_embedded_jwt(token, embedded)


async def test_q10_empty_secret_is_refused_on_session_and_standalone_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty JWT_SECRET also refuses to start (Q9); this pins the runtime refusal.
    The embedded path treats an empty IEP_SHARED_SECRET as "not configured"."""
    token = _hand_hmac({"alg": "HS256", "typ": "JWT"}, _session_claims(), b"")
    monkeypatch.setenv("JWT_SECRET", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(TokenVerificationError, match="empty"):
            verify_access_token(token)
    finally:
        get_settings.cache_clear()
    settings = _mock_settings()
    settings.jwt_secret = ""
    with pytest.raises(AuthError):
        await _verify_standalone_jwt(token, settings)
    embedded = _mock_settings(mode="embedded")
    embedded.iep_shared_secret = ""
    with pytest.raises(AuthError):
        await _verify_embedded_jwt(token, embedded)
