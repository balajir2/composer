# Telemetry signal catalog

This is the binding **contract** for vendor-neutral telemetry, not an inventory of emitted instruments; see "Implementation status" below for what the code emits today. The canonical names, types, units and attribute sets come from the [roadmap](../superpowers/plans/2026-11-20-telemetry-roadmap.md). Every metric below is owned by execution operations, uses the operational retention class (finite retention, deployment policy to be set before export), and has the bounded-metadata redaction classification. Never export a value until it has been mapped to the listed vocabulary; map unknown values to `other` where present. A missing failure code maps to `none`. `model_family` is deliberately restricted to `other` until a reviewed finite mapping exists; never emit raw model names. Controlled vocabularies include contract-level aggregation values and do not create runtime execution states.

## Machine-readable contract

```json
{
  "vocabularies": {
    "trigger_kind": [
      "run",
      "resume",
      "other"
    ],
    "environment": [
      "development",
      "test",
      "production",
      "other"
    ],
    "status": [
      "queued",
      "running",
      "waiting_approval",
      "completed",
      "failed",
      "canceled",
      "other"
    ],
    "failure_code": [
      "execution_error",
      "execution_timeout",
      "orphaned_running",
      "lease_expired",
      "checkpoint_missing",
      "checkpoint_sync_failed",
      "checkpoint_incompatible",
      "none",
      "other"
    ],
    "result": [
      "success",
      "failure",
      "scanned",
      "marked_failed",
      "errored",
      "deleted",
      "timeout",
      "rate_limited",
      "authentication_error",
      "provider_error",
      "cancellation",
      "other"
    ],
    "node_type": [
      "start",
      "end",
      "note",
      "file-trigger",
      "file-write",
      "agent",
      "mcp",
      "http",
      "extract",
      "transform",
      "data-transform",
      "set-state",
      "if-else",
      "decision",
      "while",
      "user-approval",
      "guardrails",
      "vector-db",
      "gamma-ai",
      "email",
      "arcade",
      "join-chunks",
      "jira",
      "confluence",
      "download-pdf",
      "join",
      "other"
    ],
    "provider": [
      "anthropic",
      "openai",
      "google",
      "groq",
      "deepseek",
      "qwen",
      "langsmith",
      "tavily",
      "firecrawl",
      "serper",
      "browserless",
      "gamma",
      "resend",
      "typesafe",
      "other"
    ],
    "operation": [
      "invoke",
      "tool",
      "other"
    ],
    "decision": [
      "approve",
      "reject",
      "other"
    ],
    "expired": [
      "true",
      "false"
    ],
    "eligibility_reason": [
      "eligible",
      "other"
    ],
    "model_family": [
      "other"
    ],
    "token_type": [
      "input",
      "output",
      "cached",
      "other"
    ],
    "cost_source": [
      "provider",
      "estimated",
      "other"
    ],
    "component": [
      "orphaned_running",
      "leases_expired",
      "approvals_expired",
      "events_deleted",
      "other"
    ]
  },
  "metrics": [
    {
      "name": "composer.execution.started",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{execution}",
      "attributes": [
        "trigger_kind",
        "environment"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.terminal",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{execution}",
      "attributes": [
        "status",
        "failure_code",
        "trigger_kind"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.attempt.duration",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "s",
      "attributes": [
        "result",
        "failure_code"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.queue_wait",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "s",
      "attributes": [
        "trigger_kind",
        "result"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.node.duration",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "s",
      "attributes": [
        "node_type",
        "result"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.approval_wait",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "s",
      "attributes": [
        "decision",
        "expired"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.lease_expired",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{attempt}",
      "attributes": [
        "failure_code"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.orphaned",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{attempt}",
      "attributes": [
        "failure_code"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.execution.recovery",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{attempt}",
      "attributes": [
        "result",
        "eligibility_reason"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.provider.request.duration",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "s",
      "attributes": [
        "provider",
        "operation",
        "result"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.provider.request",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{request}",
      "attributes": [
        "provider",
        "operation",
        "result"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.websocket.connection.duration",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "s",
      "attributes": [],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.websocket.reconnect",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{connection}",
      "attributes": [],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.websocket.replay.count",
      "owner": "execution-operations",
      "type": "Histogram",
      "unit": "{event}",
      "attributes": [],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.websocket.send.failure",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{failure}",
      "attributes": [],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.llm.tokens",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{token}",
      "attributes": [
        "provider",
        "model_family",
        "token_type"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.llm.cost",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "USD",
      "attributes": [
        "provider",
        "model_family",
        "cost_source"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    },
    {
      "name": "composer.maintenance.sweep",
      "owner": "execution-operations",
      "type": "Counter",
      "unit": "{item}",
      "attributes": [
        "component",
        "result"
      ],
      "retention": "operational",
      "redaction": "bounded-metadata"
    }
  ]
}
```

> In-app Insights (`/admin/insights`, `/designer/insights`, ADR-0038) is a separate, Postgres-backed view of runs and LLM token counts. It does not use OpenTelemetry and works with telemetry disabled.

## Implementation status

Verified against `src/telemetry/` and its call sites (2026-11-28). Telemetry export is opt-in (`TELEMETRY_ENABLED=false` by default) and uses OTLP over HTTP to `OTEL_EXPORTER_OTLP_ENDPOINT`; `src/telemetry/attributes.py` enforces the vocabularies and attribute sets above (unknown attributes are dropped, unknown values map to `other`, a missing `failure_code` maps to `none`). Export is refused (fails closed) when OTLP header settings are present, and in production unless the endpoint is `https` or loopback.

| Signal | State |
|---|---|
| `composer.provider.request`, `composer.provider.request.duration` | Emitted: around agent LLM calls, agent tool calls and MCP client requests (`src/executors/agent.py`, `src/mcp/client.py`). MCP calls use provider `other`. |
| `composer.websocket.connection.duration`, `composer.websocket.reconnect`, `composer.websocket.replay.count`, `composer.websocket.send.failure` | Emitted from `src/api/events_ws.py`. |
| `composer.execution.started`, `.terminal`, `.attempt.duration`, `.queue_wait`, `.node.duration`, `.approval_wait`, `.lease_expired`, `.orphaned`, `.recovery`; `composer.llm.tokens`, `composer.llm.cost`; `composer.maintenance.sweep` | Contract only: defined and validated in `src/telemetry/attributes.py` but not yet emitted by application code. |
| Spans | One server span per HTTP request except `/health` (tracer `composer.http`, name `METHOD route`, attributes `request_id`, `http.request.method`, `http.route`, `http.response.status_code`, `error.type` of `cancelled` or `internal_error`). W3C `traceparent`/`tracestate` is injected into Cloud Tasks headers (`src/execution/cloud_tasks.py`) and extracted in `POST /internal/claim-and-run`. The other target spans are not yet instrumented. |
| Logs | JSON formatter (`src/telemetry/logging.py`) with approved operational events, bounded integer fields and the safe exception fields below. |

## Inventory and interpretation

- Execution statuses are `queued`, `running`, `waiting_approval`, `completed`, `failed`, `canceled`; the first three are active, the latter three terminal. Cancellation is terminal, never a recovery or replay signal. Sources: `src/api/execution_status.py`, `src/api/run.py`.
- Concrete persisted failure codes: `execution_error`, `execution_timeout`, `orphaned_running`, `lease_expired`, `checkpoint_missing`, `checkpoint_sync_failed`, and `checkpoint_incompatible` (`src/engine/langgraph_executor.py`, `src/api/internal.py`, `src/maintenance/execution_sweeper.py`). A missing checkpoint fails a resume instead of restarting it. `checkpoint_sync_failed` means the saved state could not be read at the start of a resume (the name is kept from an earlier design, and stored rows and dashboards use it); the graph never ran and the saved state is intact. `checkpoint_incompatible` means the workflow was edited while the run was paused and its Join inputs no longer fit the saved progress, so the run cannot resume. Some failures, including enqueue and approval expiry, have no failure code; use `none`.
- There is no persisted trigger-kind enum. Worker delivery kinds are `run` and `resume` (`src/api/internal.py`); `trigger_kind` uses these bounded values as a delivery classification, not an invented execution status or initiator identity.
- Processing attempts are persisted in `execution_attempts`. A real claim creates an opaque `attempt_id`; the first real post-migration claim receives ordinal 1. `AttemptResult` (`running`, `paused`, `completed`, `failed`, `canceled`) is durable history and is separate from the aggregation `result` vocabulary above. A paused attempt is immutable if the execution is canceled later or its approval expires. Legacy executions with no attempt rows have unavailable history; `delivery_attempts` and summary timestamps do not manufacture attempt records. Recovery attempts and transitions are deferred to Task 7.2.
- Execution observability views (read-only, Phase 5.2/5.3; `src/api/execution_observability.py`): `GET /executions/{id}/observability` and `GET /executions/{id}/attempts` (default `limit=50`, maximum `100`, ordinal ascending). Access is the execution's runner or an administrator; a missing or unauthorized execution is `404`, including for a workflow assignee who did not run it. Owners see lifecycle status, timestamps, attempt count and per-attempt ordinal, timing, result, trigger kind, a fixed safe `failureGuidance` message per controlled failure code (generic for unknown or absent codes) and `hasApproval` as a boolean. Administrators additionally see `adminDiagnostics` (thread ID, structured failure code, delivery attempts, lease owner and expiry) and, per attempt, lease, failure code, recovery-source attempt ID, approval ID, actor user ID and reason reference. Neither role receives checkpoint data, payloads or raw error text, and the repository records are never serialized directly. `recoveryState` is `ineligible_canceled` for canceled executions, `assessment_required` for failed ones and `not_applicable` otherwise; Phase 5 adds no recovery action. An existing execution with no attempt rows returns `historyAvailable=false` with an empty page, which is different from a missing execution. These endpoints expose no metrics and no new telemetry instruments.
- Attempt history under rollback: an image that predates `0005_execution_attempts` ends executions without closing their attempts. `POST /internal/sweep` therefore closes any open attempt whose execution is already terminal, with `failure_code = closed_by_reconciliation` (not a runtime failure code and never emitted as one; it marks repaired history). See "Rolling back across the execution-attempts migration" in `docs/operations/production-deployment.md`. A resume claim without a decision fails the execution at once with `execution_error` before its 422.
- Node types are the `NODE_CLASSES` keys in `src/builder/builder_tools.py`. The provider list includes the six LLM dispatch providers in `src/llm/providers.py` and the additional managed key providers in `src/api/admin_llm_keys.py`; `other` covers any other tool provider.
- Maintenance components correspond to `/internal/sweep` response fields. Sweep results include `scanned`, `marked_failed`, `errored`, and event `deleted`; races can be scanned without being marked failed. A null component denotes failure, not zero. `success` and `failure` are aggregation outcomes, not stored states.
- `operation`, `result`, `decision`, `expired`, `eligibility_reason`, `token_type`, `cost_source`, and `environment` are finite telemetry vocabularies. Provider outcomes include bounded timeout, rate-limit, authentication, provider-error and cancellation categories. Recovery is a future capability; `eligible` is a telemetry classification, not an existing recovery state. New categories require contract review.

## Operational log events

Besides the exception fields below, JSON log lines carry `level`, `logger`, correlation IDs (`request_id`, `trace_id`, `span_id`, and `execution_id`, `attempt_id`, `node_id` when bound) and, for approved events only, an `event` name with bounded integer fields (0 to 1,000,000,000; anything else is dropped). Approved events (`src/telemetry/logging.py`): `startup`, `shutdown`, `config.cors_empty`, `http.access` (fields `method`, `status_code`), and the sweeper events `sweeper.started`, `sweeper.disabled`, `sweeper.orphaned`, `sweeper.approvals`, `sweeper.leases`, `sweeper.events_deleted`, `sweeper.error`. Log messages and their arguments are never emitted.

## Log exception fields

A log record that carries `exc_info` (for example `logger.exception(...)` or uvicorn's 500 handler on `uvicorn.error`) adds up to four fields to its JSON line, for every logger. The log message and its arguments are still never emitted.

| Field | Content |
|---|---|
| `exception.type` | The exception class as `module.QualName`, for example `src.engine.graph_builder.WorkflowValidationError` or `httpx.ReadTimeout`. |
| `exception.chain` | Class names of the `__cause__` / `__context__` chain, outermost cause first and innermost last, at most 5. Omitted when there is no chain. |
| `exception.frames` | Up to the 15 innermost traceback frames, outermost first, each `"<module>:<function>:<lineno>"`, for example `src.builder.builder_agent:run_builder_turn:241` or `langchain_core.runnables.base:ainvoke:3012`. |
| `exception.root_frames` | Up to the 10 innermost traceback frames of the innermost exception in the `__cause__` / `__context__` chain (the root cause), same format as `exception.frames`. Omitted when the chain is empty, since the root is then the exception itself. It keeps the origin visible when the outer exception is a wrapper such as `raise HTTPException(...) from exc`. |

Privacy rationale: these are class names and code locations only. The exception message (`str(exc)`), source lines, local variables, argument values and file paths are never emitted, because a message can carry user data, secrets or workflow content, and a path can carry a username or deployment layout. Frames use the module's dotted name (or the file's module name with directories, drive and `site-packages` prefix removed when the module name is unavailable). The line still passes through `redact(...)` and the 4096-byte cap; if the cap would truncate, outer `exception.frames` are dropped first so the innermost survive, then `exception.root_frames`, then chain entries (innermost last). Sources: `src/telemetry/logging.py`, tests in `tests/unit/telemetry/test_logging.py`.

## Span names and correlation

Target spans (only the HTTP server span exists today): `composer.execution.enqueue`, `composer.execution.claim`, `composer.execution.attempt`, `composer.checkpoint.load`, `composer.node.execute`, `composer.provider.call`, `composer.tool.call`, `composer.checkpoint.save`, and `composer.event.persist`, under the HTTP request. Cloud Tasks breaks synchronous parentage: propagate W3C context in task headers and link delayed/retried deliveries by opaque execution/attempt correlation. `request_id`, `workflow_id`, `execution_id`, `thread_id`, `attempt_id`, and `node_id` may appear in access-controlled traces and logs, never metrics. The claim path creates and binds `attempt_id`. Only the HTTP server span and Cloud Tasks context propagation exist today (see Implementation status); the other spans remain future work. Apply the [privacy contract](privacy-and-cardinality.md) before export.

## Baseline query definitions

### Current sources

These PostgreSQL definitions use `workflow_executions` as defined by the `WorkflowExecution` model in `src/db/models/executions.py`. Bind `:start` and `:end` to UTC timestamps and use the same half-open reporting window for comparisons. Execute in an authorized environment; save query definitions only, never customer results. The source is current database state, not an immutable event ledger: deleted executions disappear and historical values can change. Results are aggregate only.

| Question | Current-source definition |
|---|---|
| Execution count | `SELECT count(*) FROM workflow_executions WHERE started_at >= :start AND started_at < :end` (creations in window). |
| Failure count | `SELECT count(*) FROM workflow_executions WHERE status = 'failed' AND completed_at >= :start AND completed_at < :end` (terminal failures in window, including failures without a failure code). |
| p50 duration | `SELECT percentile_cont(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (completed_at - started_at))) FROM workflow_executions WHERE completed_at >= :start AND completed_at < :end AND completed_at >= started_at` (seconds). |
| p95 duration | `SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (completed_at - started_at))) FROM workflow_executions WHERE completed_at >= :start AND completed_at < :end AND completed_at >= started_at` (seconds). |
| Lease expiry | `SELECT count(*) FROM workflow_executions WHERE failure_code = 'lease_expired' AND completed_at >= :start AND completed_at < :end` (successful terminal lease-expiry writes). Alternatively sum the `F failed` count from expired-lease sweep logs or `leases_expired` from `/internal/sweep` responses; do not combine sources or treat a null component as zero. |
| Provider failure rate | Unavailable from current application DB/logs: neither all provider requests nor their outcomes are consistently counted, so there is no reliable numerator and denominator. Optional LangSmith may offer a partial provider-specific view if enabled, but cannot establish the application-wide rate. Do not substitute execution failures for provider failures. |

The duration queries measure elapsed execution wall time from row creation to terminal completion, including queue and approval waits. They include completed, failed and canceled rows with completion timestamps; they do not measure individual attempts. Percentiles are null when no qualifying rows exist. Counts for lease expiry may miss deleted rows; log coverage and retention also limit log-based counts.

### Target PromQL

These PromQL templates describe future OTLP-to-Prometheus translation (dots become underscores, counters gain `_total`, histogram buckets gain `_bucket`); the OTLP exporter exists but is off by default, only part of the metric set is emitted (see Implementation status), and no Prometheus backend is provisioned by this repository. Record definitions only, never customer results. Use a 5-minute window and aggregate away labels:

| Question | Query |
|---|---|
| Execution count | `sum(increase(composer_execution_started_total[5m]))` |
| Failure count | `sum(increase(composer_execution_terminal_total{status="failed"}[5m]))` |
| p50 attempt duration | `histogram_quantile(0.50, sum by (le) (rate(composer_execution_attempt_duration_seconds_bucket[5m])))` |
| p95 attempt duration | `histogram_quantile(0.95, sum by (le) (rate(composer_execution_attempt_duration_seconds_bucket[5m])))` |
| Lease expiry | `sum(increase(composer_execution_lease_expired_total[5m]))` |
| Provider failure rate | `sum by (provider) (rate(composer_provider_request_total{result="failure"}[5m])) / sum by (provider) (rate(composer_provider_request_total[5m]))` |

For provider rate, a zero denominator means no data, not zero failures. Verify actual exporter name/unit translation before deployment.
