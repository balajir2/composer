# Observability Runbook

> **Maintained by:** Balaji Rajan (`balajirajan@gmail.com`)
> **Audience:** SREs, on-call engineers, anyone debugging production behaviour.
> **Companion docs:** [monitoring.md](monitoring.md) for the alarm setup, [incident-response.md](incident-response.md) for what to do when alarms fire, [scaling.md](scaling.md) for the capacity-related signals.

This runbook describes **what to look at, where to look, and what each signal means**. It's the reference for "I see X, what does it mean and where did it come from?"

## The three pillars

Composer's observability fits the standard three-pillar model:

| Pillar | What it answers | Where it lives |
|---|---|---|
| **Logs** | What happened, as structured JSON events and exception metadata | Cloud Run / Cloud Logging for backend and frontend, and Postgres service logs |
| **Metrics** | How much, how fast, how often | Host metrics and operator-defined DB/log-derived measurements |
| **Traces** | What did a single workflow execution actually do | LangSmith (when enabled) |

The pillars complement each other. Most investigations start with metrics ("what changed?"), drill into traces ("what happened in that one bad run?"), and confirm with logs ("what was the exact error message?").

## Logs

### Backend logs

Composer writes one JSON object per line to stdout (`src/telemetry/logging.py`; Cloud Run ships it to Cloud Logging). Log lines are deliberately sparse and privacy-preserving: free-text messages are **not** included, so you cannot grep for the English text of a log call. Every line carries:

| Field | Meaning |
|---|---|
| `level` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` |
| `logger` | Module path (e.g., `src.api.executions`) |
| `event` | Present on approved operational events (table below) and on `http.access` lines |
| `method`, `status_code` | On `http.access` lines (uvicorn access log reduced to these) |
| `trace_id`, `span_id`, `request_id`, `execution_id`, `attempt_id`, `node_id` | Correlation ids, present when the record was written inside that context |
| `exception.type`, `exception.chain`, `exception.frames`, `exception.root_frames` | On records that carry an exception: class names and `module:function` frames only, never the exception message or file paths. Lines are capped at 4 KiB; outer frames are dropped first |

Log level is controlled by the `LOG_LEVEL` env var (default `INFO`). Raising it to `DEBUG` does not add free text or payloads to the JSON lines, but only enable it temporarily during investigation.

Because messages are not logged, diagnose by `event`, `exception.*` and the correlation ids, then go to the database (`workflow_executions`, `execution_attempts`, `execution_events`) or LangSmith for detail. In Cloud Logging, filter with `jsonPayload.event="..."` and `jsonPayload.execution_id="<id>"`.

Operational events (`jsonPayload.event`) and what they mean:

| Event | Meaning |
|---|---|
| `startup` / `shutdown` | Backend booted or stopped (the version is in `/health`) |
| `config.cors_empty` | `COMPOSER_FRONTEND_ORIGINS` is empty in standalone production: every browser cross-origin call will be rejected |
| `http.access` | One per request: `method` and `status_code` only |
| `sweeper.started` (`interval_seconds`, `orphan_grace_seconds`, `approval_timeout_hours`) | The local maintenance loop booted. Cloud Run normally disables it (`EXECUTION_SWEEPER_INTERVAL_SECONDS=0`) and uses `POST /internal/sweep` instead |
| `sweeper.disabled` | The local loop is disabled; expected when Cloud Scheduler drives production maintenance |
| `sweeper.orphaned` (`count`, `failed_count`, `error_count`) | Lease-less running attempts older than their claim grace were selected; `failed_count` counts successful conditional failures with `failure_code=orphaned_running`; lost races count as scanned but not failed |
| `sweeper.leases` (`count`, `failed_count`, `error_count`) | Running attempts with expired leases were selected; `failed_count` counts failures with `failure_code=lease_expired`; a concurrently renewed live lease survives. Runs through `/internal/sweep`, not the local fallback loop |
| `sweeper.approvals` (`count`, `expired_count`, `error_count`) | Opt-in approval expiration ran (`APPROVAL_WAIT_TIMEOUT_HOURS=0` disables it) |
| `sweeper.events_deleted` (`count`) | `execution_events` rows past retention were deleted |
| `sweeper.error` | The local loop hit an unexpected error |

Other things you will see are records at `ERROR` with `exception.*` fields (a failed execution, a crashed `claim_and_run`, a failed sweep component) and no event name; read `logger` and `exception.type`. A rejected OIDC token on `/internal/*` is different: it is a `WARNING` record from `logger="src.api.internal"` with no `exception.*` fields (a missing token logs nothing), plus an `http.access` line with `status_code=401` (paths are not logged), so a filter on `ERROR` will not find it. For `POST /internal/sweep`, the HTTP response body, not a log line, is the contract: inspect `orphaned_running`, `leases_expired`, `approvals_expired` and `events_deleted`; a `null` component means it raised, even when the HTTP status is 200. An OIDC rejection on `/internal/*` means the Cloud Tasks queue's or Scheduler job's service account does not match `CLOUD_TASKS_SERVICE_ACCOUNT`.

Sweep summary lines appear only when rows were selected; their absence does not prove maintenance stopped. Check the configured `composer-sweep` job's dispatch history and `/internal/sweep` component results. Failures never enqueue automatic lease replay. An execution's original age is not an abandonment signal: a live lease or fresh resumed `runningSince` protects a healthy attempt.

### Postgres logs

Long-running queries, deadlocks, and slow execution plans appear here. Keep an eye on:

| Pattern | Meaning | Action |
|---|---|---|
| `LOG: duration: <N>ms statement: ...` | Slow query | If routine, the workload may need an index. If sudden, check for plan regression. |
| `ERROR: deadlock detected` | Two transactions waiting on each other | Usually transient; investigate if recurring |
| `WARNING: connections to be terminated due to administrator command` | Host is restarting — typically host maintenance | Coordinate with host's status page |

Most production setups don't need to read Postgres logs directly; the host's UI surfaces the relevant signals.

### Frontend host logs

Cloud Run is the current deployment target; Vercel is an alternate. The selected host's runtime logs capture frontend rendering and NextAuth failures. Useful for:

- Rendering failures on the canvas (rare; most errors come from backend responses)
- NextAuth callback failures during SSO
- 502/504 from the frontend's API proxy when the backend is misbehaving

## Metrics

### From the application

The application has an OpenTelemetry runtime (`src/telemetry/`) that exports to the Cloud Run collector sidecar when `TELEMETRY_ENABLED=true`, and emits only six metrics: `composer.provider.request`, `composer.provider.request.duration` and four `composer.websocket.*` instruments (connection duration, reconnect, replay count, send failure). There is no Prometheus scrape endpoint, and no HTTP, execution-terminal, queue or cost metrics yet (see [telemetry-slos.md](telemetry-slos.md)). Everything else below is derived from logs and DB queries.

| Metric | How to compute it | What good looks like |
|---|---|---|
| Request rate | Count `POST /executions` per minute from logs | Stable; spikes correlate with customer activity |
| Execution success rate | `count(status='completed') / count(*)` per hour from `workflow_executions` | >95% (lower means systemic issue) |
| Sev-1 incidents per month | Count of postmortems tagged Sev-1 | Trending toward zero |
| Abandoned-attempt failures | Sum successful `orphaned_running` and `leases_expired` counts from `/internal/sweep`, or the corresponding `F failed` log values; avoid counting both sources twice | Trending toward zero; investigate `errored` values or `null` response components separately |
| Mean execution duration | `avg(completed_at - started_at)` per workflow | Workflow-specific; alarm on sudden 2× regression |
| External-invoke 401 rate | Count of `Authorization: Bearer ck_...` 401s per hour | <1% of api_run requests |

### From the host

The container host (Fly / Render / Cloud Run) provides:

- **CPU utilisation** per replica
- **Memory utilisation** per replica
- **Request count + latency** at the load balancer
- **Health check pass rate**

Tune alarm thresholds per [monitoring.md](monitoring.md). For most deployments:
- CPU > 80% sustained for 10 min → warning
- Memory > 85% sustained for 5 min → warning
- Health check pass rate < 99% over 15 min → page

### From Postgres (Neon UI or equivalent)

- **Connection count** vs. plan limit
- **CPU on the compute node**
- **Storage used**
- **Replication lag** (if you have read replicas)
- **Cache hit ratio** (Postgres-level; not the host)

Neon's UI shows all of these in real time.

### From LangSmith

- **Trace count per project** per hour
- **Errored runs** count
- **Token usage by model**
- **Latency distribution** (p50 / p95 / p99) per workflow

These are the highest-signal metrics for "is the LLM side healthy?"

## Traces

LangSmith captures full execution traces when `LANGCHAIN_TRACING_V2=true`. A trace shows:

- Every prompt that went to an LLM, with token counts and latency
- Every tool call, with arguments and result
- The branch taken at each conditional node
- Exceptions, with the full stack trace
- Total wall-clock time + token spend

To find a specific trace:

1. Open the LangSmith project for the deployment
2. Filter by `metadata.execution_id == <id>` (we propagate the Composer execution id into LangSmith metadata)
3. Click the trace; it expands into a tree

For workflows that fail intermittently, sort by error rate and click into a recent failure. The trace usually shows the issue immediately — a malformed tool call, a misshapen agent response, a slow upstream API.

## Tying the three together

A typical investigation flow:

1. **Alarm fires** (metric): "execution success rate < 90% for 30 min"
2. **Find the affected executions**: `SELECT id, failure_code, error FROM workflow_executions WHERE status='failed' AND started_at > now() - interval '1 hour' ORDER BY started_at DESC LIMIT 20;` (see the failure-code table in [incident-response.md](incident-response.md#a-run-shows-a-failure-code))
3. **Pattern in the errors?** If yes (e.g., "ChatAnthropicError: 503"), the issue is the LLM provider. Check the provider's status page; if down, comms.
4. **No clear pattern?** Pick one failed execution. Open its LangSmith trace.
5. **Trace shows the failure point?** Investigate the specific node — bad config, malformed input, dependency issue.
6. **Trace doesn't show it?** Drop into backend logs filtered to the execution id (`jsonPayload.execution_id="<id>"` in Cloud Logging). Records for that run carry `exception.type`, `exception.chain` and `exception.frames`; there is no free-text traceback or message.
7. **Mitigation** per [incident-response.md](incident-response.md). **Postmortem** afterwards.

## Common dashboards

If you're standing up dashboards, the Composer-specific ones we recommend:

### "Composer health overview"

A single dashboard showing:
- Backend uptime (per the external monitor)
- Execution rate per minute
- Execution success rate (last hour)
- p95 execution latency
- Orphaned-running and expired-lease failure counts (should be ~0)
- LangSmith trace volume (should match execution rate)
- Top 10 most-failed workflows in the last 24h

### "Workflow performance"

For deep-dive on a specific workflow:
- Execution count over time
- Success rate
- p50 / p95 / p99 latency
- Token spend (from LangSmith)
- Top error messages

### "Sub-processor health"

How dependent are we on each sub-processor right now?
- Anthropic call count + error rate
- OpenAI call count + error rate
- Each enabled tool provider's call count + error rate
- Each MCP server's call count + error rate

A sudden swing in any of these is signal that something downstream changed.

## What's not yet observable

Honest about gaps:

- **No per-customer cost attribution.** We can't (yet) tell you "Customer X cost $Y in tokens last month" without manual SQL across LangSmith + Composer rows. On the [`../saas/roadmap.md`](../saas/roadmap.md).
- **No real-time per-execution token counter** during the run. LangSmith shows it after the fact.
- **No SLO dashboards** that aggregate across plan tiers. The SLA is computed per-deployment via the external monitor; cross-deployment aggregation is manual today.
- **Limited application telemetry.** The OpenTelemetry runtime and collector sidecar exist, but only provider-request and WebSocket metrics are emitted, plus sampled traces. There is no HTTP, queue, terminal-execution or cost metric and no Prometheus endpoint. Host telemetry, those signals and optional LangSmith tracing together must not be described as complete application observability.
- **No immutable administrator audit ledger.** Execution events and business rows are useful operational evidence, but administrative changes are not all recorded in an append-only, exportable audit table.

## Adjacent docs

- [monitoring.md](monitoring.md) — alarm + paging setup
- [incident-response.md](incident-response.md) — what to do when an alarm fires
- [scaling.md](scaling.md) — capacity-related signals
- [`../decisions.md`](../decisions.md) — ADR-0003 (LangSmith tracing config threading) is the source of truth on how traces flow

## Telemetry contract roadmap

The [signal catalog](../telemetry/signal-catalog.md) and [privacy and cardinality contract](../telemetry/privacy-and-cardinality.md) specify the vendor-neutral instrumentation and baseline query definitions. Log redaction, correlation ids and the provider/WebSocket instruments are implemented; the remaining catalogued instruments are not emitted yet (see [telemetry-slos.md](telemetry-slos.md#current-measurement-limits)). Host/log-derived measurements, the implemented telemetry and optional LangSmith tracing are the current capabilities; LangSmith may capture sensitive payloads and requires appropriate destination controls. Operational telemetry, durable audit and privileged recovery remain separate systems.
