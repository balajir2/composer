"""Declarative service config: what the release loader accepts and refuses."""

import re
from pathlib import Path

import pytest

from src.release.config import ConfigError, ServiceConfig, SmokeConfig, load, validate

CONFIG_DIR = Path(__file__).resolve().parents[3] / "deploy" / "cloudrun"
BACKEND_TOML = CONFIG_DIR / "backend.toml"
FRONTEND_TOML = CONFIG_DIR / "frontend.toml"

SERVICE_ACCOUNT = "composer-backend-runtime@composer-497608.iam.gserviceaccount.com"

VALID_BACKEND = f"""
[service]
name = "svc"
project = "proj"
region = "us-central1"
service_account = "{SERVICE_ACCOUNT}"
cpu = "1"
memory = "1Gi"
timeout_seconds = 60
concurrency = 80
min_instances = 0
max_instances = 3
port = 8080
cpu_boost = true
cpu_throttling = true

[smoke]
kind = "backend"

[env]
ENVIRONMENT = "production"
LOG_LEVEL = "INFO"

[secrets]
DATABASE_URL = "db-url:1"
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "svc.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _load_variant(tmp_path: Path, old: str, new: str) -> ServiceConfig:
    assert old in VALID_BACKEND
    return load(_write(tmp_path, VALID_BACKEND.replace(old, new)))


def _config(**overrides: object) -> ServiceConfig:
    base = load_valid_defaults()
    fields = {**base, **overrides}
    return ServiceConfig(**fields)  # pyright: ignore[reportArgumentType]


def load_valid_defaults() -> dict[str, object]:
    return {
        "name": "svc",
        "project": "proj",
        "region": "us-central1",
        "service_account": SERVICE_ACCOUNT,
        "cpu": "1",
        "memory": "1Gi",
        "timeout_seconds": 60,
        "concurrency": 80,
        "min_instances": 0,
        "max_instances": 3,
        "port": 8080,
        "cpu_boost": True,
        "cpu_throttling": True,
        "smoke": SmokeConfig(kind="backend"),
        "env": {"ENVIRONMENT": "production"},
        "secrets": {},
    }


# ── real configs ───────────────────────────────────────────────────────


def test_the_real_backend_and_frontend_configs_load() -> None:
    backend = load(BACKEND_TOML)
    frontend = load(FRONTEND_TOML)

    assert backend.name == "composer-backend"
    assert backend.smoke.kind == "backend"
    assert backend.env["ENVIRONMENT"] == "production"
    # Version 2 since the 2026-12-18 credential rotation (v1 holds the revoked password).
    assert backend.secrets["DATABASE_URL"] == "composer-database-url:2"
    assert backend.migrator_secret == "composer-database-migrator-url:2"
    assert frontend.name == "composer-frontend"
    assert frontend.smoke.kind == "frontend"
    assert frontend.smoke.ready_path == "/login"
    assert frontend.migrator_secret is None


@pytest.mark.parametrize("path", [BACKEND_TOML, FRONTEND_TOML], ids=lambda p: p.stem)
def test_every_real_secret_is_pinned_to_a_positive_version(path: Path) -> None:
    cfg = load(path)
    refs = [*cfg.secrets.values(), *([cfg.migrator_secret] if cfg.migrator_secret else [])]

    assert refs
    for ref in refs:
        assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*:[1-9][0-9]*", ref), ref


def test_a_valid_variant_loads(tmp_path: Path) -> None:
    cfg = load(_write(tmp_path, VALID_BACKEND))

    assert cfg.name == "svc"
    assert cfg.secrets == {"DATABASE_URL": "db-url:1"}
    assert cfg.smoke.ready_path == "/ready"


# ── secret references ──────────────────────────────────────────────────


def test_a_latest_secret_version_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="version number"):
        _load_variant(tmp_path, '"db-url:1"', '"db-url:latest"')


def test_a_secret_reference_without_a_version_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="version number"):
        _load_variant(tmp_path, '"db-url:1"', '"db-url"')


def test_a_zero_secret_version_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="version number"):
        _load_variant(tmp_path, '"db-url:1"', '"db-url:0"')


def test_a_migrator_secret_must_be_pinned_too(tmp_path: Path) -> None:
    text = VALID_BACKEND + '\n[migrator]\nsecret = "mig-url:latest"\n'

    with pytest.raises(ConfigError, match=r"migrator\.secret"):
        load(_write(tmp_path, text))


# ── env hygiene ────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["FOO_API_KEY", "X_SECRET", "DB_PASSWORD", "SOME_TOKEN"])
def test_a_credential_looking_env_name_is_rejected(tmp_path: Path, name: str) -> None:
    with pytest.raises(ConfigError, match="looks like a credential"):
        _load_variant(tmp_path, 'LOG_LEVEL = "INFO"', f'{name} = "x"')


def test_a_url_with_embedded_credentials_in_env_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="embedded credentials"):
        _load_variant(
            tmp_path, 'LOG_LEVEL = "INFO"', 'DB_LOCATION = "postgresql://user:pw@host:5432/db"'
        )


def test_a_url_without_credentials_in_env_is_accepted(tmp_path: Path) -> None:
    cfg = _load_variant(
        tmp_path, 'LOG_LEVEL = "INFO"', 'PUBLIC_URL = "https://api.example.com/path@x"'
    )

    assert cfg.env["PUBLIC_URL"] == "https://api.example.com/path@x"


def test_the_same_name_in_env_and_secrets_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="both as env and as a secret"):
        _load_variant(tmp_path, 'LOG_LEVEL = "INFO"', 'DATABASE_URL = "x"')


def test_a_lower_case_env_name_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="UPPER_SNAKE_CASE"):
        _load_variant(tmp_path, 'LOG_LEVEL = "INFO"', 'log_level = "INFO"')


# ── identity and shape ─────────────────────────────────────────────────


def test_the_default_compute_service_account_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="default compute service account"):
        _load_variant(
            tmp_path, SERVICE_ACCOUNT, "123456789012-compute@developer.gserviceaccount.com"
        )


def test_a_non_service_account_identity_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not a service-account email"):
        _load_variant(tmp_path, SERVICE_ACCOUNT, "someone@example.com")


def test_a_backend_without_production_environment_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="ENVIRONMENT = 'production'"):
        _load_variant(tmp_path, 'ENVIRONMENT = "production"', 'ENVIRONMENT = "staging"')


def test_a_backend_with_no_environment_at_all_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="ENVIRONMENT = 'production'"):
        _load_variant(tmp_path, 'ENVIRONMENT = "production"\n', "")


def test_an_unknown_smoke_kind_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"smoke\.kind"):
        _load_variant(tmp_path, 'kind = "backend"', 'kind = "database"')


def test_invalid_instance_bounds_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="instance bounds"):
        _load_variant(tmp_path, "max_instances = 3", "max_instances = 0")


def test_every_problem_is_listed_in_one_error(tmp_path: Path) -> None:
    text = VALID_BACKEND.replace('"db-url:1"', '"db-url:latest"').replace(
        'ENVIRONMENT = "production"', 'ENVIRONMENT = "staging"'
    )

    with pytest.raises(ConfigError) as excinfo:
        load(_write(tmp_path, text))

    assert "version number" in str(excinfo.value)
    assert "ENVIRONMENT" in str(excinfo.value)
    assert str(excinfo.value).startswith("svc: ")


def test_a_missing_required_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="missing required key 'port'"):
        _load_variant(tmp_path, "port = 8080\n", "")


def test_a_boolean_where_an_integer_is_required_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="'concurrency' must be an integer"):
        _load_variant(tmp_path, "concurrency = 80", "concurrency = true")


def test_a_string_where_an_integer_is_required_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="'port' must be int"):
        _load_variant(tmp_path, "port = 8080", 'port = "8080"')


def test_a_missing_service_table_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"missing \[service\] table"):
        load(_write(tmp_path, '[smoke]\nkind = "backend"\n'))


def test_a_non_string_env_value_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="every entry must be a string"):
        _load_variant(tmp_path, 'LOG_LEVEL = "INFO"', "LOG_LEVEL = 5")


def test_validate_accepts_a_well_formed_config() -> None:
    validate(_config())


# ── deploy flags ───────────────────────────────────────────────────────


def test_deploy_flags_clear_secrets_when_there_are_none() -> None:
    flags = _config(secrets={}).deploy_flags()

    assert "--clear-secrets" in flags
    assert not [f for f in flags if f.startswith("--set-secrets")]


def test_deploy_flags_set_sorted_secrets() -> None:
    flags = _config(secrets={"ZED": "z:2", "ALPHA": "a:1"}).deploy_flags()

    assert "--set-secrets=ALPHA=a:1,ZED=z:2" in flags
    assert "--clear-secrets" not in flags


def test_deploy_flags_carry_the_whole_revision_definition() -> None:
    flags = _config(cpu_boost=False, cpu_throttling=False).deploy_flags()

    assert f"--service-account={SERVICE_ACCOUNT}" in flags
    assert "--region=us-central1" in flags
    assert "--project=proj" in flags
    assert "--no-cpu-boost" in flags
    assert "--no-cpu-throttling" in flags
    assert "--port=8080" in flags
    assert "--max-instances=3" in flags
