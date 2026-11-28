# Design: Jira Extraction + Confluence Node Foundation

> **Status (2026-11-28):** Implemented. The Jira extract operation and the Confluence node shipped 2026-07-19; the "plan not yet written" status below is out of date.

**Date:** 2026-07-19
**Status:** Approved (design phase) — implementation plan not yet written
**Origin:** a customer's "Jira-Driven Weekly Tracking & Executive Project Reporting" BRD and its
two master prompts. This is **not** OAB-parity work and does not touch
`D:/GitHub/open-agent-builder` — it is new platform capability built on top of the already-complete
Composer engine (Phases 0–10), in service of a real customer workflow request.

## Why this spec exists

The BRD asks for two flows (Feature 1: Jira → Confluence weekly report; Feature 2: Jira →
executive HTML/PDF report). Analysis of the BRD against Composer's current 22 node types
surfaced four platform gaps rather than pure workflow-authoring problems:

1. The `jira` node is agentic (LLM picks from 6 narrow tools) and its search tool returns a lossy
   text digest capped at `maxResults`, with no pagination, story points, epic, sprint, worklogs,
   comments, changelog, or blockers. Unsuitable for the BRD's deterministic, reconciled,
   audit-traceable extraction of up to 5,000 issues (BR-01–BR-12, §12.3).
2. No Confluence node/executor/provider exists anywhere in the codebase.
3. No mechanism persists state across scheduled runs, but the BRD needs week-over-week baseline
   comparison (BR-01, BR-04, BR-05, FR-018).
4. `file-write` only supports Markdown-derived `md`/`docx`/`pdf`, not raw HTML — deferred to a
   later sub-project, out of scope here.

This spec covers gaps 1–3 only, decomposed and prioritized per the user's explicit direction:
**foundation first** (extraction + baseline), because both Feature 1 and Feature 2 depend on it
and it is the riskiest technical gap. The Confluence node is pulled in here too because the
chosen baseline mechanism (see below) depends on it.

Out of scope for this spec, deliberately deferred to their own design cycles: the `file-write`
`html` format, and the actual Feature 1 / Feature 2 workflow graphs (which consume these
capabilities but are workflow configuration, not platform code).

## Decisions locked by user Q&A during brainstorming

- Target environment: **local dev only** for now (no live deployment to point at).
- Build order: **foundation (Jira extraction + baseline) before Confluence-node-only or a
  combined mega-spec.**
- Jira extraction shape: **add an `operation` mode to the existing `jira` node** (`agent` |
  `extract`), mirroring the `vector-db` node's existing `operation: query | upsert` precedent —
  not a new node type, not a hand-authored `http`+`while` recipe.
- Confluence node: **new node type, fully deterministic (operation selector, no LLM)** — not
  agentic like `jira`'s default mode, because Feature 1's publish behavior is mechanical and
  rule-driven and the BRD explicitly treats narrative hallucination as a named risk to avoid.
- Cross-run baseline: **store it inside Confluence itself**, via native content properties on
  the page — not a new Postgres table, not scraping rendered page HTML, not a filesystem write.

## Component 1 — `jira` node: `operation: "extract"`

New field on `JiraNodeData`: `operation: Literal["agent", "extract"] = "agent"` — default
preserves current behavior for every existing saved workflow.

When `operation == "extract"`, the node runs with **no LLM call at all**. New fields, only
relevant in this mode:

| Field | Purpose |
|---|---|
| `jql` | Required. The search query. |
| `fields` | List of Jira field IDs/names to request (e.g. `summary`, `status`, `assignee`, `priority`, `duedate`, `labels`, `components`, `issuetype`, `parent`, `resolutiondate`, plus whatever the caller's org-specific story-points field turns out to be). |
| `expandChangelog` | bool, default `true`. Passes `expand=changelog` so blocker-age and meaningful-update detection (BR-07, BR-08) have status-transition history to work from. |
| `maxIssues` | Cap on total issues fetched, default 1000, hard ceiling 5000 (matches the BRD's NFR of "up to 5,000 issues within 15 minutes"). |

**Implementation note (as-built, revised from an earlier draft of this spec):** the original
implementation used `POST /rest/api/3/search` with `startAt` offset pagination against Jira's
reported `total`. Atlassian removed that endpoint in production the same day (HTTP 410 —
"migrate to `/rest/api/3/search/jql`", changelog CHANGE-2046), discovered when the user's actual
first run of the customer workflow hit it live. The executor now calls `POST /rest/api/3/search/jql`
and paginates via an opaque `nextPageToken`: present in the response when more pages exist, absent
on the last page. Atlassian also dropped the `total` count from the response entirely — there is
no longer any way to know the true matching-issue count without fetching all of it. `maxIssues` is
still hit (whichever first) — `truncated: true` is set in the latter case so downstream logic can
flag "results incomplete" rather than silently under-counting. Transient 429/5xx responses retry
with bounded exponential backoff (small fixed attempt cap) before failing the node — no silent
infinite retry.

Output shape (deliberately un-opinionated — the executor doesn't encode BRD business rules,
only fetches completely and deterministically; **`total` is gone from this shape** — a workflow
that needs an issue count computes `len(issues)` itself downstream):

```json
{
  "issues": [
    {"key": "MB-101", "fields": { /* raw Jira field object, whatever was requested */ }, "changelog": { /* raw, if expandChangelog */ }}
  ],
  "fetched": 342,
  "truncated": false
}
```

Downstream `transform`/`data-transform` nodes are responsible for canonical-schema mapping,
metric calculation, and diligence scoring (per the earlier user decision: deterministic math,
LLM only for narrative prose) — that logic belongs to the Feature 1/2 workflow specs, not to
this executor.

**Story Points field, confirmed:** despite the test project being a Jira Core / Work Management
project (where a points field is not a given), the test Jira instance does have one:
`customfield_10026` ("Story Points", type `float`), confirmed via
`GET /rest/api/3/search?jql=project=<project>&fields=*all` against the real instance. This closes
the open question raised earlier in this spec (whether the project has a points-equivalent field
at all — it does) and unblocks BR-01–BR-03 for the customer's flow.

This is strictly **customer-flow configuration, not a platform default.** The `extract`
operation's `fields` list has no built-in default at all — every workflow (this customer's or
otherwise) supplies its own field list explicitly. `customfield_10026` belongs only in the
Feature 1/2
workflow's node configuration (a future sub-project), never in this executor's code or schema
defaults — a different customer's Jira instance will have a different (or no) points field ID,
and the platform node must not encode assumptions about any one tenant's field layout.

## Component 2 — new `confluence` node

Credentials: `domain`, `email`, `apiToken` — identical encrypted-at-rest pattern to the `jira`
node (AES-256-GCM, redacted to `••••••••` on every API response, decrypted only in-memory at
execution time). Reuses the existing encryption helper rather than a parallel implementation.

`operation: Literal["create_or_update_page", "get_page", "get_property", "set_property"]`

| Operation | Fields | Behavior |
|---|---|---|
| `create_or_update_page` | `spaceKey`, `parentPageId`, `title`, `bodyStorageHtml`, `labels[]` | Looks up an existing page by `spaceKey` + exact `title` first (Confluence CQL search). If found: `PUT` with the version number incremented by 1 (idempotent reruns — same input/run-week updates the same page rather than creating a duplicate, per FR-017). If not found: `POST` to create as a child of `parentPageId`. Reconciles labels to exactly the requested set. Returns `{pageId, version, url, created: bool}`. |
| `get_page` | `spaceKey`, `title` | Returns `{pageId, bodyStorageHtml, version, found: bool}`. `found: false` (not an error) when no match — the calling workflow decides what "no prior page" means (e.g. first-ever run). |
| `get_property` | `pageId`, `propertyKey` | Confluence's content-properties API. Returns `{value, found: bool}`. |
| `set_property` | `pageId`, `propertyKey`, `value` | `PUT`/`POST` to the same content-properties API. `value` is arbitrary JSON, substituted from workflow state like any other node field. |

**Implementation note (as-built, differs from an earlier draft of this spec):** the shipped
executor uses the v1 content-properties endpoints (`/wiki/rest/api/content/{pageId}/property[/...]`)
throughout, not the v2 `/wiki/api/v2/pages/{id}/properties` endpoint an earlier draft named — v1
is used consistently for `create_or_update_page`/`get_page` too (CQL-free `spaceKey`+`title`
lookup via `/wiki/rest/api/content`), so keeping the whole node on one API family was judged
cleaner than mixing v1 page CRUD with v2 properties. Both are real, supported Confluence Cloud
APIs; this is a documentation correction, not a functional gap.

Content properties are invisible in the rendered page — they don't clutter the human-readable
report and don't require parsing rendered HTML back into data, which is the reason this
mechanism was chosen for baseline storage (see Component 3) over scraping page bodies.

**Known limitation for Component 3's actual consumer:** `substitute()` (`src/variable_substitution.py`)
always returns a `str` — a whole-value template reference like `propertyValue: "{{compute_metrics.output}}"`
resolves to a JSON-*encoded string* of the upstream object, not the native dict/list. This is a
pre-existing, engine-wide behavior (also affects `set-state`), not something this node introduces,
but it directly affects Component 3's intended usage: a Feature 1/2 workflow populating
`set_property`'s value via a whole-value template reference to an upstream metrics-computation
node will store a stringified JSON blob, and the following week's `get_property` will need to
`json.loads()` it manually rather than dot-accessing it as an object (`{{get_baseline.value.total}}`
will not resolve). Flag this explicitly when designing the actual Feature 1/2 workflow — either
account for the stringify/parse round-trip in the workflow's `transform` steps, or revisit
`substitute()`'s single-placeholder-resolves-to-native-type behavior as a small, separate,
engine-level fix before building on this.

## Component 3 — baseline pattern (no new platform code)

This is a *usage pattern* for Components 1+2 together, not new executor code. Recorded here so
the eventual Feature 1/2 workflow spec doesn't have to re-derive it:

1. Compute last week's expected page title deterministically (`transform` node: same naming
   convention as this week's page, `YYYY-MM-DD` shifted back one reporting period).
2. `confluence.get_page` for that title. `found: false` → treat baseline as empty (BR-03's
   "Not Available" path when the comparison denominator doesn't exist yet — e.g. very first run).
3. If found: `confluence.get_property(pageId, "metrics_snapshot")` to retrieve last week's
   canonical metrics JSON (whatever shape the Feature 1/2 metrics-computation step defines).
4. After this week's metrics are computed and this week's page is created/updated:
   `confluence.set_property(thisWeeksPageId, "metrics_snapshot", <this week's computed JSON>)` —
   so next week's run finds it without any additional bookkeeping.

This keeps the whole baseline mechanism self-contained inside Feature 1's own Confluence
footprint: auditable (sits on the same page as the human-readable report, inside Confluence's
own page-history), and requires no new database table or filesystem dependency.

## Testing

- **Jira `extract` operation**: unit tests with mocked `httpx` responses — multi-page pagination
  advances via `nextPageToken` correctly; `maxIssues` cap truncates and sets `truncated: true`;
  `expandChangelog` is passed through as `expand=changelog`; a 429/5xx response triggers bounded
  retry before eventually failing; `operation: "agent"` (omitted/default) is unaffected —
  existing `test_jira_executor.py` cases must still pass unmodified.
- **`confluence` node**: unit tests per operation — `create_or_update_page` creates when no
  matching title exists, updates with incremented version when one does; `get_page` returns
  `found: false` on no match rather than raising; `get_property`/`set_property` round-trip
  arbitrary JSON; credential encryption/redaction tests mirroring the existing Jira
  credential-encryption test pattern (`tests/unit/api/test_workflows_jira_tokens.py`).
- **Real end-to-end verification**: happens against the user's actual Jira/Confluence instance
  once credentials are entered locally (in their own `.env` or through the Designer UI once
  it's running) — never shared with or read by the implementing agent.

## Explicitly deferred to later sub-projects

- `file-write` gaining a raw `html` output format (needed for Feature 2, not this spec).
- The actual Feature 1 workflow graph (Jira extract → metrics/diligence transform → narrative
  agent → Confluence publish → baseline write-back).
- The actual Feature 2 workflow graph (Jira extract → metrics/diligence transform → executive
  narrative agent → HTML file-write).
- Resolving the story-points field question for project `MB` (pending user's own field-list
  lookup against their Jira instance).
