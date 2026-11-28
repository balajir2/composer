# Monitoring

**Audience:** platform ops/SRE. Covers Google Cloud telemetry, LangSmith traces, backend (Cloud Run)
logs, optional Vercel frontend logs, error rate monitoring, rate-limit observability, and the
post-cutover watchlist.

## Google Cloud telemetry

The Cloud Run telemetry sidecar forwards OpenTelemetry metrics to Cloud Monitoring. Import the
versioned [Composer dashboard](../../deploy/monitoring/composer-dashboard.json) and review the
[telemetry SLIs, objectives, and current measurement limits](telemetry-slos.md). Current application
metrics cover provider calls and WebSocket delivery; execution and HTTP SLOs still use their stated
external or aggregate database sources until the corresponding catalogued instruments are emitted.

The [alert policy bundle](../../deploy/monitoring/alerts.yaml) currently covers sustained provider
failures and WebSocket send failures. Each policy carries an owner, severity, window, and incident
runbook anchor. The YAML file is a bundle of API policy objects; submit each item in `alertPolicies`
as a separate Cloud Monitoring `AlertPolicy` create request. Google Cloud's API accepts policy
objects from JSON or YAML files; see the [official API guide](https://docs.cloud.google.com/monitoring/alerts/policies-in-api).
Set the active project in the gcloud configuration before import. Exercise alerts in staging and
record the incident IDs and metric evidence in the deployment checklist before enabling paging.

Don't create filters for request rate, queue age, claims, exporter health, execution terminal status,
token use, or cost until those metrics are emitted and their descriptors are visible in Cloud
Monitoring. Collector queue/retry configuration is not an application exporter-health metric.

Complete the [monthly telemetry maintenance checklist](telemetry-monthly-maintenance.md) to review
cost, signal volume, SLOs, export health, cardinality, privacy, access, retention, and configuration
drift.

The backend reports telemetry state in `GET /ready` under `components.telemetry`: `disabled` when
`TELEMETRY_ENABLED` is false (the code default), `ready` when the tracer and meter providers started,
`degraded` when telemetry is enabled but they did not. A `degraded` or `disabled` value never makes
`/ready` fail. Note that `scripts/gcp-bootstrap.ps1` deploys the backend with `TELEMETRY_ENABLED=true`
and `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`; check the live service's env vars and
`/ready` before assuming production telemetry is on or off (the default trace sampler is
`parentbased_traceidratio` at 0.10).

Before production activation, follow the [staging telemetry activation runbook](telemetry-staging.md)
to validate the collector, 10% trace sampling, budget guardrail, no-traffic canary, and evidence
collection.

---

## 1. LangSmith tracing

LangSmith captures every LangGraph execution trace — node-by-node inputs, outputs, token counts,
latency, and errors — without code changes beyond setting two env vars.

### Setup

1. Sign in at [smith.langchain.com](https://smith.langchain.com).
2. Create a project named `composer-production` (or match `LANGCHAIN_PROJECT` in your env vars).
3. On the backend (Cloud Run env vars, or your local `.env`), set:

```
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=lsv2_pt_...     # from LangSmith → Settings → API Keys
LANGCHAIN_PROJECT=composer-production
LANGCHAIN_ENDPOINT=https://api.smith.langchain.com
```

`LANGCHAIN_API_KEY` can also be stored in Postgres as the `langsmith` provider (Admin → LLM keys or
`composer keys set langsmith ...`; see [llm-keys.md](llm-keys.md)). On Cloud Run the bootstrap script
maps the Secret Manager secret `composer-langchain-key` to `LANGCHAIN_API_KEY`.

4. Deploy a new backend revision after changing env vars (a push to `main`, or
   `gcloud run services update composer-backend --update-env-vars=...`, which creates one).

### What you get

- Every `POST /executions` call creates a LangSmith run with a tree of node runs.
- Agent nodes show the full prompt, tool calls, and LLM response.
- MCP tool calls appear as sub-runs with their input/output.
- Guardrail evaluations appear as annotated runs.
- Errors (node failures, LLM provider errors, timeout) are tagged automatically.

### Filtering traces

In the LangSmith UI, filter by:
- **Project:** `composer-production`
- **Status:** `error` — shows all failed runs
- **Tags:** set in `LANGCHAIN_PROJECT`; ops can add custom tags by extending executor code (Phase 10 enhancement)
- **Date range:** narrow to the cutover window to monitor migration-period executions

### Disabling tracing

Set `LANGCHAIN_TRACING_V2=false` on the backend and deploy a new revision. All other LangSmith env vars can remain — they have
no effect when tracing is disabled.

---

## 2. Backend logs (Cloud Run) and frontend logs

Composer's FastAPI app writes one JSON object per line to stdout (`src/telemetry/logging.py`):
`level`, `logger`, an `event` name for approved operational events, correlation ids when present, and
for exceptions only the safe fields `exception.type`, `exception.chain`, `exception.frames` and
`exception.root_frames` (no exception messages, no file paths). Uvicorn access lines are reduced to
`event: http.access`, `method` and `status_code`. Prompts, node inputs and outputs, headers and
secrets are redacted or never logged. Cloud Run ships stdout to Cloud Logging.

### Viewing backend logs

```powershell
gcloud run services logs read composer-backend --region=us-central1 --limit=100
gcloud run services logs tail composer-backend --region=us-central1
```

Or Cloud Console → Cloud Run → `composer-backend` → **Logs**. Filter `jsonPayload.level="ERROR"`
for errors, `jsonPayload.event="http.access" AND jsonPayload.status_code>=500` for server errors,
and `jsonPayload.event="http.access" AND jsonPayload.status_code=429` for rate limiting.
See [observability.md](observability.md) for the log patterns and what they mean.

### Log level

Set `LOG_LEVEL=DEBUG` on the backend for verbose output during an investigation and revert to
`INFO` afterwards (`gcloud run services update composer-backend --update-env-vars=LOG_LEVEL=DEBUG`
creates a new revision).

### Frontend logs

`composer-frontend` logs appear the same way (`gcloud run services logs read composer-frontend ...`).
Only on the alternate Vercel frontend path do Vercel's runtime logs apply: Vercel dashboard →
project → **Logs**, and a log drain (Vercel → **Settings** → **Log Drains**) to forward them to
Datadog, Logtail, Papertrail or any HTTPS endpoint that accepts NDJSON. Vercel never carries backend
logs: the FastAPI backend cannot run there (see [vercel-setup.md](vercel-setup.md)).

---

## 3. Error rate monitoring

### Using Cloud Run's built-in metrics

Cloud Console → Cloud Run → `composer-backend` → **Metrics** shows request count, request latency
percentiles, container CPU and memory utilisation, instance count and startup latency, with no
additional configuration. Use the `/ready` and `/health` uptime checks for availability (see
[telemetry-slos.md](telemetry-slos.md)). On the alternate Vercel frontend path, Vercel's
Observability tab shows frontend request volume and error rate.

### Using an external APM

If your org uses Datadog, New Relic, or Sentry, configure the relevant SDK or log parsing.

**Sentry (lightweight option):**

1. Create a Sentry project for `composer`.
2. Sentry is **not built in**: `Settings` has no Sentry option and `sentry-sdk` is not a dependency,
   so adopting it is a code change (new dependency, initialization in `src/main.py`) that needs
   review against the privacy contract in [../telemetry/privacy-and-cardinality.md](../telemetry/privacy-and-cardinality.md).
   Today, rely on Cloud Run metrics, Cloud Logging, the Google Cloud telemetry above and LangSmith
   for error visibility.

### Key error signals to alert on

| Signal | Threshold | Likely cause |
|---|---|---|
| HTTP 5xx rate | > 1% of requests | App crash, Postgres connectivity, missing env var |
| HTTP 401/403 rate spike | > 20% sudden increase | JWT secret rotation without session invalidation notice |
| HTTP 429 rate spike | > 10% of requests | Rate limit hit; investigate source IP / user |
| LangSmith error runs | > 5% of traces | LLM provider outage, key expiry, MCP connectivity |
| `POST /executions` p99 latency | > 30s | LLM slow response, MCP tool timeout, Postgres slow query |

---

## 4. Rate-limit observability

Composer's rate limiter is **Postgres-backed** (`rate_limit_buckets` table, `PostgresRateLimiter` —
ADR-0033/P1-4), an atomic token-bucket per `(route, client)` pair. It is correct across every
backend instance (Cloud Run's multi-instance scaling, or any other deployment shape) since bucket state lives in the shared database, not per-process memory.

**Implications for observability:**

- There is one source of truth for rate-limit state: query `rate_limit_buckets` directly if you need
  to inspect a specific caller's remaining tokens.
- A rate-limit hit returns HTTP 429 with a `Retry-After` header and the detail `Rate limit exceeded. Retry after N seconds.`; the application does not write a separate log line for it.
- Filter backend access logs for `jsonPayload.event="http.access" AND jsonPayload.status_code=429` to detect sustained rate-limit pressure.
- Because state is shared (not per-instance), the configured limit is the *actual* effective limit
  per caller — no multiplication by instance count, and no under-counting from cold starts resetting
  in-memory state.

**Configured limits (from `src/config.py`):**

| Endpoint group | Default limit | Config variable |
|---|---|---|
| `POST /executions` | 30/min | `RATE_LIMIT_EXECUTIONS_PER_MINUTE` |
| `POST /auth/login` | 10/min | `RATE_LIMIT_LOGIN_PER_MINUTE` |
| `POST /auth/register` | 5/min | `RATE_LIMIT_REGISTER_PER_MINUTE` |
| `POST /auth/refresh` | 30/min | `RATE_LIMIT_REFRESH_PER_MINUTE` |
| `POST /executions/{id}/resume` | 60/min | `RATE_LIMIT_RESUME_PER_MINUTE` |
| `POST /mcp-servers/{id}/test` | 10/min | `RATE_LIMIT_MCP_TEST_PER_MINUTE` |
| `POST /api/run/{slug}` (external invoke) | 60/min | `RATE_LIMIT_API_RUN_PER_MINUTE` |
| Change password | 10/min | `RATE_LIMIT_CHANGE_PASSWORD_PER_MINUTE` |
| Forgot password | 5/min | `RATE_LIMIT_FORGOT_PASSWORD_PER_MINUTE` |
| Emailed approve/reject links | 20/min | `RATE_LIMIT_APPROVAL_EMAIL_PER_MINUTE` |
| Expression test | 30/min | `RATE_LIMIT_EXPRESSION_TEST_PER_MINUTE` |
| Google Picker token | 10/min | `RATE_LIMIT_PICKER_TOKEN_PER_MINUTE` |
| User search | 30/min | `RATE_LIMIT_USERS_SEARCH_PER_MINUTE` |
| Builder | 20/min | `RATE_LIMIT_BUILDER_PER_MINUTE` |

These are `Settings` fields read from env vars at startup. To adjust limits without a code change,
update the env var on the backend (a new Cloud Run revision picks it up).

---

## 5. Post-cutover watchlist

Run through this checklist in the 48 hours after cutover from OAB to Composer.

### Immediately after cutover (hour 0–2)

- [ ] `GET /health` returns 200 and `GET /ready` returns 200 (`database: ready`, `schema: current`, `runtime: ready`) from the production URL.
- [ ] At least one test execution completes successfully end-to-end (POST /executions → WebSocket
  events → `completed` status).
- [ ] LangSmith shows traces from the production project (at least one run visible).
- [ ] LLM keys are active: attempt a single-agent workflow with the Anthropic provider; confirm no
  auth errors in LangSmith.
- [ ] Cloud Run logs for `composer-backend` show no startup errors or repeated crashes.
- [ ] Admin user can log in and access `GET /admin/llm-keys`.

### First 24 hours

- [ ] At least 3 users reconciled (run `composer reconcile --email X` for first arrivals; confirm
  their workflows appear).
- [ ] No unexpected spike in 5xx responses (< 1% target).
- [ ] No `mcp_oauth_tokens` decryption errors reported by users (MCP connections working).
- [ ] Rate limits not triggering for normal usage patterns (filter Cloud Run access logs for status 429).
- [ ] Neon connection count not approaching the database's max_connections limit (check Neon console
  → Monitoring → Connections).

### First 48 hours

- [ ] All expected users reconciled or have registered and can see their data.
- [ ] Any user-reported "I can't see my workflows" issues resolved via reconcile (see
  [admin-operations.md §6](admin-operations.md)).
- [ ] LangSmith error rate < 5% of traces.
- [ ] WebSocket connections stable (check Cloud Run logs for websocket close code 1011 = internal
  error).
- [ ] PITR restore window confirmed in the database provider console against the deployment's approved recovery policy.
- [ ] LLM key rotation scheduled: set a calendar reminder for the next rotation cycle (e.g., 90
  days).

### Ongoing monitoring rhythm

- **Daily:** Cloud Run metrics (5xx rate) — confirm < 1%.
- **Weekly:** LangSmith error runs — review and triage any recurring failure patterns.
- **Monthly:** LLM API key rotation across all providers (see [llm-keys.md §5](llm-keys.md)).
- **Quarterly:** Neon PITR restoration drill — restore a snapshot to a test branch; confirm data
  integrity.

---

## Cross-references

- [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md) — Cloud Run logs, revisions and env vars
- [vercel-setup.md](vercel-setup.md) — alternate Vercel frontend setup, log drain configuration point
- [postgres-setup.md](postgres-setup.md) — Neon console, PITR, connection monitoring
- [llm-keys.md](llm-keys.md) — LangSmith key management; key rotation
- [admin-operations.md](admin-operations.md) — reconciliation, user triage
