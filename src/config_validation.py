"""Fail-fast execution timing and production configuration checks (P0-4).

Execution timing is checked at app creation in every environment;
production-only checks run at startup so a misconfigured deployment
refuses to serve broken behavior. Added after the 2026-07-11 incident where
BACKEND_PUBLIC_URL/FRONTEND_URL were never set in production —
approval/reset emails silently linked to http://localhost and nothing
failed until a human clicked a broken link.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.config import Settings

_LOCALHOST_MARKERS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")
_DEV_JWT_SECRET = "dev-only-not-for-production"
_DEV_DATABASE_URL = "postgresql://composer:composer@localhost:5432/composer"

# Minimum JWT_SECRET length per HMAC algorithm, in UTF-8 bytes: the key HMAC
# actually uses. A key shorter than the hash output weakens every token signed
# with it (RFC 7518 section 3.2). Architect decision Q9.
JWT_SECRET_MIN_BYTES: dict[str, int] = {"HS256": 32, "HS384": 48, "HS512": 64}


class ProductionConfigError(RuntimeError):
    """Raised when required configuration is missing or unsafe."""


def _is_localhost_url(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in _LOCALHOST_MARKERS)


def validate_execution_timing(settings: Settings) -> None:
    """Reject processing budgets that cannot fit within a Cloud Tasks delivery."""
    problems: list[str] = []
    if settings.execution_max_runtime_seconds <= 0:
        problems.append("EXECUTION_MAX_RUNTIME_SECONDS must be greater than 0.")
    if not 1 <= settings.execution_shutdown_grace_seconds <= 60:
        problems.append("EXECUTION_SHUTDOWN_GRACE_SECONDS must be between 1 and 60.")
    if settings.execution_dispatch_deadline_seconds > 1800:
        problems.append(
            "EXECUTION_MAX_RUNTIME_SECONDS + EXECUTION_SHUTDOWN_GRACE_SECONDS "
            "must not exceed 1800 seconds."
        )
    if problems:
        raise ProductionConfigError(
            "Refusing to start: invalid execution timing —\n- " + "\n- ".join(problems)
        )


def validate_hosted_environment(settings: Settings, environ: Mapping[str, str]) -> None:
    """Refuse to start on Cloud Run unless ENVIRONMENT is explicitly production.

    ENVIRONMENT defaults to development, and development turns every production
    check below off. A revision deployed without it (a hand-edited service, a
    config file missing the line) would otherwise start with dev defaults and
    serve real traffic. Cloud Run always sets K_SERVICE, so its presence means
    "hosted": fail closed there (ADR-0045).
    """
    if environ.get("K_SERVICE") and settings.environment != "production":
        raise ProductionConfigError(
            f"Refusing to start: running on Cloud Run (K_SERVICE={environ['K_SERVICE']!r}) "
            f"with ENVIRONMENT={settings.environment!r}. Set ENVIRONMENT=production."
        )


def validate_jwt_secret_present(settings: Settings) -> None:
    """Refuse an empty (or whitespace-only) JWT_SECRET in every environment.

    An empty HMAC key signs tokens anyone can forge. PyJWT would refuse it at
    the first sign or verify; failing here stops the process before it serves.
    """
    if not settings.jwt_secret.strip():
        raise ProductionConfigError(
            "Refusing to start: JWT_SECRET is empty — set a signing secret."
        )


def jwt_secret_length_problem(settings: Settings) -> str | None:
    """Describe why JWT_SECRET is too short for JWT_ALGORITHM, or return None.

    The message names the setting, the algorithm and the required length only:
    never the secret, any part of it, or its actual length.
    """
    minimum = JWT_SECRET_MIN_BYTES[settings.jwt_algorithm]
    if len(settings.jwt_secret.encode("utf-8")) < minimum:
        return (
            f"JWT_SECRET is shorter than {minimum} bytes, the minimum for "
            f"JWT_ALGORITHM={settings.jwt_algorithm} — set a longer random secret."
        )
    return None


def validate_production_config(
    settings: Settings, environ: Mapping[str, str] | None = None
) -> None:
    """Raise ProductionConfigError listing every problem found, if any.

    Execution timing and a non-empty JWT_SECRET are checked in all
    environments. Production additionally rejects localhost URLs, dev secrets
    and a JWT_SECRET shorter than JWT_ALGORITHM's minimum (Q9), which remain
    valid locally: CI's unit job and local development use short throwaway
    secrets with ENVIRONMENT=development, and Cloud Run cannot run outside
    production (validate_hosted_environment).
    """
    validate_execution_timing(settings)
    validate_hosted_environment(settings, os.environ if environ is None else environ)
    validate_jwt_secret_present(settings)
    if settings.environment != "production":
        return

    problems: list[str] = []

    if _is_localhost_url(settings.backend_public_url):
        problems.append(
            f"BACKEND_PUBLIC_URL={settings.backend_public_url!r} points at localhost — "
            "emailed approve/reject links would resolve to a developer's machine "
            "instead of the deployed backend."
        )
    if _is_localhost_url(settings.frontend_url):
        problems.append(
            f"FRONTEND_URL={settings.frontend_url!r} points at localhost — post-"
            "decision redirects and password-reset links would resolve to a "
            "developer's machine instead of the deployed frontend."
        )
    if settings.jwt_secret == _DEV_JWT_SECRET:
        problems.append("JWT_SECRET is still the development default — set a real secret.")
    if (length_problem := jwt_secret_length_problem(settings)) is not None:
        problems.append(length_problem)
    if not settings.database_url or settings.database_url == _DEV_DATABASE_URL:
        problems.append("DATABASE_URL is unset or still the local development default.")
    if not settings.encryption_key:
        problems.append("ENCRYPTION_KEY is unset — stored secrets cannot be encrypted.")
    if not settings.cloud_tasks_service_account:
        problems.append(
            "CLOUD_TASKS_SERVICE_ACCOUNT is unset — /internal/* (claim-and-run, sweep, "
            "poll-file-triggers) cannot authenticate Cloud Tasks/Scheduler callers."
        )

    if problems:
        raise ProductionConfigError(
            "Refusing to start: unsafe production configuration —\n- " + "\n- ".join(problems)
        )


__all__ = [
    "JWT_SECRET_MIN_BYTES",
    "ProductionConfigError",
    "jwt_secret_length_problem",
    "validate_execution_timing",
    "validate_hosted_environment",
    "validate_jwt_secret_present",
    "validate_production_config",
]
