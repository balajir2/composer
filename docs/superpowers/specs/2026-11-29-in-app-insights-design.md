# In-app Insights — design

**Date:** 2026-11-29
**Status:** Shipped in PR #59 (merged `455b9d6`, deployed to production 2026-11-30).
> **Note 2026-11-30:** the OpenTelemetry path mentioned below was removed; see ADR-0039.

**Decision record:** ADR-0038 (written with the implementation).

## Problem

Operators and designers want to see how workflows are doing (volume, failures, speed, LLM usage) without leaving Composer. Composer's OpenTelemetry export sends data to Google Cloud. It is off in production, needs a collector sidecar, samples 10% of traces, and today emits only provider and WebSocket metrics. Most of what people want to know is already in Postgres, because Composer stores it to run workflows. LLM token usage is the exception: it is not stored anywhere.

## Goals

- A page inside Composer that answers four questions for a chosen time range:
  1. How many runs, and how many succeeded?
  2. What failed, and why?
  3. How fast are workflows, steps and approvals?
  4. How many LLM tokens are used, by which models and workflows?
- Admins see everything. Designers see workflows they own, including runs other people made on them.
- Exact, current numbers from Postgres. No telemetry pipeline, no new infrastructure.

## Non-goals (v1)

- Money or cost figures. Tokens only, so there are no price tables.
- AI Builder token usage. Builder chats are not workflow runs; `build_chat_model` calls without a current execution write nothing.
- Backfilling tokens for runs made before this ships.
- Infrastructure metrics (HTTP latency, traces). Those remain the optional OpenTelemetry path.
- Pre-aggregated rollups. They can sit behind the same API later if volume needs them.
- Widening run access. Opening a run stays limited to its runner or an admin.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Audience | Admins (everything, optional "only mine") + designers (workflows they own) | Designers need to see how their workflows behave for assignees |
| Data approach | Live SQL aggregates + a new `llm_usage` table | Exact and current; one table with one job; API unchanged if rollups are ever added |
| Cost | Tokens only | Owner decision; avoids stale or contract-specific prices |
| Layout | One scrolling page: headline cards, then Volume, Failures, Speed, LLM tokens | Few sections; failures visible without a click |
| Charts | Small SVG/CSS `BarChart` component, no charting library | Two simple chart types; a new dependency needs approval and adds weight |
| Time ranges | 24h / 7d / 30d / 90d, default 7d, kept in the URL | Covers daily and quarterly views; shareable |

## Architecture

### 1. `llm_usage` table (Alembic revision `0007_llm_usage`)

| Column | Type | Notes |
|---|---|---|
| `id` | text | primary key; `id_column()` default (UUIDv7, like every new row) |
| `execution_id` | text, not null | FK → `workflow_executions.id`, `ON DELETE CASCADE` |
| `workflow_id` | text, not null | Copied from the execution at insert, so aggregates don't need a join. FK → `workflows.id`, `ON DELETE CASCADE` |
| `node_id` | text, null | Node that made the call; null if the call ran outside a node wrapper |
| `provider` | text, not null | e.g. `anthropic`, `openai` |
| `model` | text, not null | Model id as configured |
| `input_tokens` | integer, not null | |
| `output_tokens` | integer, not null | |
| `created_at` | `timestamp(3)` without time zone (UTC, like every timestamp column), not null, default `CURRENT_TIMESTAMP` | |

- **Indexes:** `(created_at)`, `(workflow_id, created_at)`, and `(execution_id)`. The last one keeps `ON DELETE CASCADE` from a deleted run (or a bulk delete of finished runs) from scanning the whole table.
- **Indexes added on `workflow_executions` in the same revision:** `(started_at)` and `(workflow_id, started_at)`. Today it has only `workflow_id`, `user_id`, `thread_id`, the idempotency key and the pending-approval partial index.
- **Content rule:** no prompt or response text, only counts, model and provider.
- **Downgrade:** refuses while `llm_usage` holds any row, following revision `0005`'s precedent, because token counts are stored nowhere else and can't be rebuilt. To downgrade, export the rows, `TRUNCATE llm_usage`, then downgrade. On an empty table it drops the table and the two new run indexes.

### 2. Token capture

- **Handler:** a LangChain async callback handler, `src/insights/usage_callback.py` (`UsageRecorder`). It is attached in `src/llm/providers.py::build_chat_model`, so it covers every workflow LLM node at once: agent, extract, guardrails, decision/judgment, MCP and Jira. No executor changes.
- **On each model response (`on_llm_end`),** it reads `usage_metadata` (`input_tokens`, `output_tokens`) from the generations.
  - If the provider returns no usage, it writes no row.
  - If there is no current execution id (`src/engine/context.py::get_current_execution_id()`), it writes nothing. This covers the AI Builder and admin model tests.
- **Node id:** a new `ContextVar` `_current_node_id` in `src/engine/context.py`, set and reset by the existing per-node wrapper in `src/engine/events_wrapper.py` (`wrap_executor_with_events`).
- **Write:** in its own short transaction from `get_current_sessionmaker()`. `workflow_id` is taken with `INSERT … SELECT workflow_id FROM workflow_executions WHERE id = :execution_id`.
- **Failure handling:** the handler never raises into the run. Any exception is caught and logged once with the safe fields (`exception.type`, no message), and the run continues.
- **Streaming and multiple generations:** one row per model response. Token counts are summed over its generations.

### 3. Query module `src/insights/`

Pure async functions over an `AsyncSession`. Each takes `scope: InsightsScope`, `since: datetime` and `until: datetime`.

- **`InsightsScope`** is a frozen dataclass with `owner_id`, `viewer_id` and `viewer_is_admin`. `owner_id=None` means every workflow; otherwise every query filters with `workflows.user_id = :owner_id`, joined through `workflow_id`. `__post_init__` refuses the everything scope (`owner_id=None`) for a non-admin viewer. It is the only authorization input, and every query applies it the same way.
- **Functions:**
  - `headline(...)` returns the run count, success rate, median run seconds, and input and output tokens.
  - `volume_by_day(...)` returns, per UTC day, counts by status: `completed`, `failed`, `canceled`, `waiting_approval`, and `running` + `queued` together. Canceled runs count toward `runs` but not toward the success rate; a cancel isn't a failure.
  - `failures(...)` returns two things:
    - per `failure_code`: count, guidance text from `src/api/execution_observability.py`, and the workflows affected;
    - the 10 most recent failed runs. Each has `execution_id`, workflow, time, code, and `viewable: bool`. `error` text is included only when it is viewable.
  - `speed(...)` returns three things:
    - per workflow: runs, median and max duration, over finished runs only;
    - the top 10 steps by median `node_results[*].durationMs`, each with workflow, node label, median and max. They are measured over the **2,000 most recent runs** in scope and range: each step record also holds that step's full input and output, so reading every run in a 90-day window would load every prompt and response. The page says the figure is sampled;
    - approval wait (median and max), one sample per decided pause. Each sample is `approvals.created_at` minus the `ended_at` of the attempt that paused. That attempt is the one in `execution_attempts` with `result = 'paused'` and `ordinal` one below the resume attempt whose `approval_id` is the decision. This handles several approvals in one run. The run's `_pending_approval_since` variable can't be used, because it keeps only the latest pause and the run's final variables can overwrite it. Attempt history starts with revision `0005` (2026-11-27), so earlier pauses are not counted, and the page says so.
  - `tokens(...)` returns tokens per UTC day by model, and per workflow and model.
- **Definitions:**
  - *Success rate* = completed ÷ (completed + failed); `null` when both are 0.
  - *Run duration* = `completed_at − started_at`, over completed and failed runs only.
  - Runs are placed in the range by `started_at`, and days are UTC.
- **Viewable rule:** a run is viewable when the caller is an admin or the run's `user_id` is the caller. This matches `GET /executions/{id}`.

### 4. API

`GET /insights?range=24h|7d|30d|90d&mine=true|false`, in a new router `src/api/insights.py`.

- **Auth:** any signed-in user.
  - Scope is decided on the server: an admin gets `Everything`, or `OwnedBy(self)` when `mine=true`. Everyone else always gets `OwnedBy(self)`, and `mine` is ignored for them.
  - Run links and error text follow the viewable rule above.
- **Response:** one JSON document with `range`, `generatedAt`, `scope` (`"all"` or `"mine"`), `headline`, `volume`, `failures`, `speed` and `tokens`. Fields are camelCase like the rest of the API.
- **Validation:** an invalid `range` gets a 422.
- **Rate limit:** `rate_limit_insights_per_minute`, default 30, per user. It is a new setting, so it gets a row in `docs/operations/configuration-reference.md` (the configuration test enforces this).

### 5. Frontend

- **Routes:** `/admin/insights` (admin, with an "Only my workflows" toggle) and `/designer/insights` (own workflows). Both render one `InsightsPage` component with a `scope` prop. Nav items are added in `frontend/components/composer/role-nav.tsx`: "Insights" under Admin and under Designer.
- **Page order:**
  1. Header: range picker in the URL (`?range=7d`).
  2. Headline cards: runs, success rate ("—" when null), median run time, tokens in and out.
  3. Volume: daily bars, stacked by status.
  4. Failures:
     - a table of failure codes with count, meaning and workflows;
     - the 10 most recent failed runs. A run you can view links to its run page; any other run shows "run by another user" with no link and no error text.
  5. Speed: a per-workflow table, the 10 slowest steps, and approval wait.
  6. LLM tokens: daily bars stacked by model, and a table per workflow and model, with the note "Token counts start on <ship date>; earlier runs show none."
- **Components:**
  - `BarChart` (stacked bars, SVG, accessible labels, theme colours, works in dark mode);
  - a section component per area;
  - data from one TanStack Query call (`getInsights`) in the generated API client.
- **States:**
  - Loading shows skeletons.
  - An empty range shows "No runs in this period".
  - A failed request shows an error card with Retry, matching the admin dashboard.

## Error handling

- **Token capture never fails a run.** Its own transaction, catch-all, and safe logging.
- **Empty ranges** return zeros and empty lists, never divide by zero.
- **Deleting a workflow or run** removes its `llm_usage` rows through the cascade.
- **A broken query** returns a 500 from `/insights` only. Runs are unaffected, and the page shows the error card.

## Performance

- Every query is limited by a range of at most 90 days and uses the indexes above.
- The slowest-steps query unnests `node_results` for at most the 2,000 most recent runs in range, and ranks in SQL (`LIMIT 10`).
- `build_insights` sets `SET LOCAL statement_timeout = '10s'`, so a slow page fails cleanly with a 500 instead of holding database resources.
- The whole request has a 15 second deadline (`asyncio.timeout`); past it the route answers 503 "Insights took too long; try a shorter range" rather than 500. The statement timeout bounds only each statement, and a request runs about a dozen in sequence.
- A per-process semaphore allows two Insights requests at once. A third is refused immediately with 503 and `Retry-After: 5`, never queued, so heavy or overlapping requests cannot hold the connection pool and starve live runs.
- The frontend caches a result for 60 seconds and does not refetch on window focus.
- **Target:** `GET /insights` under 300 ms with 100k runs in range, checked by a coarse integration test on seeded data.

## Security and privacy

- No new data leaves Composer.
- `llm_usage` holds counts only.
- Designers get aggregates over runs on workflows they own, but never another user's run id, link, input or error text.
- Scope is never taken from the client except the admin-only `mine` flag.

## Testing

- **Unit:**
  - each query function on a fixed dataset: bucketing, success rate (including `null`), medians, scoping, viewable flags, empty range;
  - `UsageRecorder` with a fake LLM result: with usage, without usage, no execution context, and an insert that raises (the run continues and one safe log line is written).
- **Integration (real Postgres):**
  - `0007` upgrade and downgrade round trip;
  - `/insights` for an admin, an admin with `mine=true`, a designer, and a member with no workflows;
  - a designer sees another user's run on their workflow only as counts, with `viewable=false` and no error text;
  - an agent node run with a stub chat model that returns usage writes the expected `llm_usage` row;
  - the performance guard.
- **Frontend:** Vitest for `BarChart` and each section's empty and loaded states, and for the link versus "run by another user" rendering. One Playwright spec: an admin opens Insights; a member sees only their own workflow.
- **Regression:** `tests/unit/test_configuration_reference.py` covers the new setting.

## Documentation, updated with the code

- `docs/api-reference.md`: the `/insights` route and rate limit.
- `docs/admin-guide.md` and `docs/designer-guide.md`: the Insights page.
- `docs/operations/configuration-reference.md`: the new setting.
- `docs/architecture.md`: the `llm_usage` table and `src/insights/`.
- `docs/product-capabilities.md`.
- `docs/decisions.md`: ADR-0038.
- `CHANGELOG.md`.
- `docs/saas/privacy.md`: the new table holds counts only.
