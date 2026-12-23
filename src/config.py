"""Runtime configuration loaded from environment variables.

All secrets and environment-specific settings are read via Pydantic Settings.
This keeps config typed, validated, and documented in one place.
"""

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Settings that were removed. `Settings` ignores unknown variables, so without
# this check a leftover value would be dropped silently and an operator could
# believe a feature is configured when it is not. Startup refuses any of these
# set to a non-blank value instead (`refuse_retired_settings`).
RETIRED_SETTINGS: dict[str, str] = {
    "IEP_JWKS_URL": (
        "IEP_JWKS_URL was removed on 2026-12-18: RS256/JWKS verification was never "
        "implemented. Embedded mode verifies IEP tokens with IEP_SHARED_SECRET only. "
        "Unset IEP_JWKS_URL."
    ),
}


def retired_settings_in_use(
    environ: Mapping[str, str], env_file: Path | None = Path(".env")
) -> list[str]:
    """Names in RETIRED_SETTINGS set to a non-blank value in the environment or
    in the `.env` file `Settings` reads, compared case-insensitively as
    `Settings` does."""
    values: dict[str, str] = {name.upper(): value for name, value in environ.items()}
    if env_file is not None and env_file.is_file():
        for name, value in dotenv_values(env_file).items():
            values.setdefault(name.upper(), value or "")
    return sorted(name for name in RETIRED_SETTINGS if values.get(name, "").strip())


def refuse_retired_settings(
    environ: Mapping[str, str], env_file: Path | None = Path(".env")
) -> None:
    """Raise RuntimeError when a removed setting is still configured."""
    in_use = retired_settings_in_use(environ, env_file)
    if in_use:
        raise RuntimeError(" ".join(RETIRED_SETTINGS[name] for name in in_use))


class Settings(BaseSettings):
    """Application settings. See .env.example for the full list."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ─── App ──────────────────────────────────────
    app_name: str = "composer"
    environment: str = Field(default="development", description="development | production")
    log_level: str = "INFO"

    # ─── Database ─────────────────────────────────
    database_url: str = Field(
        default="postgresql://composer:composer@localhost:5432/composer",
        description="Postgres connection string. Required.",
    )
    # Startup circuit breaker (src/db/engine.py's connect_with_retry and the checkpointer pool's
    # open-with-retry in src/checkpoints/saver.py): if
    # the database is genuinely down (not just cold-starting), a container
    # that spends ~90s retrying before Cloud Run kills its failed boot and
    # respawns a new one turns an outage into a runaway compute-burning
    # crash loop (see docs/archive/incident-history for the 2026-08 Neon
    # free-tier exhaustion incident this defends against). Keep these tight
    # enough that a genuinely-down DB fails a boot attempt in single-digit
    # seconds, not tens of seconds — a real Neon cold-start wakes in under a
    # second, so this budget is generous for the case it's meant to handle.
    db_connect_max_attempts: int = Field(
        default=3,
        ge=1,
        description="Max connect attempts during startup before giving up.",
    )
    db_connect_timeout_seconds: float = Field(
        default=3.0,
        description="Per-attempt timeout for the database to become reachable.",
    )
    db_connect_initial_backoff_seconds: float = Field(
        default=0.5,
        description="Backoff before the 2nd connect attempt; doubles each retry after.",
    )
    # SQLAlchemy pool. SQLAlchemy carries all execution traffic (per-node event
    # appends, claims, rate-limit checks) at Cloud Run concurrency 80, and the runtime
    # URL is Neon's -pooler host, so 5+5 per instance (3 max instances x 10 = 30
    # connections) is well under the pooler's limit. The checkpointer has its own pool (below).
    db_pool_size: int = Field(
        default=5,
        ge=1,
        description="Persistent SQLAlchemy connections per process.",
    )
    # Official LangGraph checkpointer pool (psycopg_pool), separate from the SQLAlchemy pool so a
    # long-running graph cannot starve request handlers. Budget (D4): SQLAlchemy 5+5 plus this
    # pool's max (default 5) = at most 15 connections per instance; 3 max instances = 45, under
    # the Neon pooler limit.
    checkpointer_pool_min_size: int = Field(
        default=1, ge=0, description="Idle connections the checkpointer pool keeps (D4 budget)."
    )
    checkpointer_pool_max_size: int = Field(
        default=5, ge=1, description="Max checkpointer pool connections per process (D4 budget)."
    )
    checkpointer_pool_timeout_seconds: float = Field(
        default=10.0, gt=0, description="Seconds to wait for a checkpointer pool connection."
    )
    checkpointer_use_direct_endpoint: bool = Field(
        default=False,
        description="Connect the checkpointer to Neon's direct (non-pooler) endpoint (D4).",
    )
    database_direct_url: str | None = Field(
        default=None,
        description=(
            "Direct (non-pooler) Postgres URL for LISTEN and the checkpointer's direct mode; "
            "derived from DATABASE_URL (the -pooler host suffix removed) when unset."
        ),
    )
    event_listener_idle_close_seconds: float = Field(
        default=30.0,
        ge=0,
        description=(
            "Seconds after the last WebSocket stops watching before the process closes its "
            "LISTEN connection, so an idle instance never keeps Neon compute awake."
        ),
    )
    db_max_overflow: int = Field(
        default=5,
        ge=0,
        description="Extra SQLAlchemy connections allowed under load.",
    )
    # Whole-lifespan deadline (src/main.py). Uvicorn binds the port only after startup, and
    # Cloud Run's TCP startup probe gives up after 240 s; a startup stuck on a database that
    # stopped answering must raise (so Cloud Run starts another instance) well before that.
    startup_timeout_seconds: float = Field(
        default=60.0,
        gt=0,
        description="Seconds the database-facing startup steps may take before startup fails.",
    )

    # ─── Auth ─────────────────────────────────────
    jwt_secret: str = Field(
        default="dev-only-not-for-production",
        description="JWT signing secret. Rotate for production.",
    )
    # HMAC only, exact spelling: anything else (RS256, none, hs256, ...) fails
    # Settings validation, so the app refuses to start. The session-token
    # decoders key on a shared secret, and an asymmetric or "none" algorithm
    # there is the algorithm-confusion bug class. Composer verifies no
    # asymmetric JWTs at all.
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = Field(
        default="HS256",
        description="HMAC algorithm for Composer-issued JWTs: HS256, HS384 or HS512.",
    )
    # Access token: 8h — enterprise norm (balance between re-auth friction and
    # blast-radius of a leaked token).  Rotated transparently by the NextAuth
    # JWT callback well before expiry, so users never see 401 in practice.
    jwt_access_ttl_seconds: int = 28800  # 8 hours
    # Refresh token: 30 days.  Idle users must re-auth after this window;
    # active users rotate their refresh token on every /auth/refresh call,
    # so continuous activity extends the window indefinitely.
    jwt_refresh_ttl_seconds: int = 2592000  # 30 days
    # Shared by the admin-forced reset (ADR-0024) and self-service email reset
    # (ADR-0027) — 30 min balances the admin-handoff case (interactive, could
    # be shorter) against the email case (user needs time to check their inbox).
    jwt_password_change_ttl_seconds: int = 1800  # 30 minutes

    # ─── Encryption (AES-256-GCM for secrets at rest) ─────
    encryption_key: str = Field(
        default="",
        description="32-byte base64 key for encrypting stored secrets.",
    )

    # ─── LangSmith tracing (optional) ──────────────
    langchain_tracing_v2: bool = False
    langchain_api_key: str = ""
    langchain_project: str = "composer"
    langchain_endpoint: str = "https://api.smith.langchain.com"

    # ─── LLM providers (Phase 2) ──────────────────
    anthropic_api_key: str = Field(default="", description="Anthropic API key")
    openai_api_key: str = Field(default="", description="OpenAI API key")
    google_api_key: str = Field(default="", description="Google AI Studio API key")
    groq_api_key: str = Field(default="", description="Groq API key")
    deepseek_api_key: str = Field(default="", description="DeepSeek API key")
    qwen_api_key: str = Field(default="", description="Alibaba DashScope/Qwen API key")
    dashscope_api_key: str = Field(default="", description="Alibaba DashScope API key")
    siliconflow_api_key: str = Field(default="", description="SiliconFlow API key")
    zhipu_api_key: str = Field(default="", description="Zhipu/BigModel API key")
    cohere_api_key: str = Field(default="", description="Cohere API key")
    jina_api_key: str = Field(default="", description="Jina AI API key")
    voyage_api_key: str = Field(default="", description="Voyage AI API key")
    pinecone_inference_api_key: str = Field(default="", description="Pinecone Inference API key")
    typesafe_api_key: str | None = None

    # ─── Agent tools (Phase 2) ────────────────────
    tavily_api_key: str = Field(default="", description="Tavily web-search API key")
    serper_api_key: str = Field(default="", description="Serper.dev Google-search API key")
    firecrawl_api_key: str = Field(default="", description="Firecrawl web-scrape API key")
    browserless_api_key: str = Field(default="", description="Browserless headless-Chrome API key")

    # ─── Gamma-AI (Phase 6c) ─────────────────────
    gamma_api_key: str = Field(default="", description="Gamma.app public API key.")
    resend_api_key: str = Field(default="", description="Resend API key for email delivery.")
    resend_from_email: str = Field(
        default="noreply@script-research.online",
        description="Verified Resend sender address for transactional emails (password reset, etc).",
    )

    # ─── Google Drive OAuth (file-trigger cloud storage, 2026-07-15) ──
    google_oauth_client_id: str = Field(
        default="", description="Google Cloud OAuth 2.0 Client ID (Web application type)."
    )
    google_oauth_client_secret: str = Field(
        default="",
        description="Google Cloud OAuth 2.0 Client Secret, paired with google_oauth_client_id.",
    )
    google_picker_api_key: str = Field(
        default="",
        description="Google Cloud API key restricted to the Picker API, used by the frontend "
        "to embed the Drive folder picker (separate from the OAuth client credentials).",
    )

    # ─── Jira (Phase 6f) ──────────────────────────
    jira_domain: str = Field(
        default="", description="Jira Cloud domain (e.g. your-org.atlassian.net)."
    )
    jira_email: str = Field(default="", description="Jira Cloud account email for Basic auth.")
    jira_api_token: str = Field(
        default="",
        description="Jira Cloud API token (from https://id.atlassian.com/manage/api-tokens).",
    )

    # ─── Arcade (Phase 6d) ────────────────────────
    arcade_api_key: str = Field(default="", description="Arcade.dev API key.")

    # ─── Deployment mode (Phase 7a, ADR-0014) ────────
    deployment_mode: Literal["standalone", "embedded"] = Field(
        default="standalone",
        validation_alias="COMPOSER_DEPLOYMENT_MODE",
        description="'standalone' owns users + issues its own JWTs; 'embedded' trusts JWTs from IEP.",
    )

    # ─── Embedded-mode (IEP integration) ─────────────
    iep_jwt_issuer: str = Field(default="", description="Expected `iss` claim in IEP-issued JWTs.")
    iep_shared_secret: str = Field(
        default="", description="HS256: shared secret with IEP (Phase 7a path)."
    )
    iep_ui_origin: str = Field(
        default="", description="Exact origin allowed by CORS when embedded."
    )

    # ─── Standalone-mode CORS (production) ───────────
    composer_frontend_origins: str = Field(
        default="",
        description=(
            "Comma-separated list of frontend origins allowed by CORS when "
            "deployment_mode='standalone' and environment='production'. "
            "Each entry must be an exact scheme+host+port match, e.g. "
            "'https://composer.example.com,https://composer-frontend-xyz-uc.a.run.app'. "
            "Empty in production rejects every cross-origin request."
        ),
    )

    # ─── Backend-constructed links back to the frontend ─────
    frontend_url: str = Field(
        default="http://localhost:3000",
        description=(
            "Base URL of the Composer frontend, used to build absolute links "
            "in backend-sent emails (e.g. password-reset links). Production "
            "sets this to https://www.flowcomposer.online."
        ),
    )

    # ─── Approve-via-email (2026-07-11) ──────────
    approval_link_ttl_hours: int = Field(
        default=72,
        description=(
            "How long an emailed approve/reject link stays valid. After it "
            "expires, in-app approval (POST /executions/{id}/resume) still "
            "works — this only bounds the emailed shortcut."
        ),
    )
    backend_public_url: str = Field(
        default="http://localhost:8000",
        description=(
            "Public base URL of THIS backend (not the frontend) — used to "
            "build emailed approve/reject links, which must resolve directly "
            "to the backend since they trigger a server-side resume. "
            "Production sets this to the Cloud Run backend service URL."
        ),
    )
    approval_wait_timeout_hours: int = Field(
        default=0,
        ge=0,
        description=(
            "Auto-fail a waiting_approval execution after this many hours "
            "with no decision, independent of the emailed link's own shorter "
            "TTL. Set 0 to disable approval expiry (the default)."
        ),
    )
    approval_attachment_root: str = Field(
        default="/tmp/composer-attachments",
        description=(
            "Filesystem root a user-approval node's attachmentPath must "
            "resolve inside of. attachmentPath is substituted from workflow "
            "state (typically {{lastOutput}} from an upstream file-write "
            "node), so it's treated the same as any other state-substituted "
            "value that reaches a filesystem read: bounded to a known-safe "
            "root rather than trusted to point anywhere readable on the "
            "server. A path outside this root is skipped (email still "
            "sends, without the attachment) rather than read."
        ),
    )
    approval_attachment_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        description=(
            "Max size of a file attached to an approval email. Larger files "
            "are skipped (email still sends, without the attachment) rather "
            "than inflating the email payload or blowing up memory on a "
            "base64-encode of an unexpectedly huge file."
        ),
    )

    # ─── Standalone password hashing ─────────────────
    bcrypt_rounds: int = Field(default=12, description="bcrypt cost factor.")

    # ─── Size caps (Phase 8) ──────────────────────
    max_workflow_nodes: int = Field(default=100, description="Max nodes per workflow.")
    # ADR-0046: the Extract step's page cap is sized to the execution attempt
    # budget (EXECUTION_MAX_RUNTIME_SECONDS): 500 pages at 4 parallel reads is
    # about 15 minutes. Raise the two together.
    extract_max_pages: int = Field(
        default=500, ge=1, description="Max pages one Extract run reads."
    )
    extract_read_concurrency: int = Field(
        default=4, ge=1, le=16, description="Extract page batches read at the same time."
    )
    max_workflow_edges: int = Field(default=200, description="Max edges per workflow.")
    max_execution_input_bytes: int = Field(
        default=1_000_000,
        description="Max bytes for POST /executions input (JSON-serialized).",
    )

    # ─── HTTP node SSRF policy (P0-6) ──────────────
    ssrf_protection_enabled: bool = Field(
        default=True,
        description=(
            "Block the HTTP node from reaching loopback/private/link-local/"
            "metadata addresses. Only disable for a fully trusted, "
            "single-tenant deployment."
        ),
    )
    http_node_allow_http: bool = Field(
        default=False,
        description="Allow plain http:// (not just https://) for the HTTP node.",
    )
    http_node_hostname_allowlist: str = Field(
        default="",
        description=(
            "Comma-separated hostnames (lowercase, exact match) the HTTP node "
            "may reach even though they'd otherwise be blocked — e.g. a "
            "private VPC service an administrator intentionally wants "
            "workflows to call. Same comma-separated convention as "
            "COMPOSER_FRONTEND_ORIGINS."
        ),
    )
    http_node_max_response_bytes: int = Field(
        default=5_000_000,
        description="Max bytes buffered from an HTTP node response before aborting.",
    )

    # ─── Execution-input boundary (P0-7) ───────────
    # Reserved-key rejection (finalOutput, _-prefixed engine bookkeeping)
    # is always on. This flag is the stricter, opt-in layer: reject ANY
    # execution-input key not declared on the workflow's Start node.
    # Default off — many existing workflows intentionally rely on
    # undeclared caller-supplied variables, so this is a deliberate
    # per-deployment choice, not a silent behavior change.
    strict_execution_input_enabled: bool = Field(
        default=False,
        description=(
            "Reject execution input containing any variable not declared on "
            "the workflow's Start node. Off by default for backward "
            "compatibility."
        ),
    )

    # ─── Rate limits (Phase 8) ────────────────────
    rate_limit_executions_per_minute: int = 30
    rate_limit_login_per_minute: int = 10
    rate_limit_register_per_minute: int = 5
    rate_limit_refresh_per_minute: int = 30
    rate_limit_change_password_per_minute: int = 10
    rate_limit_resume_per_minute: int = 60
    rate_limit_mcp_test_per_minute: int = 10
    rate_limit_expression_test_per_minute: int = 30
    rate_limit_picker_token_per_minute: int = 10
    rate_limit_api_run_per_minute: int = 60
    rate_limit_users_search_per_minute: int = 30
    rate_limit_forgot_password_per_minute: int = 5
    # Higher than forgot-password's 5/min: legitimate approve/reject clicking
    # plus headroom for transient email-security-scanner prefetches (e.g.
    # Microsoft Safe Links) both need to fit without tripping the limiter.
    rate_limit_approval_email_per_minute: int = 20
    rate_limit_builder_per_minute: int = 20
    rate_limit_insights_per_minute: int = 30
    rate_limit_documents_per_minute: int = 120

    # ─── Reverse proxy ──────────────────────────────────────────────
    # Number of proxy-appended X-Forwarded-For entries (counted from the
    # right) to trust — see src/security/proxy_headers.py. 1 = Cloud Run's
    # front end directly in front of the container (this project's
    # production topology); raise it if a load balancer is ever added in
    # front; 0 = ignore forwarded headers entirely.
    trusted_proxy_hops: int = Field(default=1, ge=0)

    # ─── Cloud Tasks (P1-2 durable execution) ──────────────────────
    gcp_project_id: str = ""
    gcp_region: str = "us-central1"
    cloud_tasks_queue: str = "composer-executions"
    # Service account Cloud Tasks uses to mint the OIDC token it presents
    # to the claim-and-run endpoint. May be empty only when ENVIRONMENT=
    # development (auth skipped — see src/api/internal.py's
    # _verify_internal_oidc); required in production (src/config_validation.py).
    cloud_tasks_service_account: str = ""
    # Processing has one budget: runtime plus time to cancel and persist.
    # Cloud Tasks delivery and the execution lease share that deadline.
    # validate_execution_timing enforces the 1800-second delivery ceiling.
    execution_max_runtime_seconds: int = 1740
    execution_shutdown_grace_seconds: int = 30
    orphaned_running_grace_seconds: int = Field(
        default=120,
        ge=1,
        description="Grace for a running attempt without a lease, measured from runningSince.",
    )

    @property
    def execution_dispatch_deadline_seconds(self) -> int:
        return self.execution_max_runtime_seconds + self.execution_shutdown_grace_seconds

    @property
    def execution_lease_seconds(self) -> int:
        return self.execution_dispatch_deadline_seconds

    # P1-4 ("add bounded retention and cleanup"): sweep_old_execution_events
    # deletes execution_events rows older than this. Event rows carry no
    # operational state (only SSE/WebSocket replay history), so unbounded
    # growth is pure Postgres storage/index bloat with no functional
    # upside — 30 days comfortably covers any realistic "what happened on
    # that run" investigation window.
    execution_events_retention_days: int = 30

    # ─── Execution maintenance sweeper ───────────
    execution_sweeper_interval_seconds: int = Field(
        default=300,
        description="How often the background sweeper runs. Set 0 to disable.",
    )


@lru_cache
def get_settings() -> Settings:
    """Cached singleton settings instance."""
    return Settings()
