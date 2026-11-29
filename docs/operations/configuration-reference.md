# Configuration reference

Every environment variable Composer reads, with its default and purpose. The backend tables are generated from the `Settings` model in [`src/config.py`](../../src/config.py) (field names upper-cased; `COMPOSER_DEPLOYMENT_MODE` is the one alias). `tests/unit/test_configuration_reference.py` fails when a setting is added to `Settings` without a row here, so this page cannot silently fall behind the code.

**Where values come from.** Locally: `.env` (copy [`.env.example`](../../.env.example), which lists the common ones; this page lists all of them). Production: Cloud Run service environment and Secret Manager, set up by [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md). LLM provider keys can also be stored encrypted in Postgres through **Admin → LLM keys** and are pulled into the running settings at startup; a value set in the environment wins ([llm-keys.md](llm-keys.md)).

**Production startup checks.** When `ENVIRONMENT=production`, startup refuses to run (and Cloud Run keeps the previous revision) if any row marked **Required in production** is unset or still its development default: localhost `BACKEND_PUBLIC_URL` or `FRONTEND_URL`, the dev `JWT_SECRET`, an unset `DATABASE_URL` or its exact development default, an empty `ENCRYPTION_KEY`, or an empty `CLOUD_TASKS_SERVICE_ACCOUNT` ([`src/config_validation.py`](../../src/config_validation.py)). Execution timing (`EXECUTION_MAX_RUNTIME_SECONDS` plus grace within the 1,800-second Cloud Tasks ceiling) is checked in every environment.

**Secrets.** Rows for keys, tokens and secrets never show a value. Do not put real secrets in `.env.example`, docs, tickets or logs.

## Backend (FastAPI)

### Telemetry (OpenTelemetry export)

| Variable | Default | Purpose |
|---|---|---|
| `TELEMETRY_ENABLED` | `false` | Turn on OpenTelemetry export (traces and the provider/WebSocket metrics). When off, `/ready` reports `telemetry: disabled` (production reported that after the 2026-11-28 deploy, although `scripts/gcp-bootstrap.ps1` sets it to `true`; check `/ready` rather than assume). |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | *(empty)* | OTLP endpoint to export to when telemetry is on. |
| `OTEL_EXPORTER_OTLP_HEADERS` | *(empty)* | Headers for the OTLP exporter (for example an auth token). Never logged. |
| `OTEL_TRACES_SAMPLER` | `parentbased_traceidratio` | Trace sampler; only `parentbased_traceidratio` is supported. |
| `OTEL_TRACES_SAMPLER_ARG` | `0.1` | Sampling ratio, 0 to 1. |
| `TELEMETRY_EXPORT_TIMEOUT_SECONDS` | `5` | Export timeout. |
| `TELEMETRY_MAX_ATTRIBUTE_BYTES` | `1024` | Longest attribute value exported; longer values are truncated. |
| `TELEMETRY_SERVICE_NAMESPACE` | `composer` | `service.namespace` resource attribute. |
| `APP_NAME` | `composer` | Service name reported by `/health`. |
| `ENVIRONMENT` | `development` | `development` or `production`. `production` turns on the startup checks marked Required below. |
| `LOG_LEVEL` | `INFO` | Root log level (`DEBUG`, `INFO`, `WARNING`, ...). |

### Database

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql://composer:composer@localhost:5432/composer` | **Required in production** (startup refuses the default). Postgres connection string. Required. |
| `DB_CONNECT_MAX_ATTEMPTS` | `3` | Max connect attempts during startup before giving up. |
| `DB_CONNECT_TIMEOUT_SECONDS` | `3.0` | Per-attempt timeout for the database to become reachable. |
| `DB_CONNECT_INITIAL_BACKOFF_SECONDS` | `0.5` | Backoff before the 2nd connect attempt; doubles each retry after. |
| `DB_POOL_SIZE` | `5` | Persistent SQLAlchemy connections per process. |
| `CHECKPOINTER_POOL_MIN_SIZE` | `1` | Idle connections the checkpointer pool keeps (D4 budget). |
| `CHECKPOINTER_POOL_MAX_SIZE` | `5` | Max checkpointer pool connections per process (D4 budget). |
| `CHECKPOINTER_POOL_TIMEOUT_SECONDS` | `10.0` | Seconds to wait for a checkpointer pool connection. |
| `CHECKPOINTER_USE_DIRECT_ENDPOINT` | `false` | Connect the checkpointer to Neon's direct (non-pooler) endpoint (D4). |
| `DATABASE_DIRECT_URL` | *(unset)* | Direct (non-pooler) Postgres URL for LISTEN and the checkpointer's direct mode; derived from DATABASE_URL (the -pooler host suffix removed) when unset. |
| `EVENT_LISTENER_IDLE_CLOSE_SECONDS` | `30.0` | Seconds after the last WebSocket stops watching before the process closes its LISTEN connection, so an idle instance never keeps Neon compute awake. |
| `DB_MAX_OVERFLOW` | `5` | Extra SQLAlchemy connections allowed under load. |
| `STARTUP_TIMEOUT_SECONDS` | `60.0` | Seconds the database-facing startup steps may take before startup fails. |

### Auth

| Variable | Default | Purpose |
|---|---|---|
| `JWT_SECRET` | `dev-only-not-for-production` | **Required in production** (startup refuses the default). JWT signing secret. Rotate for production. |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm. |
| `JWT_ACCESS_TTL_SECONDS` | `28800` | Access token: 8h — enterprise norm (balance between re-auth friction and blast-radius of a leaked token). Rotated transparently by the NextAuth JWT callback well before expiry, so users never see 401 in practice. |
| `JWT_REFRESH_TTL_SECONDS` | `2592000` | Refresh token: 30 days. Idle users must re-auth after this window; active users rotate their refresh token on every /auth/refresh call, so continuous activity extends the window indefinitely. |
| `JWT_PASSWORD_CHANGE_TTL_SECONDS` | `1800` | Shared by the admin-forced reset (ADR-0024) and self-service email reset (ADR-0027) — 30 min balances the admin-handoff case (interactive, could be shorter) against the email case (user needs time to check their inbox). |

### Encryption

| Variable | Default | Purpose |
|---|---|---|
| `ENCRYPTION_KEY` | *(empty)* | **Required in production** (startup refuses the default). 32-byte base64 key for encrypting stored secrets. |

### LangSmith tracing

| Variable | Default | Purpose |
|---|---|---|
| `LANGCHAIN_TRACING_V2` | `false` | Send LangChain/LangGraph traces to LangSmith. Keep it false for local test runs (tests force it off unless COMPOSER_TEST_TRACING=1). |
| `LANGCHAIN_API_KEY` | *(empty)* | LangSmith API key. |
| `LANGCHAIN_PROJECT` | `composer` | LangSmith project name. |
| `LANGCHAIN_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API endpoint. |

### LLM and embedding providers

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | *(empty)* | Anthropic API key |
| `OPENAI_API_KEY` | *(empty)* | OpenAI API key |
| `GOOGLE_API_KEY` | *(empty)* | Google AI Studio API key |
| `GROQ_API_KEY` | *(empty)* | Groq API key |
| `DEEPSEEK_API_KEY` | *(empty)* | DeepSeek API key |
| `QWEN_API_KEY` | *(empty)* | Alibaba DashScope/Qwen API key |
| `DASHSCOPE_API_KEY` | *(empty)* | Alibaba DashScope API key |
| `SILICONFLOW_API_KEY` | *(empty)* | SiliconFlow API key |
| `ZHIPU_API_KEY` | *(empty)* | Zhipu/BigModel API key |
| `COHERE_API_KEY` | *(empty)* | Cohere API key |
| `JINA_API_KEY` | *(empty)* | Jina AI API key |
| `VOYAGE_API_KEY` | *(empty)* | Voyage AI API key |
| `PINECONE_INFERENCE_API_KEY` | *(empty)* | Pinecone Inference API key |
| `TYPESAFE_API_KEY` | *(empty)* | TypeSafe API key (optional decision backend). |

### Agent tools

| Variable | Default | Purpose |
|---|---|---|
| `TAVILY_API_KEY` | *(empty)* | Tavily web-search API key |
| `SERPER_API_KEY` | *(empty)* | Serper.dev Google-search API key |
| `FIRECRAWL_API_KEY` | *(empty)* | Firecrawl web-scrape API key |
| `BROWSERLESS_API_KEY` | *(empty)* | Browserless headless-Chrome API key |

### Gamma and email (Resend)

| Variable | Default | Purpose |
|---|---|---|
| `GAMMA_API_KEY` | *(empty)* | Gamma.app public API key. |
| `RESEND_API_KEY` | *(empty)* | Resend API key for email delivery. |
| `RESEND_FROM_EMAIL` | `noreply@script-research.online` | Verified Resend sender address for transactional emails (password reset, etc). |

### Google Drive

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_OAUTH_CLIENT_ID` | *(empty)* | Google Cloud OAuth 2.0 Client ID (Web application type). |
| `GOOGLE_OAUTH_CLIENT_SECRET` | *(empty)* | Google Cloud OAuth 2.0 Client Secret, paired with google_oauth_client_id. |
| `GOOGLE_PICKER_API_KEY` | *(empty)* | Google Cloud API key restricted to the Picker API, used by the frontend to embed the Drive folder picker (separate from the OAuth client credentials). |

### Jira

| Variable | Default | Purpose |
|---|---|---|
| `JIRA_DOMAIN` | *(empty)* | Jira Cloud domain (e.g. your-org.atlassian.net). |
| `JIRA_EMAIL` | *(empty)* | Jira Cloud account email for Basic auth. |
| `JIRA_API_TOKEN` | *(empty)* | Jira Cloud API token (from https://id.atlassian.com/manage/api-tokens). |

### Arcade

| Variable | Default | Purpose |
|---|---|---|
| `ARCADE_API_KEY` | *(empty)* | Arcade.dev API key. |

### Deployment mode

| Variable | Default | Purpose |
|---|---|---|
| `COMPOSER_DEPLOYMENT_MODE` | `standalone` | 'standalone' owns users + issues its own JWTs; 'embedded' trusts JWTs from IEP. |

### Embedded mode

| Variable | Default | Purpose |
|---|---|---|
| `IEP_JWT_ISSUER` | *(empty)* | Expected `iss` claim in IEP-issued JWTs. |
| `IEP_JWKS_URL` | *(empty)* | RS256: URL to fetch IEP's public keys (Phase 7b). |
| `IEP_SHARED_SECRET` | *(empty)* | HS256: shared secret with IEP (Phase 7a path). |
| `IEP_UI_ORIGIN` | *(empty)* | Exact origin allowed by CORS when embedded. |

### CORS

| Variable | Default | Purpose |
|---|---|---|
| `COMPOSER_FRONTEND_ORIGINS` | *(empty)* | Comma-separated list of frontend origins allowed by CORS when deployment_mode='standalone' and environment='production'. Each entry must be an exact scheme+host+port match, e.g. 'https://composer.example.com,https://composer-frontend-xyz-uc.a.run.app'. Empty in production rejects every cross-origin request. |

### Public URLs

| Variable | Default | Purpose |
|---|---|---|
| `FRONTEND_URL` | `http://localhost:3000` | **Required in production** (startup refuses the default). Base URL of the Composer frontend, used to build absolute links in backend-sent emails (e.g. password-reset links). Production sets this to https://www.flowcomposer.online. |

### Approvals

| Variable | Default | Purpose |
|---|---|---|
| `APPROVAL_LINK_TTL_HOURS` | `72` | How long an emailed approve/reject link stays valid. After it expires, in-app approval (POST /executions/{id}/resume) still works — this only bounds the emailed shortcut. |
| `BACKEND_PUBLIC_URL` | `http://localhost:8000` | **Required in production** (startup refuses the default). Public base URL of THIS backend (not the frontend) — used to build emailed approve/reject links, which must resolve directly to the backend since they trigger a server-side resume. Production sets this to the Cloud Run backend service URL. |
| `APPROVAL_WAIT_TIMEOUT_HOURS` | `0` | Auto-fail a waiting_approval execution after this many hours with no decision, independent of the emailed link's own shorter TTL. Set 0 to disable approval expiry (the default). |
| `APPROVAL_ATTACHMENT_ROOT` | `/tmp/composer-attachments` | Filesystem root a user-approval node's attachmentPath must resolve inside of. attachmentPath is substituted from workflow state (typically {{lastOutput}} from an upstream file-write node), so it's treated the same as any other state-substituted value that reaches a filesystem read: bounded to a known-safe root rather than trusted to point anywhere readable on the server. A path outside this root is skipped (email still sends, without the attachment) rather than read. |
| `APPROVAL_ATTACHMENT_MAX_BYTES` | `10485760` | Max size of a file attached to an approval email. Larger files are skipped (email still sends, without the attachment) rather than inflating the email payload or blowing up memory on a base64-encode of an unexpectedly huge file. |

### Password hashing

| Variable | Default | Purpose |
|---|---|---|
| `BCRYPT_ROUNDS` | `12` | bcrypt cost factor. |

### Size caps

| Variable | Default | Purpose |
|---|---|---|
| `MAX_WORKFLOW_NODES` | `100` | Max nodes per workflow. |
| `MAX_WORKFLOW_EDGES` | `200` | Max edges per workflow. |
| `MAX_EXECUTION_INPUT_BYTES` | `1000000` | Max bytes for POST /executions input (JSON-serialized). |

### HTTP node (SSRF policy)

| Variable | Default | Purpose |
|---|---|---|
| `SSRF_PROTECTION_ENABLED` | `true` | Block the HTTP node from reaching loopback/private/link-local/metadata addresses. Only disable for a fully trusted, single-tenant deployment. |
| `HTTP_NODE_ALLOW_HTTP` | `false` | Allow plain http:// (not just https://) for the HTTP node. |
| `HTTP_NODE_HOSTNAME_ALLOWLIST` | *(empty)* | Comma-separated hostnames (lowercase, exact match) the HTTP node may reach even though they'd otherwise be blocked — e.g. a private VPC service an administrator intentionally wants workflows to call. Same comma-separated convention as COMPOSER_FRONTEND_ORIGINS. |
| `HTTP_NODE_MAX_RESPONSE_BYTES` | `5000000` | Max bytes buffered from an HTTP node response before aborting. |

### Execution input

| Variable | Default | Purpose |
|---|---|---|
| `STRICT_EXECUTION_INPUT_ENABLED` | `false` | Reject execution input containing any variable not declared on the workflow's Start node. Off by default for backward compatibility. |

### Rate limits (requests per minute)

| Variable | Default | Purpose |
|---|---|---|
| `RATE_LIMIT_EXECUTIONS_PER_MINUTE` | `30` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_LOGIN_PER_MINUTE` | `10` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_REGISTER_PER_MINUTE` | `5` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_REFRESH_PER_MINUTE` | `30` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_CHANGE_PASSWORD_PER_MINUTE` | `10` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_RESUME_PER_MINUTE` | `60` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_MCP_TEST_PER_MINUTE` | `10` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_EXPRESSION_TEST_PER_MINUTE` | `30` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_PICKER_TOKEN_PER_MINUTE` | `10` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_API_RUN_PER_MINUTE` | `60` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_USERS_SEARCH_PER_MINUTE` | `30` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_FORGOT_PASSWORD_PER_MINUTE` | `5` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_APPROVAL_EMAIL_PER_MINUTE` | `20` | Higher than forgot-password's 5/min: legitimate approve/reject clicking plus headroom for transient email-security-scanner prefetches (e.g. Microsoft Safe Links) both need to fit without tripping the limiter. |
| `RATE_LIMIT_BUILDER_PER_MINUTE` | `20` | See the rate-limit table in docs/api-reference.md. |
| `RATE_LIMIT_INSIGHTS_PER_MINUTE` | `30` | See the rate-limit table in docs/api-reference.md. |

### Reverse proxy

| Variable | Default | Purpose |
|---|---|---|
| `TRUSTED_PROXY_HOPS` | `1` | Number of proxy-appended X-Forwarded-For entries (counted from the right) to trust — see src/security/proxy_headers.py. 1 = Cloud Run's front end directly in front of the container (this project's production topology); raise it if a load balancer is ever added in front; 0 = ignore forwarded headers entirely. |

### Durable execution (Cloud Tasks)

| Variable | Default | Purpose |
|---|---|---|
| `GCP_PROJECT_ID` | *(empty)* | Google Cloud project that owns the Cloud Tasks queue. |
| `GCP_REGION` | `us-central1` | Region of the Cloud Tasks queue. |
| `CLOUD_TASKS_QUEUE` | `composer-executions` | Cloud Tasks queue that delivers executions. |
| `CLOUD_TASKS_SERVICE_ACCOUNT` | *(empty)* | **Required in production** (startup refuses the default). Service account Cloud Tasks uses to mint the OIDC token it presents to the claim-and-run endpoint. May be empty only when ENVIRONMENT= development (auth skipped — see src/api/internal.py's _verify_internal_oidc); required in production (src/config_validation.py). |
| `EXECUTION_MAX_RUNTIME_SECONDS` | `1740` | Processing has one budget: runtime plus time to cancel and persist. Cloud Tasks delivery and the execution lease share that deadline. validate_execution_timing enforces the 1800-second delivery ceiling. |
| `EXECUTION_SHUTDOWN_GRACE_SECONDS` | `30` | Time a processing attempt gets to cancel and save state when its runtime budget runs out. |
| `ORPHANED_RUNNING_GRACE_SECONDS` | `120` | Grace for a running attempt without a lease, measured from runningSince. |
| `EXECUTION_EVENTS_RETENTION_DAYS` | `30` | P1-4 ("add bounded retention and cleanup"): sweep_old_execution_events deletes execution_events rows older than this. Event rows carry no operational state (only SSE/WebSocket replay history), so unbounded growth is pure Postgres storage/index bloat with no functional upside — 30 days comfortably covers any realistic "what happened on that run" investigation window. |

### Maintenance sweeper

| Variable | Default | Purpose |
|---|---|---|
| `EXECUTION_SWEEPER_INTERVAL_SECONDS` | `300` | How often the background sweeper runs. Set 0 to disable. |

### SSO (Azure AD / Entra ID)

| Variable | Default | Purpose |
|---|---|---|
| `SSO_ENABLED` | `false` | Enable /auth/sso-exchange endpoint. |
| `SSO_AZURE_AD_TENANT_ID` | *(empty)* | Azure AD tenant ID; required when sso_enabled=True. |
| `SSO_AZURE_AD_EXPECTED_AUDIENCE` | *(empty)* | Expected 'aud' claim in Azure-issued JWTs. |

### Read outside `Settings`

| Variable | Read by | Purpose |
|---|---|---|
| `TEST_DATABASE_URL` | `tests/conftest.py` | Database for integration tests. Must not be a production database. Apply migrations first: `DATABASE_URL=$TEST_DATABASE_URL uv run alembic upgrade head`. |
| `COMPOSER_TEST_TRACING` | `tests/conftest.py` | Set to `1` to let a test run send LangSmith traces; otherwise tests force tracing off. |
| `VERCEL_API_TOKEN`, `VERCEL_PROJECT_ID` | `composer keys` CLI (`src/cli/keys.py`) | Sync LLM keys stored in Postgres to the Vercel project's environment. |
| `OAB_MCP_OAUTH_ENCRYPTION_KEY` | OAB → Composer migration (`src/migration/runner.py`) | The key the earlier prototype encrypted MCP OAuth tokens with; only needed for a one-off migration. |
| `E2B_API_KEY` | nothing | Listed in `.env.example` and the `e2b-code-interpreter` dependency is declared, but no node calls E2B: `transform` and `data-transform` evaluate safe `simpleeval` expressions. |

## Frontend (Next.js)

Production runs the frontend on Cloud Run (`composer-frontend`). There, `NEXT_PUBLIC_*` values are build arguments passed by `deploy-gcp.yml` (only `NEXT_PUBLIC_COMPOSER_API_URL` and `NEXT_PUBLIC_GOOGLE_PICKER_API_KEY` today) and are baked in at build time, so changing one needs a rebuild; runtime secrets such as `NEXTAUTH_SECRET` come from Secret Manager. Locally use `frontend/.env.local` (template in [`frontend/.env.example`](../../frontend/.env.example)); on the alternate Vercel path, the Vercel project settings.

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_COMPOSER_API_URL` | Backend base URL the browser calls. |
| `NEXTAUTH_SECRET` | Secret NextAuth signs its session JWTs with. Required. |
| `NEXTAUTH_URL` | Public URL of the frontend, for NextAuth callbacks. |
| `NEXT_PUBLIC_AZURE_SSO_ENABLED` | Show the Microsoft sign-in button. Pair with the backend's `SSO_ENABLED`. **Known gap:** `deploy-gcp.yml` and `frontend/Dockerfile` do not pass it as a build argument yet, so a Cloud Run build cannot show the button (see [azure-sso.md](azure-sso.md)). |
| `AZURE_AD_TENANT_ID`, `AZURE_AD_CLIENT_ID`, `AZURE_AD_CLIENT_SECRET` | Azure AD / Entra ID app registration for SSO ([azure-sso.md](azure-sso.md)). |
| `NEXT_PUBLIC_GOOGLE_PICKER_API_KEY` | Google Picker key for choosing Drive folders in the Designer. |
| `PW_BASE_URL`, `CI` | Playwright e2e only: target URL and CI mode. |
