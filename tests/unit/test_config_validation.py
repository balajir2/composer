"""Tests for fail-fast production configuration validation (P0-4).

The 2026-07-11 incident this guards against: BACKEND_PUBLIC_URL and
FRONTEND_URL were never set in production, so approval/reset emails
silently linked to http://localhost — the app looked fully deployed and
nothing failed until a human clicked a broken link.
"""

from typing import Any

import pytest

from src.config import Settings
from src.config_validation import ProductionConfigError, validate_production_config


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "environment": "production",
        "backend_public_url": "https://api.example.com",
        "frontend_url": "https://www.example.com",
        "jwt_secret": "a-real-production-secret-not-the-dev-default",
        "database_url": "postgresql://user:pass@prod-host:5432/composer",
        "encryption_key": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        "cloud_tasks_service_account": "composer-tasks@example-project.iam.gserviceaccount.com",
    }
    base.update(overrides)
    return Settings(**base)  # pyright: ignore[reportCallIssue]


def test_fully_configured_production_settings_pass() -> None:
    validate_production_config(_settings())


def test_development_environment_allows_local_service_defaults() -> None:
    """Dev defaults (localhost URLs, dev JWT secret) are expected locally
    — only environment == "production" enforces deployed service settings."""
    validate_production_config(
        Settings(environment="development")  # pyright: ignore[reportCallIssue]
    )


def test_localhost_backend_public_url_blocks_startup() -> None:
    with pytest.raises(ProductionConfigError, match="BACKEND_PUBLIC_URL"):
        validate_production_config(_settings(backend_public_url="http://localhost:8000"))


def test_localhost_frontend_url_blocks_startup() -> None:
    with pytest.raises(ProductionConfigError, match="FRONTEND_URL"):
        validate_production_config(_settings(frontend_url="http://localhost:3000"))


def test_dev_jwt_secret_blocks_startup() -> None:
    with pytest.raises(ProductionConfigError, match="JWT_SECRET"):
        validate_production_config(_settings(jwt_secret="dev-only-not-for-production"))


def test_dev_database_url_blocks_startup() -> None:
    with pytest.raises(ProductionConfigError, match="DATABASE_URL"):
        validate_production_config(
            _settings(database_url="postgresql://composer:composer@localhost:5432/composer")
        )


def test_missing_encryption_key_blocks_startup() -> None:
    with pytest.raises(ProductionConfigError, match="ENCRYPTION_KEY"):
        validate_production_config(_settings(encryption_key=""))


def test_missing_cloud_tasks_service_account_blocks_startup() -> None:
    """Without it /internal/* cannot authenticate callers (audit P0-1) —
    refuse to boot instead of serving those routes unprotected."""
    with pytest.raises(ProductionConfigError, match="CLOUD_TASKS_SERVICE_ACCOUNT"):
        validate_production_config(_settings(cloud_tasks_service_account=""))


def test_multiple_problems_all_reported_together() -> None:
    """Report every problem in one error, not just the first — an admin
    fixing one env var shouldn't have to redeploy repeatedly to discover
    the next missing one."""
    with pytest.raises(ProductionConfigError) as exc_info:
        validate_production_config(
            _settings(
                backend_public_url="http://localhost:8000",
                frontend_url="http://localhost:3000",
            )
        )
    message = str(exc_info.value)
    assert "BACKEND_PUBLIC_URL" in message
    assert "FRONTEND_URL" in message


def test_google_oauth_settings_default_to_empty_string(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import Settings

    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_PICKER_API_KEY", raising=False)
    settings = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    assert settings.google_oauth_client_id == ""
    assert settings.google_oauth_client_secret == ""
    assert settings.google_picker_api_key == ""


@pytest.mark.parametrize(
    ("runtime", "grace", "offending_setting"),
    [
        (0, 30, "EXECUTION_MAX_RUNTIME_SECONDS"),
        (-1, 30, "EXECUTION_MAX_RUNTIME_SECONDS"),
        (1740, -1, "EXECUTION_SHUTDOWN_GRACE_SECONDS"),
        (1740, 0, "EXECUTION_SHUTDOWN_GRACE_SECONDS"),
        (1740, 61, "EXECUTION_SHUTDOWN_GRACE_SECONDS"),
        (1741, 60, "EXECUTION_MAX_RUNTIME_SECONDS.*EXECUTION_SHUTDOWN_GRACE_SECONDS"),
        (1800, 1, "EXECUTION_MAX_RUNTIME_SECONDS.*EXECUTION_SHUTDOWN_GRACE_SECONDS"),
    ],
)
def test_invalid_execution_timing_blocks_production(
    runtime: int, grace: int, offending_setting: str
) -> None:
    with pytest.raises(ProductionConfigError, match=offending_setting):
        validate_production_config(
            _settings(
                execution_max_runtime_seconds=runtime,
                execution_shutdown_grace_seconds=grace,
            )
        )


@pytest.mark.parametrize(("runtime", "grace"), [(1, 1), (1740, 60), (1799, 1)])
def test_execution_timing_accepts_valid_boundaries(runtime: int, grace: int) -> None:
    validate_production_config(
        _settings(
            execution_max_runtime_seconds=runtime,
            execution_shutdown_grace_seconds=grace,
        )
    )


@pytest.mark.parametrize("environment", ["development", "production"])
def test_invalid_execution_timing_blocks_app_creation(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    import src.main as main_module

    settings = _settings(environment=environment, execution_max_runtime_seconds=0)
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    with pytest.raises(ProductionConfigError, match="EXECUTION_MAX_RUNTIME_SECONDS"):
        main_module.create_app()


# ── Hosted fail-closed (ADR-0045) ─────────────────────────────────────
# ENVIRONMENT defaults to development, which disables every check above. On
# Cloud Run (K_SERVICE is always set there) a missing or wrong ENVIRONMENT
# must stop the revision from starting rather than serve with dev defaults.


@pytest.mark.parametrize("environment", ["development", "staging", ""])
def test_cloud_run_without_production_environment_refuses_to_start(environment: str) -> None:
    with pytest.raises(ProductionConfigError, match="K_SERVICE"):
        validate_production_config(
            _settings(environment=environment), environ={"K_SERVICE": "composer-backend"}
        )


def test_cloud_run_with_production_environment_runs_the_production_checks() -> None:
    validate_production_config(_settings(), environ={"K_SERVICE": "composer-backend"})
    with pytest.raises(ProductionConfigError, match="JWT_SECRET"):
        validate_production_config(
            _settings(jwt_secret="dev-only-not-for-production"),
            environ={"K_SERVICE": "composer-backend"},
        )


def test_local_development_without_k_service_still_starts() -> None:
    validate_production_config(
        _settings(
            environment="development",
            backend_public_url="http://localhost:8000",
            jwt_secret="dev-only-not-for-production",
            encryption_key="",
        ),
        environ={},
    )


def test_process_environment_is_used_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K_SERVICE", "composer-backend")
    with pytest.raises(ProductionConfigError, match="K_SERVICE"):
        validate_production_config(_settings(environment="development"))


# ── JWT_SECRET strength (architect Q9) ────────────────────────────────
# An HMAC key shorter than the hash output weakens every session token, so
# production refuses to start below the algorithm's minimum, measured in
# UTF-8 bytes (what HMAC actually keys on), not characters. An empty secret
# is refused in every environment. The error must never echo the secret.

_MIN_BYTES = {"HS256": 32, "HS384": 48, "HS512": 64}


@pytest.mark.parametrize("algorithm", ["HS256", "HS384", "HS512"])
def test_jwt_secret_one_byte_below_minimum_blocks_production(algorithm: str) -> None:
    secret = "s" * (_MIN_BYTES[algorithm] - 1)
    with pytest.raises(ProductionConfigError) as exc_info:
        validate_production_config(_settings(jwt_secret=secret, jwt_algorithm=algorithm))
    message = str(exc_info.value)
    assert "JWT_SECRET" in message
    assert algorithm in message
    assert f"{_MIN_BYTES[algorithm]} bytes" in message
    assert secret not in message


@pytest.mark.parametrize("algorithm", ["HS256", "HS384", "HS512"])
@pytest.mark.parametrize("extra", [0, 1])
def test_jwt_secret_at_or_above_minimum_passes_production(algorithm: str, extra: int) -> None:
    secret = "s" * (_MIN_BYTES[algorithm] + extra)
    validate_production_config(_settings(jwt_secret=secret, jwt_algorithm=algorithm))


def test_jwt_secret_length_is_measured_in_utf8_bytes_not_characters() -> None:
    # 16 two-byte characters are 32 bytes: enough for HS256.
    multibyte = "é" * 16
    assert len(multibyte) == 16
    validate_production_config(_settings(jwt_secret=multibyte, jwt_algorithm="HS256"))
    # 31 one-byte characters are 31 bytes: one short.
    with pytest.raises(ProductionConfigError, match="32 bytes"):
        validate_production_config(_settings(jwt_secret="a" * 31, jwt_algorithm="HS256"))
    # 31 characters that are 32 bytes (one two-byte character) pass.
    validate_production_config(_settings(jwt_secret="a" * 30 + "é", jwt_algorithm="HS256"))


def test_jwt_secret_long_enough_for_hs256_is_too_short_for_hs512() -> None:
    secret = "s" * 48
    validate_production_config(_settings(jwt_secret=secret, jwt_algorithm="HS384"))
    with pytest.raises(ProductionConfigError, match="64 bytes"):
        validate_production_config(_settings(jwt_secret=secret, jwt_algorithm="HS512"))


@pytest.mark.parametrize("environment", ["development", "test", "staging", "production"])
@pytest.mark.parametrize("secret", ["", "   ", "\t\n"])
def test_empty_jwt_secret_blocks_startup_in_every_environment(
    environment: str, secret: str
) -> None:
    with pytest.raises(ProductionConfigError, match="JWT_SECRET is empty"):
        validate_production_config(
            _settings(environment=environment, jwt_secret=secret), environ={}
        )


def test_short_jwt_secret_error_never_contains_the_secret() -> None:
    secret = "Zq9-unique-marker-value"  # 23 bytes, distinctive substrings
    with pytest.raises(ProductionConfigError) as exc_info:
        validate_production_config(_settings(jwt_secret=secret))
    message = str(exc_info.value)
    for fragment in (secret, "Zq9", "unique-marker", "23"):
        assert fragment not in message


def test_development_keeps_short_local_secrets_working() -> None:
    """The length rule is production-only: CI's unit job and local dev run with
    short throwaway secrets in ENVIRONMENT=development (see the Q9 notes in
    docs/operations/configuration-reference.md)."""
    validate_production_config(
        _settings(environment="development", jwt_secret="short-dev-secret"), environ={}
    )


def test_short_jwt_secret_on_cloud_run_blocks_startup() -> None:
    with pytest.raises(ProductionConfigError, match="32 bytes"):
        validate_production_config(
            _settings(jwt_secret="x" * 31), environ={"K_SERVICE": "composer-backend"}
        )


async def test_short_jwt_secret_stops_startup_before_serving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check runs in the lifespan before the database starts, and uvicorn
    binds the port only after the lifespan's startup half completes."""
    import src.main as main_module

    started: list[str] = []

    def _start(*args: object, **kwargs: object) -> None:
        started.append("database")
        raise AssertionError("startup continued past configuration validation")

    settings = _settings(jwt_secret="x" * 31)
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "_start_database_services", _start)

    # configure_logging rewrites the formatter of every root handler, pytest's capture
    # handlers included, which broke caplog assertions in later tests. This test is
    # about ordering, not logging, so keep global logging state untouched.
    def _keep_logging(level: str) -> None:
        del level

    monkeypatch.setattr(main_module, "configure_logging", _keep_logging)
    app = main_module.create_app()
    with pytest.raises(ProductionConfigError, match="JWT_SECRET"):
        async with main_module.lifespan(app):
            started.append("serving")
    assert started == []
