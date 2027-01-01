# API Reference

Composer's HTTP API surface, grouped by audience. Auto-generated OpenAPI is at `/docs` (Swagger UI) and `/openapi.json` — that's authoritative. This doc is the reading-friendly tour.

## Authentication

Three modes, used by different callers:

| Mode | How | Used by |
|---|---|---|
| **Composer JWT (HS256)** | `Authorization: Bearer <jwt>` | Frontend session calls (after NextAuth signs in through `/auth/login`, standalone mode) |
| **Per-user API key** | `Authorization: Bearer ck_<key>` | External invokes (`POST /api/run/{slug}`) |
| **Dev fallback** | No header | Only when `ENVIRONMENT != production` — server returns user_id `dev` with role `member` |

Admin-only routes additionally require `User.role = 'admin'` on the caller.

## Rate limits

Token bucket per route key + client, stored in Postgres (`rate_limit_buckets`, `src/security/rate_limit_pg.py`) so the limit holds across every Cloud Run instance (ADR-0033). Each limit is a setting with the env-var form `RATE_LIMIT_<NAME>_PER_MINUTE`. Defaults:

| Route | Default limit (setting) | Bucket key |
|---|---|---|
| `POST /auth/login` | 10 / min (`rate_limit_login_per_minute`) | client IP |
| `POST /auth/register` | 5 / min (`rate_limit_register_per_minute`) | client IP |
| `POST /auth/refresh` | 30 / min (`rate_limit_refresh_per_minute`) | client IP |
| `POST /auth/change-password` | 10 / min (`rate_limit_change_password_per_minute`) | client IP |
| `POST /auth/forgot-password` | 5 / min (`rate_limit_forgot_password_per_minute`) | client IP |
| `POST /executions` | 30 / min (`rate_limit_executions_per_minute`) | user_id |
| `POST /executions/{id}/resume` | 60 / min (`rate_limit_resume_per_minute`) | user_id |
| `POST /api/run/{slug}` | 60 / min (`rate_limit_api_run_per_minute`) | API key |
| `POST /builder/{workflow_id}/message` | 20 / min (`rate_limit_builder_per_minute`) | user_id |
| `GET /insights` | 30 / min (`rate_limit_insights_per_minute`) | user_id |
| `GET /documents/*` | 120 / min (`rate_limit_documents_per_minute`) | user_id |
| `POST /expressions/evaluate-transform`, `POST /expressions/evaluate-data-transform` | 30 / min, shared (`rate_limit_expression_test_per_minute`) | user_id |
| `POST /mcp-servers/{id}/test-connection` | 10 / min (`rate_limit_mcp_test_per_minute`) | user_id |
| `GET /users/search` | 30 / min (`rate_limit_users_search_per_minute`) | user_id |
| `POST /uploads/extract-text` | 20 / min | user_id |
| `GET /approvals/email/{token}` | 20 / min (`rate_limit_approval_email_per_minute`) | client IP |
| `POST /cloud-storage/connections/{id}/picker-token` | 10 / min (`rate_limit_picker_token_per_minute`) | user_id |

429s carry a `Retry-After` header (whole seconds, rounded up plus one). If the bucket row is locked for more than 2 s the request is denied with HTTP 429 and `Retry-After: 2`, and no token is consumed.

## Workflows

```
GET    /workflows?mine={true|false}&isTemplate={true|false}&isPublic={true|false}&category=<x>&limit=N&offset=N
GET    /workflows/search?q=<query>&limit=N
GET    /workflows/{id}
POST   /workflows                                       (create)
PUT    /workflows/{id}                                  (update — owner, admin, or an assignee)
DELETE /workflows/{id}                                  (owner only — admins cannot)
PATCH  /workflows/{id}/owner                            (admin — reassign)
PATCH  /workflows/{id}/admin-flags                      (admin — set isPublic / isProduction / externalSlug)
GET    /workflows/{id}/assignments                      list assignees (owner or admin)
POST   /workflows/{id}/assignments/{userId}              grant full read+write access (owner or admin)
DELETE /workflows/{id}/assignments/{userId}              revoke access (owner or admin)
```

`mine=true` always means "scope to the calling user's own workflows" regardless of role — admins asking for `mine=true` don't get the global feed (only `mine=false` or unset triggers admin-sees-all). It also includes workflows the caller is *assigned* to but doesn't own, not just workflows they own.

The `nodes` and `edges` arrays are validated against the discriminated union of node types defined in `src/engine/workflow.py`. Validation errors come back as `422` with FastAPI's standard `{detail: [{loc, msg, type}, ...]}` shape.

**Warn on save, refuse to run.** A conditional node (`if-else`, `while`, `user-approval`, `decision`) with an unconnected required branch still saves. `POST /workflows`, `PUT /workflows/{id}` and `GET /workflows/{id}` return `warnings: [{code: "missing_branch", nodeId, branch, message}]` (empty when complete; list responses omit it). A step that cannot be made to wait correctly for its parallel paths is reported the same way (`nodeId` is that step). `join_mixed_inputs` (its inputs mix parallel and alternative paths in a way that cannot be nested) saves and is refused on run, publish and resume exactly like a missing branch. `join_lane_escapes` (a conditional step inside a parallel path can finish the path before it reaches the waiting step, so that step may not run) is advisory: it never refuses a run. `loop_repeats` (a step fed from a path a loop sends out on every iteration and from another input, which runs once per iteration plus once after the loop; or a single-input End that finishes once per iteration) is advisory too. Any step reached by two or more parallel paths now waits for all of them and runs once (ADR-0040), so `join_collision` no longer exists. Each warning also carries `blocking` (`true` when run, publish, promote, invoke and resume refuse the workflow with 422 until it is fixed, `false` when it is advice only). `{code: "extract_config", nodeId, branch: null, blocking, message}` reports an `extract` step whose output schema is not a valid JSON Schema, whose example text is not JSON, or one of whose known-value field paths has an empty part (`blocking: true`), or whose example does not match the schema (`blocking: false`). On a published workflow the same array also carries `{code: "unknown_variable", nodeId, branch: null, message}` for each `{{variable}}` no Start input or step defines: it saves and runs (the placeholder stays literal text), but publishing it fresh would be refused.

**The run gate (422).** These calls refuse an unrunnable canvas with `422 {detail: "<message(s)>"}` (a plain string, one user-facing sentence per problem), and nothing is created or recorded:

| Call | What is refused |
|---|---|
| `POST /executions` | The run; no execution row exists afterwards. |
| `POST /api/run/{slug}` (external invoke) | The invoke; no execution row exists afterwards. |
| `PUT /workflows/{id}` with `isProduction: true`, and `PATCH /workflows/{id}/admin-flags` (publish / admin promote) | The publish; the workflow keeps its previous state. |
| `POST /executions/{id}/resume` | The decision. It is refused before it is recorded, so the run stays at `waiting_approval` and you can approve again after fixing the workflow. |

The refusals cover a required branch with no outgoing edge (for example a `user-approval` with no `rejected` path), `join_mixed_inputs`, and the structural rules (such as an End with no incoming edge). `join_lane_escapes` is a warning only and is not refused. For the emailed approval link, the `GET /approvals/email/{token}` click changes nothing and only redirects to the confirmation page; the confirming `POST /approvals/email/{token}/confirm` applies the same check and redirects with `status=unrunnable` instead of recording anything. The Drive file-trigger poller skips such a workflow and leaves its files untouched, and the `composer watch` CLI backs off per workflow after a 422 (doubling, capped at 900 seconds). Publishing additionally returns `422` with a structured `detail` (`{message, problems: [{nodeId, field, placeholder}]}`) when a `{{variable}}` is undeclared.

**Edit conflicts (optional precondition).** `PUT /workflows/{id}` and `POST /builder/{id}/message` accept an optional `expectedUpdatedAt`: the `updatedAt` the client last saw (ISO 8601; the value from any workflow response can be echoed back as is). When it is sent and the workflow has changed since, nothing is written and the response is `409`:

```json
{"detail": {"code": "workflow_changed", "message": "workflow changed since you loaded it", "currentUpdatedAt": "2026-11-24T10:05:00.500000Z"}}
```

`currentUpdatedAt` is when the workflow last changed, so a client can say when. The check is atomic with the write (`UPDATE ... WHERE updated_at = :expected`). A workflow deleted in the meantime is still `404`. Without `expectedUpdatedAt` the last save wins, as before, so existing scripts keep working. Other `409`s on this route (an `externalSlug` clash) keep their string `detail`; tell them apart by `detail.code`.

- `updatedAt` is stored to the millisecond (`timestamp(3)`), and the comparison is at that precision. Two saves in the same millisecond share a timestamp, so a precondition cannot tell them apart; in practice a human edit cycle is far slower.
- The builder checks twice: before the model turn (a stale client is refused without spending a turn) and again under the row lock when it saves, because the turn can take a while and someone else may save meanwhile. A successful builder message returns the new `workflow.updatedAt`; send that with the next message.
- The Designer always sends it; on a `409` it offers **Reload** (discard local changes, fetch the latest) or **Overwrite** (resend without `expectedUpdatedAt`).

**Assignment** grants full read+write access (open, edit, run) to the target workflow — there's no view-vs-edit split. It's independent of the single `userId` owner field, which continues to govern `DELETE` and `PATCH .../owner`. Only the owner or an admin can grant/revoke.

## Executions

```
POST /executions                                        body: {workflowId, input, idempotencyKey?: string}
GET  /executions?workflowId=<id>&status=<x>&limit=N&offset=N
GET  /executions/{id}
GET  /executions/{id}/observability                       role-projected lifecycle summary (runner or admin)
GET  /executions/{id}/attempts?limit=N&offset=N            durable attempt history, ordinal ascending (runner or admin)
POST /executions/{id}/resume                            body: {decision: "approved"|"rejected", note?: string}
POST /executions/{id}/cancel
DELETE /executions/{id}
POST /executions/delete-bulk                            body: {executionIds?: string[], allInScope?: boolean}
WS   /executions/{id}/ws                                stream node events
```

`POST /executions` is open to the workflow's owner, an admin, an assignee, and anyone for a public workflow; everyone else gets the same 404 as a missing workflow. It returns the new `executionId` immediately; the run continues in the background. Subscribe to the WebSocket for live updates or poll `GET /executions/{id}` for the final state.

`idempotencyKey` (optional): scoped per workflow and per caller — a repeated call with the same key from the same caller returns the original execution instead of starting a duplicate one. Another user sending the same key on the same workflow is unaffected: they start (and can replay) their own execution, and can't see or collide with anyone else's. A DB-level unique constraint on `(workflow_id, user_id, idempotency_key)` closes concurrent-create races. Maintenance marks expired attempts failed and never automatically replays them; a caller retry with the same key still returns that original execution. Omit it and every call creates a new execution.

`POST /executions/{id}/cancel` — owner or admin; accepts `queued`, `running`, or `waiting_approval`, and returns 409 for a terminal execution or a lost conditional transition. Cancellation is terminal and cooperative: the executor checks stored status before and after each node. A running node, including its internal agent model/tool loop, may finish before cancellation is observed. Already-started external side effects (Jira, email, HTTP) may finish. Completion, failure, or approval-pause writes that lose to cancellation cannot overwrite `canceled` or emit their outcome events/approval emails. Canceling after a committed approval pause remains valid. Cancellation retains the execution, LangGraph checkpoints, pending writes, variables, node results, and event history until the applicable retention policy removes them. Ordinary `POST /executions/{id}/resume` only accepts `waiting_approval` and rejects canceled executions with 409; retained data does not make cancellation resumable.

`DELETE /executions/{id}` and `POST /executions/delete-bulk` reject (409) or skip active (`queued`/`running`/`waiting_approval`) executions. Cancel or wait for a terminal state before explicitly deleting durable data.

Statuses: `queued` / `running` / `waiting_approval` / `completed` / `failed` / `canceled`.

`GET /executions/{id}/observability` and `GET /executions/{id}/attempts` are read-only views of an execution's durable lifecycle. Both are open to the user who ran the execution and to admins; anyone else, including an assignee of the workflow, gets 404, as does a missing execution. `attempts` accepts `limit` (default 50, maximum 100) and `offset`, and returns `historyAvailable`, `total`, `limit`, `offset` and `items`; an execution that has no recorded attempts (for example one that ran before attempt history existed) returns 200 with `historyAvailable: false` and no items. Owners get a safe projection (status, timestamps, attempt count, per-attempt ordinal, timing, result, trigger kind, safe failure guidance, whether an approval was involved). Admins also get `adminDiagnostics` (thread ID, failure code, delivery attempts, lease) and per-attempt lease, failure code and reference IDs. `recoveryState` is `ineligible_canceled`, `assessment_required` (failed) or `not_applicable`; there is no recovery endpoint. Field list and rationale: [signal catalog](telemetry/signal-catalog.md#inventory-and-interpretation).

Each active processing attempt defaults to **29 minutes** (`EXECUTION_MAX_RUNTIME_SECONDS=1740`). The shutdown grace defaults to 30 seconds; the Cloud Tasks dispatch deadline and worker lease both derive from runtime plus grace (1770 seconds by default). An approval resume starts a fresh attempt. These processing limits are independent of the durable thread's lifetime: a workflow may wait months for approval without holding a worker, subject to retention policy and any operator-configured approval expiration.

Failed executions expose `failureCode` alongside `error`:

| Code | Meaning |
|---|---|
| `execution_timeout` | The active attempt exceeded its processing budget. |
| `lease_expired` | A claimed worker's lease expired before the attempt finished. |
| `orphaned_running` | A running attempt has no lease and exceeded its claim grace. |
| `execution_error` | An executor or worker error ended the attempt. |
| `checkpoint_missing` | A resume found no saved state for the run; it was not restarted. |
| `checkpoint_incompatible` | A resume found progress saved by the paused run that the workflow can no longer carry over: the workflow was edited so a waiting step now waits for different paths, or the run was paused before ADR-0040 while a step that now waits for all of its paths was mid-wait (some of its paths had reached it and others had not, or all had but it was still about to run again). The run was not continued. Start a new run. |
| `checkpoint_sync_failed` | Reading the run's saved state failed at the start of a resume; the run was not restarted and its saved state is untouched. (Before phase 7 it also covered copying state forward from the old checkpoint tables.) |

`GET /executions/{id}/observability` and the attempt list turn each code into a `failureGuidance` sentence for the person who ran it. The text is fixed per code; an unknown or missing code gets the generic "This execution failed. Contact an administrator if the problem continues."

| Code | `failureGuidance` |
|---|---|
| `execution_timeout` | The execution timed out. Try again later or contact an administrator. |
| `execution_error` | The execution failed. Contact an administrator if the problem continues. |
| `lease_expired` | Processing stopped after its lease expired. Contact an administrator if the problem continues. |
| `orphaned_running` | Processing stopped unexpectedly. Contact an administrator if the problem continues. |
| `checkpoint_missing` | Execution state is unavailable. Contact an administrator. |
| `checkpoint_sync_failed` | Execution state could not be read. Contact an administrator. |
| `checkpoint_incompatible` | The workflow was changed while this run was paused, so it cannot continue. Start a new run. |

Expired leases become terminal failures. Maintenance never automatically replays the workflow or its external side effects.

The WebSocket emits these event types:

```json
{"type": "node_started",     "executionId": "...", "payload": {"nodeId": "agent-1", "nodeName": "Answer Question", ...}}
{"type": "node_completed",   "executionId": "...", "payload": {"nodeId": "agent-1", "input": ..., "output": ..., "durationMs": 1234}}
{"type": "node_failed",      "executionId": "...", "payload": {"nodeId": "agent-1", "error": "...", "durationMs": 1234}}
{"type": "node_progress",    "executionId": "...", "payload": {"nodeId": "extract-1", "message": "Reading pages 31-33 of 107"}}
{"type": "execution_completed", "executionId": "...", "payload": {"status": "completed", "output": ...}}
```

`durationMs` (P1-5) is computed once, universally, in `wrap_executor_with_events` — the single wrapper every node type flows through — rather than per-executor. The same node also gets `startedAt`/`completedAt`/`durationMs` merged into its `nodeResults[nodeId]` entry in the persisted `WorkflowExecution.nodeResults` column, so timing survives a WebSocket disconnect and is visible on `GET /executions/{id}` after the fact, not just in the live stream.

## Approvals

```
GET  /approvals/email/{token}
POST /approvals/email/{token}/confirm
```

Public, unauthenticated — no `Authorization` header, no Composer account. The signed token in the path *is* the credential. Set when a `user-approval` node has `approverEmail` (and optionally `approverCc`) configured: the moment the workflow pauses at that node, Composer emails the approver two signed one-click links (Approve / Reject).

Behavior: the `GET` (the link in the email) changes nothing, so an email-security scanner that prefetches links cannot decide a run. It verifies the token and that the run is still paused, then redirects (`303`) to `{FRONTEND_URL}/approval-confirm`, or to `{FRONTEND_URL}/approval-result?status=invalid` for a bad, expired or already-used token. The confirm page then calls `POST /approvals/email/{token}/confirm`, which does the work: it verifies the token again, refuses (recording nothing, link still valid) if the workflow was edited while paused into one that cannot run (redirect `status=unrunnable`), atomically transitions the execution out of `waiting_approval` (a stale or already-used token is a no-op), records the `approvals` row, resumes the workflow in the background, and redirects (`303`) to `{FRONTEND_URL}/approval-result?status=approved|rejected|unrunnable|invalid`. Both routes share the `rate_limit_approval_email_per_minute` bucket per client IP. In-app approval via `POST /executions/{id}/resume` continues to work regardless, as a fallback.

Rate-limited (`rate_limit_approval_email_per_minute`, default 20/min/IP) — headroom for a legitimate double-click plus email-security-scanner link prefetching.

The link lifetime and optional approval expiration are independent:

- **`approval_link_ttl_hours`** (default 72h) — how long the emailed link itself stays valid. After it expires, in-app approval still works.
- **`approval_wait_timeout_hours`** (default **0**, disabled) — no automatic approval expiration by default. Operators may opt into a positive deployment-wide timeout, which auto-fails `waiting_approval` executions after that many hours. Waiting holds durable Postgres/checkpoint data and no live compute; it consumes none of an active attempt's processing budget.

## External invoke

```
POST /api/run/{slug}                body: {input, sync?: boolean, timeoutSeconds?: number (max 300), idempotencyKey?: string}
```

`idempotencyKey` behaves exactly as in `POST /executions` above (same replay/race semantics), scoped per resolved workflow and per caller.

Auth: `Authorization: Bearer ck_<api_key>`.

Authz:
- The workflow must have `isProduction=true` and the slug match.
- Public workflows are callable by any valid API key.
- Private workflows are callable only by the owner's API keys (or an admin's).
- All other cases return 404 (not 403, to avoid leaking existence).

**Async (default)** response:
```json
{
  "executionId": "cm...",
  "workflowId": "cm...",
  "status": "running",
  "streamUrl": "ws://composer.example.com/executions/cm.../ws"
}
```

**Sync** (`"sync": true`) response — waits up to `timeoutSeconds` (default 60, max 300) and returns the final state:
```json
{
  "executionId": "cm...",
  "workflowId": "cm...",
  "status": "completed",
  "output": "..."
}
```

Sync mode falls back to the async shape if the run hasn't reached a terminal state by `timeoutSeconds`.

**Input cap**: `max_execution_input_bytes` (default 1 MB). 413s carry the limit.

## API keys (per-user)

```
POST   /api-keys                            body: {label, expiresAt?}      (returns plaintext ONCE)
GET    /api-keys                            list mine
DELETE /api-keys/{id}                       revoke
```

Plaintext keys are shown exactly once on creation. The hash + first-6-char prefix are stored. Lost a key → revoke it and create a new one.

## Uploads

```
POST /uploads/extract-text                  multipart/form-data — field `file`
```

Returns:
```json
{
  "filename": "policy.pdf",
  "content_type": "application/pdf",
  "size_bytes": 187432,
  "text": "..."
}
```

Supported: `.txt`, `.md`, `.markdown`, `.rst`, `.log`, `.pdf`, `.docx`. 10 MB cap. No persistent storage — extraction happens in-memory and bytes are released on return.

## Auth

```
GET  /auth/me                             current user
POST /auth/register                       body: {email, password, displayName?}
POST /auth/login                          body: {email, password}
POST /auth/refresh                        body: {refreshToken}
POST /auth/disconnect                     client-side token drop
POST /auth/change-password                body: {currentPassword?, newPassword}   (session or password_change token)
POST /auth/forgot-password                body: {email}                          (always 204 — no account-enumeration leak)
POST /auth/reset-password                 body: {token, newPassword}             (anonymous — token proves identity)
```

`GET /auth/me` returns the signed-in user (standalone: `id`, `email`, `displayName`, `role`; embedded: `id` and the JWT claims). Every auth route except `/auth/me` is only registered when `COMPOSER_DEPLOYMENT_MODE=standalone`. Embedded mode expects the parent IE app to mint JWTs that Composer validates.

`/auth/forgot-password` and `/auth/reset-password` are the self-service counterpart to the admin-forced reset (`mustChangePassword` + `/auth/change-password`) — both share the same `password_change` JWT (30-minute TTL). `/auth/forgot-password` is rate-limited (`rate_limit_forgot_password_per_minute`, default 5/min/IP) and always returns `204`, whether or not the email matches an account, so the response never leaks account existence. `/auth/reset-password` accepts only a `password_change` token — access and refresh tokens are rejected with `400`.

## Builder (Build with AI)

```
GET  /builder/models                       authenticated user — models the user may pick (admin-curated), plus the default
POST /builder/{workflowId}/message         body: {message, sessionId?, executionId?, model?, expectedUpdatedAt?}
```

Rate-limited per user. Returns `{sessionId, events, reply, workflow, validationErrors}`. An unknown or expired `sessionId` returns a `session_expired` event and no changes. A `model` outside the admin's allowed list is `400`. `expectedUpdatedAt` behaves as described under [Workflows](#workflows) (`409 workflow_changed`).

## Expression tester

```
POST /expressions/evaluate-transform        body: {expression, variables?}
POST /expressions/evaluate-data-transform   body: {operation, collection, expression, itemVar?, initial?, variables?}
```

Backs the "Test" buttons on the `transform` and `data-transform` panels. Authenticated and rate-limited per user. A bad expression is not an HTTP error: the response is `200 {ok: false, error}`.

## Users

```
GET /users/search?q=<query>&limit=N       body: none — any authenticated active user
```

Returns `id`/`email`/`displayName` only, rate-limited (`rate_limit_users_search_per_minute`, default 30/min/user). Lets non-admin workflow owners find people to share a workflow with — the full `/admin/users` listing stays admin-only.

## MCP servers

```
GET    /mcp-servers                       list (own + shared)
POST   /mcp-servers                       register
DELETE /mcp-servers/{id}                  owner-only
PATCH  /mcp-servers/{id}/shared           admin — flip isShared
PATCH  /mcp-servers/{id}/owner            admin — reassign
PATCH  /mcp-servers/{id}/oauth-config      owner — replace encrypted OAuth client configuration
POST   /mcp-servers/{id}/test-connection  health check
POST   /mcp-servers/{id}/oauth/authorize  generate the OAuth authorization URL
POST   /mcp-servers/{id}/oauth/disconnect remove the caller's stored OAuth token
GET    /oauth/callback                    OAuth redirect URI (handled internally)
```

Six critical MCP fixes from OAB's April 2026 debugging session are encoded — RFC 8707 `resource` parameter on every OAuth grant, manual `tools/list` (skipping Anthropic's native MCP connector that 73K-char tool definitions broke), `inputSchema` (camelCase) tolerance, server-side token retrieval (tokens never transit the client), shared-server token fallback, explicit LangSmith config threading. See [`decisions.md`](decisions.md) ADR-0007–ADR-0010 for the full story.

## Cloud storage (Google Drive)

```
GET  /cloud-storage/google-drive/authorize          kick off OAuth flow, returns authorizeUrl
GET  /cloud-storage/google-drive/callback           OAuth redirect URI (handled internally)
GET  /cloud-storage/connections?provider=<x>        list mine
POST /cloud-storage/connections/{id}/picker-token   one-time access token for the Google Picker embed
```

Backs the `file-trigger`/`file-write`/`download-pdf` nodes' Google Drive support. `authorize`/`callback` follow the same Authorization Code pattern as MCP OAuth (`src/integrations/google_drive/oauth.py`, structurally mirroring `src/mcp/oauth.py`), but against a single fixed-provider OAuth app (client id/secret from settings) rather than a per-record `oauthConfig`. Tokens are encrypted at rest (`CloudStorageConnection`) and never returned to the client — `picker-token` hands back a short-lived access token solely for the one call the Google Picker widget itself requires (`setOAuthToken`), refreshing it server-side via `get_valid_drive_access_token` first if needed. Returns 404 for a connection owned by another user (not 403, matching the platform's private-resource convention) and 409 if the stored refresh token has expired, so the frontend can prompt to reconnect.

The actual folder polling is server-side and unauthenticated-by-caller: `POST /internal/poll-file-triggers`, OIDC-authenticated like `/internal/claim-and-run`/`/internal/sweep` (ADR-0033), triggered on a fixed 5-minute cadence by Cloud Scheduler — not part of this API surface, since nothing outside Composer's own infrastructure calls it. See [`architecture.md`](architecture.md) for the poll flow.

## LLM models

```
GET   /llm-models?provider=<x>            authenticated user — enabled models for the agent dropdown
GET   /llm-models/available?provider=<x>&refresh=N    live + DB-fallback list (5-min cache)
GET   /admin/llm-models                   admin — all rows including disabled
POST  /admin/llm-models                   admin — add
PATCH /admin/llm-models/{id}              admin — update label / enabled
POST  /admin/llm-models/{id}/verify       admin — probe + stamp
DELETE /admin/llm-models/{id}             admin — delete
```

Verify probes the actual model with a 1-token completion (or `generateContent` for Google) using the configured API key. Status codes:

- `ok` → stamped, model stays enabled
- `unavailable` → stamped, **enabled flipped to false** (auto-disable)
- `auth_error` / `error` → no stamp change

`GET /llm-models/available` runs the same per-model probe across all 4 providers before returning so the dropdown only shows what the key can actually invoke.

## Admin (other)

```
GET    /admin/llm-keys                                  list (provider + prefix only)
PUT    /admin/llm-keys/{provider}                       upsert encrypted key
POST   /admin/llm-keys/{provider}/test-connection       provider auth check
DELETE /admin/llm-keys/{provider}                       delete

GET    /admin/users
POST   /admin/users/{id}/role                           body: {role}
DELETE /admin/users/{id}                                deactivate (soft; workflows and executions stay)
POST   /admin/users/{id}/reactivate                     undo a deactivation
POST   /admin/users/{id}/reset-password                 temporary password, returned once; forces a change at next login
POST   /admin/users/{id}/api-keys/{keyId}/revoke        revoke one of the user's API keys (204)

GET    /admin/builder-models                            Build-with-AI default + allowed models
PUT    /admin/builder-models                            body: {defaultModel, allowedModels}

GET    /admin/deployment-settings
GET    /admin/deployment-settings/{key}
PUT    /admin/deployment-settings/{key}                 body: {value}

GET    /admin/tools                                     built-in + MCP tool catalog
POST   /admin/tools/{id}/test-connection                tool provider check
```

Not part of the public surface: `POST /internal/claim-and-run`, `/internal/sweep` and `/internal/poll-file-triggers` (OIDC-authenticated, called only by Cloud Tasks and Cloud Scheduler), and `DELETE /internal/test-users/me`, a self-service cleanup for e2e accounts that is registered only when `ENVIRONMENT != production`.

## Documents

The in-app documentation (ADR-0041). Every route needs a signed-in user of any role (`Authorization: Bearer`), is rate limited at 120 / min per user (see [Rate limits](#rate-limits)), and answers `404 {"detail": "Document not found."}` for anything it does not serve. Pages and assets come only from the pages listed in `docs/manifest.json`; no path is built from request input. Response fields are camelCase.

| Route | Returns |
|---|---|
| `GET /documents` | Navigation: `{sections: [{id, title, pages: [{slug, title, updated}]}]}`. `updated` is the page's last commit date (ISO, or null when `docs/.dates.json` is missing). |
| `GET /documents/page/{slug}` | One page: `{slug, title, sectionId, sectionTitle, markdown, headings: [{level, text, id}], prev, next, updated}`, where `prev` and `next` are `{slug, title}` or null. |
| `GET /documents/search-index` | A JSON array of `{slug, title, section, headings, text}`, one per manifest page plus one per step type (slug `flows/steps/<type>`). It carries a strong `ETag` and `Cache-Control: private, max-age=300`; send `If-None-Match` (a list and `W/` prefixes are accepted, `*` matches) to get `304` with no body. |
| `GET /documents/assets/{path}` | An image referenced by a listed page. Sent with `X-Content-Type-Options: nosniff` and `Cache-Control: private, max-age=3600`; SVGs also carry `Content-Security-Policy: sandbox; default-src 'none'; style-src 'unsafe-inline'` so scripts in them never run. |
| `GET /documents/steps` | `[{type, label, category, purpose}]` for every step type (the generated step reference index). |
| `GET /documents/steps/{type}` | `{type, label, category, purpose, credentials, fields: [{name, type, required, default, description, secret}], notes}`. 404 for an unknown type. |
| `GET /documents/workflows?limit=&offset=` | `{total, items: [{id, name, description, status, updatedAt}]}`, `limit` 1-100 (default 50). The workflows the caller owns or is assigned; admins see all. |
| `GET /documents/workflows/{id}` | A generated page for one workflow (steps in order, inputs, warnings, graph). Visibility follows `GET /workflows/{id}`, so a workflow the caller cannot read is 404 and a public one is readable. Secret values are masked. `canEdit` is true when the caller may edit the workflow, by the same rule as `PUT /workflows/{id}` (its owner, a user it is assigned to, or an admin); a viewer of a public workflow gets false. The page shows "Open in Designer" only when it is true. |

## Insights

```
GET /insights?range=7d&mine=false
```

Run, failure, speed and LLM-token aggregates for the Insights page. Computed live from Postgres on every call.

**Auth.** Any signed-in user, with a JWT. `ck_` API keys are rejected. Rate-limited to 30 per minute per user (`rate_limit_insights_per_minute`).

**Parameters.**

| Name | Values | Default | Meaning |
|---|---|---|---|
| `range` | `24h`, `7d`, `30d`, `90d` | `7d` | Look-back window ending now |
| `mine` | `true`, `false` | `false` | Admins only: restrict to workflows they own. Ignored for everyone else |

**Scope** is decided on the server and echoed in `scope`. An admin gets every workflow (`"all"`), or their own with `mine=true` (`"mine"`). Everyone else always gets the workflows they own (`"mine"`). A run another user made on a workflow you own is counted, but its `executionId` and `error` are `null` and `viewable` is `false`. Only the runner and admins see a run's id and error text.

**Response** (camelCase):

| Field | Contents |
|---|---|
| `range`, `generatedAt`, `scope` | The range used, when it was computed, and `all` or `mine` |
| `headline` | `runs`, `completed`, `failed`, `successRate` (completed / (completed + failed); canceled runs excluded; `null` with no finished runs), `medianRunSeconds`, `inputTokens`, `outputTokens` |
| `volume[]` | One entry per UTC day: `day`, `completed`, `failed`, `canceled`, `waiting`, `inProgress` |
| `failures.byCode[]` | `failureCode`, `count`, `guidance`, `workflows[]` (`id`, `name`) |
| `failures.recent[]` | Latest 10 failed runs: `executionId`, `workflow`, `failedAt`, `failureCode`, `viewable`, `error` |
| `speed.workflows[]` | Up to 20 workflows by median run time: `workflow`, `runs`, `medianSeconds`, `maxSeconds` |
| `speed.slowestSteps[]` | Up to 10 steps: `workflow`, `nodeId`, `nodeLabel`, `runs`, `medianMs`, `maxMs`. Sampled over the 2,000 most recent runs in range |
| `speed.approvalWait` | `decisions`, `medianSeconds`, `maxSeconds`, measured from `execution_attempts` (resume attempts that carry an approval) |
| `tokens.byDay[]` | `day`, `model`, `inputTokens`, `outputTokens` |
| `tokens.byWorkflow[]` | `workflow`, `model`, `calls`, `inputTokens`, `outputTokens` |

Token counts come from `llm_usage` and begin when the feature shipped; earlier runs have none. The table holds counts, provider and model only.

**Errors.** `401` not signed in (or an API key); `422` `range` is not one of the four values; `429` rate limit exceeded; `500` a database error (each statement runs under a 10 second timeout); `503` with `Insights took too long; try a shorter range` when the request exceeds its 15 second deadline, or with `Insights is busy; try again in a moment` and `Retry-After: 5` when two Insights requests are already running in that server process (requests are refused, never queued).

## Health

```
GET /health    →    {"status": "ok", "service": "composer", "version": "...", "environment": "..."}
GET /ready     →    {"status": "ready", "components": {"database": "ready", "schema": "current", "runtime": "ready"}}
```

`/health` is process liveness and returns 200 while the process responds. `/ready` checks the SQLAlchemy database and Alembic head with a one-second timeout, plus runtime initialization and draining state. Database or schema failures return 503. The readiness response contains only bounded component classifications.

## Error shapes

FastAPI HTTPException:
```json
{"detail": "uploaded file is empty"}
```

Pydantic validation (422):
```json
{"detail": [{"loc": ["body", "name"], "msg": "field required", "type": "value_error.missing"}]}
```

Composer's Python errors (`VectorDbNodeError`, `IfElseNodeError`, etc.) surface in the WebSocket as `node_failed` payloads with `error: "<ClassName>: <message>"`. The execution row's `error` column carries the same string.
