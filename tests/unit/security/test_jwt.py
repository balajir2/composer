"""Tests for JWT primitives."""

import time

import pytest

from src.security.jwt import (
    TokenExpiredError,
    TokenVerificationError,
    create_access_token,
    create_password_change_token,
    create_refresh_token,
    verify_access_token,
    verify_password_change_token,
    verify_refresh_token,
)


def test_access_token_round_trip() -> None:
    token = create_access_token("user-123")
    payload = verify_access_token(token)
    assert payload.sub == "user-123"
    assert payload.type == "access"


def test_refresh_token_round_trip() -> None:
    token = create_refresh_token("user-abc")
    payload = verify_refresh_token(token)
    assert payload.sub == "user-abc"
    assert payload.type == "refresh"


def test_access_token_rejected_as_refresh() -> None:
    token = create_access_token("u")
    with pytest.raises(TokenVerificationError, match="type"):
        verify_refresh_token(token)


def test_refresh_token_rejected_as_access() -> None:
    token = create_refresh_token("u")
    with pytest.raises(TokenVerificationError, match="type"):
        verify_access_token(token)


def test_tampered_token_fails() -> None:
    token = create_access_token("u")
    tampered = token[:-4] + "AAAA"
    with pytest.raises(TokenVerificationError):
        verify_access_token(tampered)


def test_malformed_token_fails() -> None:
    with pytest.raises(TokenVerificationError):
        verify_access_token("not.a.jwt")


def test_expired_token_raises_specific_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import get_settings
    from src.security import jwt as jwt_module

    # Create a token at time T, then verify it at time T + TTL + 1 (after expiry).
    # Start at a fixed past time and token at T.
    fixed_past_time = 1000000
    monkeypatch.setattr(jwt_module, "_now", lambda: fixed_past_time)
    token = create_access_token("u")
    # Now set _now to return a time past the token's exp (fixed_past_time + ttl).
    settings = get_settings()
    future_time = fixed_past_time + settings.jwt_access_ttl_seconds + 100
    monkeypatch.setattr(jwt_module, "_now", lambda: future_time)
    with pytest.raises(TokenExpiredError):
        verify_access_token(token)


def test_create_and_verify_password_change_token() -> None:
    token = create_password_change_token("u1")
    payload = verify_password_change_token(token)
    assert payload.sub == "u1"
    assert payload.type == "password_change"


def test_password_change_token_rejects_access_token() -> None:
    access = create_access_token("u1")
    with pytest.raises(TokenVerificationError):
        verify_password_change_token(access)


def test_password_change_token_respects_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import get_settings

    monkeypatch.setenv("JWT_PASSWORD_CHANGE_TTL_SECONDS", "1")
    get_settings.cache_clear()
    token = create_password_change_token("u1")
    # `_now()` truncates `iat`/`exp` to whole seconds and PyJWT expires a token
    # once `exp <= now` (fractional now), so with a 1s TTL the token is expired
    # at most 1s after minting. The 2.2s sleep dates from python-jose, which
    # also truncated "now" and required `exp < now` (a 2.0s floor); it is kept
    # as a safe margin above both libraries' boundaries.
    time.sleep(2.2)
    with pytest.raises(TokenVerificationError):
        verify_password_change_token(token)
    get_settings.cache_clear()


def test_create_and_verify_approval_email_token() -> None:
    from src.security.jwt import create_approval_email_token, verify_approval_email_token

    token = create_approval_email_token(
        "exec-1", "approval-1", "approved", "reviewer@example.com", "2026-07-11T10:00:00+00:00"
    )
    payload = verify_approval_email_token(token)
    assert payload.sub == "exec-1"
    assert payload.node_id == "approval-1"
    assert payload.decision == "approved"
    assert payload.approver_email == "reviewer@example.com"
    assert payload.pending_since == "2026-07-11T10:00:00+00:00"
    assert payload.type == "approval_email"


def test_approval_email_token_rejects_access_token() -> None:
    from src.security.jwt import create_access_token, verify_approval_email_token

    access = create_access_token("u1")
    with pytest.raises(TokenVerificationError):
        verify_approval_email_token(access)


def test_approval_email_token_malformed_payload_raises_verification_error() -> None:
    """A structurally valid JWT whose claims don't match the payload model
    (e.g. missing required fields) must be rejected as a clean
    `TokenVerificationError`, not propagate pydantic's `ValidationError`."""
    import jwt as pyjwt

    from src.config import get_settings
    from src.security.jwt import verify_approval_email_token

    settings = get_settings()
    now = int(time.time())
    # Correct type/iat/exp so `_decode` and the type check both succeed, but
    # missing the required approval-specific claims (sub, node_id, decision,
    # approver_email, pending_since) so `model_validate` fails.
    incomplete_payload = {
        "type": "approval_email",
        "iat": now,
        "exp": now + 3600,
    }
    token = pyjwt.encode(incomplete_payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    with pytest.raises(TokenVerificationError):
        verify_approval_email_token(token)


def test_approval_email_token_respects_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import get_settings
    from src.security.jwt import create_approval_email_token, verify_approval_email_token

    monkeypatch.setenv("APPROVAL_LINK_TTL_HOURS", "0")
    get_settings.cache_clear()
    token = create_approval_email_token(
        "exec-1", "approval-1", "rejected", "reviewer@example.com", "2026-07-11T10:00:00+00:00"
    )
    time.sleep(2.2)
    with pytest.raises(TokenVerificationError):
        verify_approval_email_token(token)
    get_settings.cache_clear()
