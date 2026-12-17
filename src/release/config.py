"""Declarative Cloud Run service configuration (deploy/cloudrun/*.toml).

Every production revision is created from one of these files in a single
`gcloud run deploy`, so a revision can never receive traffic with half its
configuration applied. The files are reviewed like code (CODEOWNERS) and
hold no secret values: secrets are Secret Manager references pinned to a
version number, so rotating one is a reviewed change that names the version.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from pathlib import Path

# A secret reference must name a version number. `latest` would let anyone
# who can add a Secret Manager version change production on the next cold
# start, unreviewed and with no record of which value a revision used.
_SECRET_REF = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,254}:[1-9][0-9]*$")
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
# Plain environment variables are visible to anyone with run.services.get and
# land in revision metadata, so a name that looks like a credential must be a
# secret reference instead.
_SECRET_LOOKING_NAME = re.compile(r"(SECRET|PASSWORD|TOKEN|API_KEY|PRIVATE|CREDENTIAL)")
_SERVICE_ACCOUNT = re.compile(
    r"^[a-z][a-z0-9-]{4,28}[a-z0-9]@[a-z0-9-]+\.iam\.gserviceaccount\.com$"
)


class ConfigError(ValueError):
    """The service configuration file is unsafe or incomplete."""


@dataclass(frozen=True)
class SmokeConfig:
    """What the release checks against a candidate before it gets traffic."""

    kind: str  # "backend" or "frontend"
    ready_path: str = "/ready"  # candidate only: strict readiness
    live_path: str = "/ready"  # public URL while traffic is split: must hold for old AND new


@dataclass(frozen=True)
class ServiceConfig:
    name: str
    project: str
    region: str
    service_account: str
    cpu: str
    memory: str
    timeout_seconds: int
    concurrency: int
    min_instances: int
    max_instances: int
    port: int
    cpu_boost: bool
    cpu_throttling: bool
    smoke: SmokeConfig
    env: dict[str, str] = field(default_factory=lambda: {})
    secrets: dict[str, str] = field(default_factory=lambda: {})
    migrator_secret: str | None = None
    # Live env/secret names the release may drop (see Releaser.unmanaged_settings).
    retire_env: tuple[str, ...] = ()

    def deploy_flags(self) -> list[str]:
        """Every gcloud flag that defines the revision, apart from image and env file."""
        flags = [
            f"--region={self.region}",
            f"--project={self.project}",
            "--platform=managed",
            f"--service-account={self.service_account}",
            f"--cpu={self.cpu}",
            f"--memory={self.memory}",
            f"--timeout={self.timeout_seconds}",
            f"--concurrency={self.concurrency}",
            f"--min-instances={self.min_instances}",
            f"--max-instances={self.max_instances}",
            f"--port={self.port}",
            "--cpu-boost" if self.cpu_boost else "--no-cpu-boost",
            "--cpu-throttling" if self.cpu_throttling else "--no-cpu-throttling",
        ]
        # --set-secrets replaces every secret on the service; an empty map must
        # still clear them, which is what --clear-secrets does.
        if self.secrets:
            pairs = ",".join(f"{k}={v}" for k, v in sorted(self.secrets.items()))
            flags.append(f"--set-secrets={pairs}")
        else:
            flags.append("--clear-secrets")
        return flags


def _require(table: dict[str, object], key: str, kind: type, where: str) -> object:
    if key not in table:
        raise ConfigError(f"{where}: missing required key {key!r}")
    value = table[key]
    # bool is an int subclass; never accept True for a number.
    if kind is int and isinstance(value, bool):
        raise ConfigError(f"{where}: {key!r} must be an integer")
    if not isinstance(value, kind):
        raise ConfigError(f"{where}: {key!r} must be {kind.__name__}")
    return value


def _str_map(raw: object, where: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a table")
    out: dict[str, str] = {}
    for k, v in raw.items():  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(k, str) or not isinstance(v, str):
            raise ConfigError(f"{where}: every entry must be a string")
        out[k] = v
    return out


def _retire(raw: object, where: str) -> tuple[str, ...]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a table")
    table = cast("dict[str, object]", raw)
    names = table.get("env", [])
    if not isinstance(names, list):
        raise ConfigError(f"{where} env must be a list of names")
    out: list[str] = []
    for n in names:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(n, str):
            raise ConfigError(f"{where} env must be a list of names")
        out.append(n)
    return tuple(out)


def validate(cfg: ServiceConfig) -> None:
    """Raise ConfigError listing every problem; the deploy fails before touching GCP."""
    problems: list[str] = []
    if not _SERVICE_ACCOUNT.match(cfg.service_account):
        problems.append(f"service_account {cfg.service_account!r} is not a service-account email")
    if cfg.service_account.endswith("-compute@developer.gserviceaccount.com"):
        problems.append("the default compute service account may not run production")
    for name, value in cfg.env.items():
        if not _ENV_NAME.match(name):
            problems.append(f"env {name!r} is not an UPPER_SNAKE_CASE name")
        if _SECRET_LOOKING_NAME.search(name):
            problems.append(f"env {name!r} looks like a credential; make it a [secrets] reference")
        if name in cfg.secrets:
            problems.append(f"{name!r} is set both as env and as a secret")
        if "://" in value and "@" in value.split("://", 1)[1].split("/", 1)[0]:
            problems.append(f"env {name!r} holds a URL with embedded credentials")
    for name, ref in cfg.secrets.items():
        if not _ENV_NAME.match(name):
            problems.append(f"secret env {name!r} is not an UPPER_SNAKE_CASE name")
        if not _SECRET_REF.match(ref):
            problems.append(f"secret {name!r} = {ref!r} must be <secret-name>:<version number>")
    if cfg.migrator_secret is not None and not _SECRET_REF.match(cfg.migrator_secret):
        problems.append("migrator.secret must be <secret-name>:<version number>")
    if cfg.smoke.kind not in {"backend", "frontend"}:
        problems.append(f"smoke.kind {cfg.smoke.kind!r} must be 'backend' or 'frontend'")
    if cfg.smoke.kind == "backend" and cfg.env.get("ENVIRONMENT") != "production":
        problems.append("a backend service must set ENVIRONMENT = 'production'")
    if cfg.min_instances < 0 or cfg.max_instances < max(1, cfg.min_instances):
        problems.append("instance bounds are invalid")
    if problems:
        raise ConfigError(f"{cfg.name}: " + "; ".join(problems))


def load(path: Path) -> ServiceConfig:
    where = str(path)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    svc = data.get("service")
    if not isinstance(svc, dict):
        raise ConfigError(f"{where}: missing [service] table")
    smoke_raw = data.get("smoke", {})
    if not isinstance(smoke_raw, dict):
        raise ConfigError(f"{where}: [smoke] must be a table")
    migrator = data.get("migrator")
    migrator_secret: str | None = None
    if migrator is not None:
        if not isinstance(migrator, dict):
            raise ConfigError(f"{where}: [migrator] must be a table")
        migrator_secret = str(_require(migrator, "secret", str, f"{where} [migrator]"))  # pyright: ignore[reportUnknownArgumentType]
    s: dict[str, object] = dict(svc)  # pyright: ignore[reportUnknownArgumentType]
    w = f"{where} [service]"
    cfg = ServiceConfig(
        name=str(_require(s, "name", str, w)),
        project=str(_require(s, "project", str, w)),
        region=str(_require(s, "region", str, w)),
        service_account=str(_require(s, "service_account", str, w)),
        cpu=str(_require(s, "cpu", str, w)),
        memory=str(_require(s, "memory", str, w)),
        timeout_seconds=int(_require(s, "timeout_seconds", int, w)),  # pyright: ignore[reportArgumentType]
        concurrency=int(_require(s, "concurrency", int, w)),  # pyright: ignore[reportArgumentType]
        min_instances=int(_require(s, "min_instances", int, w)),  # pyright: ignore[reportArgumentType]
        max_instances=int(_require(s, "max_instances", int, w)),  # pyright: ignore[reportArgumentType]
        port=int(_require(s, "port", int, w)),  # pyright: ignore[reportArgumentType]
        cpu_boost=bool(_require(s, "cpu_boost", bool, w)),
        cpu_throttling=bool(_require(s, "cpu_throttling", bool, w)),
        smoke=SmokeConfig(
            kind=str(smoke_raw.get("kind", "")),  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]
            ready_path=str(smoke_raw.get("ready_path", "/ready")),  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]
            live_path=str(smoke_raw.get("live_path", "/ready")),  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]
        ),
        env=_str_map(data.get("env", {}), f"{where} [env]"),
        secrets=_str_map(data.get("secrets", {}), f"{where} [secrets]"),
        migrator_secret=migrator_secret,
        retire_env=_retire(data.get("retire", {}), f"{where} [retire]"),
    )
    validate(cfg)
    return cfg
