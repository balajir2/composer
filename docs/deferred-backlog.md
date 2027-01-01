# Deferred backlog — items requiring a design decision

Source: `docs/archive/audit-history/claude-improvement-backlog.md` (Codex-authored audit, 2026-07-11). During the P0/P1
remediation pass (2026-07-12), every item below was evaluated and deliberately **not**
implemented — each needs a product or architecture decision only the user can make, rather than
a decision an agent should make silently while burning through a punch list. This doc exists so
they can be picked up and closed one at a time, in whatever order makes sense.

Each entry: the problem, why it's a decision (not a bug fix), the specific question(s) to answer
before implementation starts, and a pointer to the full requirements/acceptance-criteria in the
source audit doc.

Status legend: 🔴 not started · 🟡 partially resolved · 🟢 resolved (see linked ADR).

> **Reviewed 2026-11-28 against the code on `main` (882cdb1).** P0-5, P2-1, P2-2 and P2-3 are still open (no `Credential`/connections model, no dry-run mode, and `src/engine/workflow.py` (894 lines), `src/api/workflows.py` (906) and `src/tools/providers/jira.py` (569) are still single modules). P1-2, P1-4 and P3-1 stay resolved, with the notes added below. New open follow-ups are collected under "Open follow-ups (2026-11-28)" at the end.

---

## 🟡 P0-5 — Centralize and protect workflow credentials (disclosure gap PATCHED, model still deferred)

**Patched 2026-07-13:** the live plaintext-disclosure gap is closed. Vector-DB `apiKey`/
`embeddingApiKey`, HTTP node `httpHeaders` (secret-looking header values), and MCP
`headers`/`oauthConfig.clientSecret` now get the exact same encrypt-at-rest + redact-on-read
treatment Jira's `apiToken` already had (ADR-0028) — extended via generic, reusable helpers in
`src/security/encryption.py` (`encrypt_marked`/`decrypt_marked`/`redact_sensitive_headers`/
`encrypt_sensitive_headers`/`decrypt_sensitive_headers`) rather than a fifth copy-pasted
implementation. Full TDD, all new + existing tests green. No schema migration — same JSON-column
approach Jira already uses.

**What's still open — the original problem, now smaller in scope:**

**Problem:** No single canonical secrets model. Each credential-bearing field (Jira, vector-DB,
HTTP, MCP) has its own inline encrypt/redact pair rather than one shared `Credential`/
`Connection` abstraction — reuse, rotation, ownership, and "which workflows depend on this
credential" visibility (P2-2's prerequisites) still don't exist.

**Why it's still a decision:** A real `Credential`/`Connection` model is a genuine architecture
choice (new table? admin UI? migration path for the now-encrypted-but-still-inline values into
it?) — orthogonal to closing the disclosure gap, which didn't need it.

**Decisions needed (unchanged):**
1. `Credential` as a new first-class model, or keep the current per-field encrypted-inline
   pattern indefinitely (now proven across 4 field types, not just Jira)?
2. Migration strategy if a `Credential` model is built later — the now-encrypted inline values
   would need moving into it, not just re-encrypting.
3. Whether P2-2 (reusable connection management) actually requires this, or whether "encrypted
   inline, redacted on read" is sufficient indefinitely for a single-owner-per-credential model.

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P0-5 (requirements + acceptance criteria).

---

## 🟢 P1-2 — Move workflow execution to durable workers (RESOLVED)

**Resolved 2026-07-15 — see ADR-0033 in `docs/decisions.md`.**

**Outcome:** Implemented as designed. `POST /executions` now creates a `status='queued'` row and
enqueues a Google Cloud Tasks task (`src/execution/cloud_tasks.py`) instead of calling
`BackgroundTasks.add_task()`; Cloud Tasks delivers an OIDC-authenticated HTTP push to
`POST /internal/claim-and-run` (`src/api/internal.py`), which claims the row via
`SELECT ... FOR UPDATE SKIP LOCKED` (the pattern validated in ADR-0031) before running it — the
actual single-claim guarantee, since Cloud Tasks' at-least-once delivery alone doesn't provide one.
Approval resume and external-invoke route through the same mechanism. A lease/heartbeat on
`WorkflowExecution` plus a new `POST /internal/sweep` endpoint (Cloud Scheduler-triggered, not an
in-process loop — a mid-implementation redesign; see ADR-0033's 2026-07-14 addendum) recovers
executions whose worker died mid-run.

**Implemented via:** all 16 tasks of
`docs/superpowers/plans/2026-07-13-durable-execution-cloud-tasks.md`, 35 commits on
`feat/durable-execution-cloud-tasks` (forked from `main` at `9f1b131`). See ADR-0033's
"Implemented by" section for the full task-by-commit breakdown, including the real production bug
Task 15's integration testing caught and the fast-follow items logged along the way.

**Later changes:** the claim now locks with `FOR NO KEY UPDATE SKIP LOCKED` (commit `4381dce`, merged in PR #57), so a losing resume's foreign-key check cannot block the winner's claim; bounded attempts and the `execution_attempts` table followed in ADR-0034. The persistence layer is now SQLAlchemy + Alembic (ADR-0035), not Prisma.

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P1-2.

---

## 🟢 P1-4 — Replace process-local events and rate limits (RESOLVED)

**Resolved 2026-07-15 — see ADR-0033 in `docs/decisions.md`** (same ADR as P1-2 — the audit's own
framing groups these as one shared-infra decision).

**Outcome:** Implemented as designed, no new infrastructure. Events: every node emission is
appended to a durable, sequence-numbered `execution_events` table (`src/engine/events_pg.py`'s
`PostgresEventStore`), with Postgres `LISTEN/NOTIFY` (`src/engine/events_notify.py`) as a
low-latency, non-durable wake-up pointer only; `GET /executions/{id}/ws`
(`src/api/events_ws.py`) replays from a reconnect cursor then subscribes live, closing the
missed-event/no-cross-instance-visibility gap the old in-process `ExecutionEventBus` had. Rate
limits: `src/security/rate_limit_pg.py` replaces the in-memory token bucket with the same
atomic-conditional-update pattern already used elsewhere (P1-1, P1-3, P1-6), correct across
Cloud Run's multiple instances.

**Implemented via:** same plan and commit range as P1-2 above (Tasks 3-8 cover this half).

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P1-4.

---

## 🔴 P2-1 — Add dry-run execution mode

**Problem:** No way to preview what a workflow *would* do — every run is live. A designer testing
a new Jira/email node has no option but to actually create the ticket / send the email.

**Why it's a decision:** The mechanical part (add a `live`/`dry_run` mode flag, branch each
side-effecting executor to return a structured preview instead of calling out) is straightforward
per-executor work. The unresolved design question is semantic: if a dry-run Jira node doesn't
really create an issue, what does a downstream `if-else` node that branches on "did Jira
succeed" see? A fabricated success? A distinct "not applicable in dry-run" branch outcome? Picking
wrong here means every dry-run of a workflow with conditional logic after a side-effecting node
produces misleading control-flow behavior — worse than not having the feature.

**Decisions needed:**
1. How does a dry-run preview's outcome interact with downstream conditional routing — fabricate
   a plausible success, force a dedicated "skipped, would have run" branch, or halt the dry-run at
   the first side-effecting node?
2. Is dry-run mode a per-execution setting (whole run is live or dry) or can it be scoped to a
   subset of nodes?
3. Does a dry-run execution get its own row/status so it can never be confused with a live one in
   the history list (the audit's own acceptance criterion), and does it count toward execution
   quotas/rate limits?

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P2-1.

---

## 🔴 P2-2 — Add reusable connection management

**Problem:** Every Jira/vector-DB/email/HTTP-auth credential is configured per-node, repeated
across every workflow that needs one. No reuse, no rotation-in-one-place, no visibility into which
workflows depend on a given credential before touching it.

**Why it's a decision:** This is a genuine product feature (a new admin/user "Connections" page)
with real UX surface — how connections are shared/scoped across users, what "health status" means
per provider, how rotation propagates to dependent workflows without silently breaking them. It
also directly depends on P0-5's credential model landing first — a Connections page needs
something to manage.

**Decisions needed:**
1. Sequencing: this should follow P0-5 (credential model), not precede it.
2. Sharing model — per-user only, or shared/team-scoped connections with authorization checks (the
   audit specifically asks for scoped sharing)?
3. Rotation UX — does updating a connection immediately affect all dependent workflows, or does it
   require an explicit "apply to workflows" step per the audit's "show dependent workflows before
   rotation" requirement?

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P2-2.

---

## 🔴 P2-3 — Split oversized modules along domain boundaries

**Problem:** A handful of files (`src/engine/workflow.py`, `src/api/workflows.py`,
`src/tools/providers/jira.py`, two large frontend canvas components) have grown into
multi-concern modules — models, validation, credentials, persistence, and execution logic mixed
together — raising maintenance risk without any functional issue.

**Why it's a decision (for now):** No design ambiguity here — this is a pure refactor with an
explicit "no behavior change" acceptance criterion. It's deferred for a *practical*, current
reason: `src/engine/workflow.py` and related engine files have been under continuous, active
concurrent editing throughout the P0/P1 remediation session (a parallel session has been shipping
file-storage/attachment features touching these exact files). A large structural refactor right
now is close to guaranteed merge-conflict churn for zero functional benefit. Revisit once the
concurrent work settles.

**Decisions needed:**
1. Timing — confirm the concurrent-session work on `workflow.py`/`langgraph_executor.py` has
   landed and stabilized before starting.
2. Module boundary lines — the audit suggests targets but the actual split points (e.g., does
   `workflow.py` become `workflow_models.py` + `workflow_validation.py`, or a `workflow/`
   package?) need a concrete plan before the first PR.

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P2-3.

---

## 🟡 P2-4 — Improve dependency and build reproducibility (PARTIALLY RESOLVED)

**Update (2026-12-02):** the frontend is now on Next.js 16.4.6, Node 24 and Tailwind CSS 4 (React 19.3, ESLint 9, Vitest 5 unchanged); the PostCSS audit exceptions that waited for Next 16 are gone.

**Update (2026-11-28):** the frontend is on Next.js 15.5.28, React 19.3, ESLint 9 (flat `eslint.config.mjs`, `npm run lint` = `eslint .`), Vitest 5 and Node 22, with the Dependabot catch-up merged in PR #58. CI uses `npm ci`, backend installs use the committed `uv.lock`, and CI audits production dependencies and container images. NextAuth is still a beta release (`^5.0.0-beta.31`) and React Flow is still v11 (`reactflow`); compatibility-set pinning and upgrade cadence remain open policy work. TypeScript 7 and ESLint 10 are held back (see the follow-ups at the end).

**Why it's a decision:** This is a policy question (how strict should pinning be, what's the
upgrade cadence) plus a sequencing question — the audit's own recommended order puts this behind
the Prisma persistence decision (P3-1) and the Next.js/React/NextAuth platform upgrade, both of
which are bigger, separately-scoped efforts.

**Decisions needed:**
1. Decide whether and when to migrate `reactflow` to `@xyflow/react` and NextAuth from beta to a stable release.
2. Define the supported dependency-update cadence and compatibility policy for LangGraph/LangChain.

**Full spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P2-4 (includes a full version-by-version
table and the audit's recommended upgrade order).

---

## 🟢 P3-1 — Evaluate the long-term Python persistence stack (RESOLVED, later superseded)

**Resolved 2026-07-13 — see ADR-0031 in `docs/decisions.md`.**

> **Superseded 2026-11-20 (ADR-0035):** the "stay on Prisma" outcome below was reversed. Composer moved to SQLAlchemy 2.x async + Alembic on psycopg 3; Prisma was removed in phase 6 (ADR-0037) and the migration was completed in phase 7 (Alembic `0006_drop_legacy_tables`, PR #58). The row-locking POC script named below no longer exists. The text below is the 2026-07-13 outcome, kept as history.

**Outcome:** Stay on Prisma Python, don't migrate now. The archived-repo risk (confirmed via
`gh api`: archived, no commits since 2025-04-10) is real, but a POC
(`scripts/poc_persistence_row_lock.py`) proved Prisma Python's raw-SQL escape hatch
(`query_raw`/`execute_raw`/`db.tx()`) already supports real Postgres row-locking
(`FOR UPDATE SKIP LOCKED`) with correct concurrent-worker semantics — the exact pattern P1-2
needs, and the strongest technical argument for migrating turned out not to be a blocker. A full
migration (14 models, 30 files with DB call sites) isn't justified by risk that hasn't yet broken
anything. ADR-0031 records concrete trigger conditions for revisiting, and an incremental
migration path (new tables on SQLAlchemy first, starting with P1-2's worker-queue tables) if one
of those triggers.

This unblocks **P1-2** (durable workers) to proceed on Prisma directly, using the row-locking
pattern the POC validated, whenever P1-2 itself is picked up.

**Original problem/spec:** `docs/archive/audit-history/claude-improvement-backlog.md` §P3-1.

---

## Suggested order

Dependencies between these argue for roughly this sequence, not strict P0→P3 priority order:

1. ~~**P3-1** (persistence ADR)~~ — **done**, see ADR-0031 (later superseded by ADR-0035: the
   stack moved to SQLAlchemy + Alembic and Prisma is gone).
2. ~~**P0-5** (disclosure gap)~~ — **patched** 2026-07-13; the concrete security gap (plaintext
   secrets in public workflow/MCP reads) is closed. The `Credential`/`Connection` model decision
   (needed for P2-2's reuse/rotation UX) is still open — see the updated P0-5 entry above.
3. ~~**P1-2** + **P1-4**~~ — **done**, see ADR-0033. Not one shared backend after all, per the
   evidence: Cloud Tasks for the execution queue (purpose-built, solves the confirmed-active
   Cloud-Run-scale-to-zero risk directly), Postgres for events/rate limits (no new infra, reuses
   this session's already-proven patterns). One new service total; merged to `main` in
   `7e9a4ef` (follow-up hardening in ADR-0034).
4. **P2-2** (connections UI) — needs P0-5's `Credential` model decision made first (still open).
5. **P2-1** (dry-run mode) — independent of the above; blocked only on the control-flow semantics
   decision.
6. **P2-3** (module splits) — whenever the concurrent-session file contention on
   `workflow.py`/`langgraph_executor.py` settles.
7. **P2-4** (dependency reproducibility) — ongoing hygiene; the Next.js 16 upgrade, the React 19 / ESLint 9 / Node 24 / Tailwind 4 catch-up and lockfile-based CI are complete, while NextAuth/React Flow migrations and compatibility policy remain.

---

## Open follow-ups (2026-11-28)

Small items found while finishing the SQLAlchemy migration and the Join work. Each is a defect or
hygiene task, not a product decision; none blocks production.

## 🟢 Non-Join steps reached by two parallel paths still run twice (RESOLVED)

**Resolved 2026-12-01 — see ADR-0040 in `docs/decisions.md`.** The owner chose to make every multi-input step wait like a Join: a step reached by parallel paths waits for all of them and runs once, End steps included. `join_collision` and the End-specific refusal were removed; the original problem text below is kept as history.

A Join fed by parallel paths is now a barrier: it waits for every path and runs once (and the
three shapes that cannot wait correctly are refused at run). A plain step (not a Join) that two
parallel paths both reach is still triggered by each path in a different superstep, so it, and
everything after it, runs twice. Save and run only warn or refuse for the Join and End cases
(`join_collision` covers a collision *before a Join*). Question to answer: refuse the shape on
run, or make every multi-input step wait like a Join?

## 🔴 Flaky integration tests (on watch)

- `tests/integration/sqla_phase4b/test_resume_races.py::test_in_app_resume_vs_email_confirm[3]`
  (the `[3]` parametrised case) fails intermittently.
- `tests/integration/db/repos/test_rate_limits.py::test_check_denies_within_the_lock_timeout_when_the_bucket_is_held`
  fails intermittently around the lock timeout.
- `tests/integration/test_builder_runs_executor.py::test_execution_start_visibility_owner_assignee_admin_public`
  (added 2026-12-03): failed once in a local run of `documents` plus `sqla_phase3`, passed when re-run on its own.

**Watch (owner's decision, 2026-12-03):** when any of these fails in CI, keep the job log (the assertion, the
response codes and the timings) and add it here before changing anything.

Cause not yet diagnosed; both are suspected timing sensitivity, so check for a deterministic hand-off
(an event or barrier) before loosening any assertion.

Investigated 2026-12-01 against a throwaway Postgres 16: neither reproduced (resume race: 30 isolated runs
of both parametrised cases, 3 rounds each, plus 3 runs of the whole `sqla_phase4b` directory with the
rate-limit file; rate-limit lock test: 25 isolated runs). Reading the code found no race in the first: the
guarded `UPDATE` serialises the winner and the loser sees the new status. Its only intermittent paths are
the 2 s bucket `lock_timeout` in `enforce` (a request waiting that long is denied, giving a 429 and zero
winners) and pool or CPU starvation on a slow CI runner. In the second, the only non-deterministic part is
the `1.5 < waited < 4.0` window around a real 2 s lock timeout, which a loaded runner can overshoot. Neither
was changed, because a fix without a reproduction would be a guess. Next step: capture the failing assertion
and the response codes from a CI failure (or run the files under CPU load) before changing anything.
Caveat: a `reset_rate_limit_buckets()` call (resume races) deletes every bucket, so running these two files in
parallel against one database makes the rate-limit test fail with `lock_bucket` returning `None`; that is
test interference, not the flake.

## 🟢 Re-enable three React Compiler lint rules (RESOLVED)

**Resolved 2026-12-01.** `react-hooks/set-state-in-effect`, `react-hooks/refs` and
`react-hooks/incompatible-library` are on again in `frontend/eslint.config.mjs`, with no `eslint-disable`
added. The 23 flagged spots now sync state during render, write refs from effects, or use `useWatch`
instead of `watch()`. `npm run lint` also runs in CI (the frontend job's Lint step).

## 🔴 TypeScript 7 and ESLint 10

Held back (Dependabot #51 and #42). TypeScript stays on 5.9.x. **Re-checked 2026-12-02 on Next.js 16.4.6:** TypeScript 7.0.2 now passes `tsc --noEmit` and `next build` (the `@/*` alias problem of Next 15.5 is gone), but `npm run lint` crashes while loading eslint-config-next (its typescript-eslint peers `typescript <6.1`), and openapi-typescript still peers `^5.x`. So the remaining blockers are typescript-eslint and openapi-typescript, not Next.js.
ESLint stays on 9.x: eslint-plugin-react, jsx-a11y and import (dependencies of
eslint-config-next 16) peer `eslint <=9`. Revisit when Next.js supports TypeScript 7 and its lint
config supports ESLint 10.

## 🟢 Make the `test_legacy_tables_gone` allow-list per-line (RESOLVED)

`tests/unit/db/test_legacy_tables_gone.py` allows whole files (the `ALLOWED` set) to mention the
dropped tables and the old saver. A new use in an allowed file goes unnoticed. Allow specific
lines or patterns instead.

Resolved 2026-12-01: each allowed line is listed with a count, so a new mention in an allowed file fails
(checked by temporarily adding one).

## 🟢 Redundant `workflow_executions_workflow_id_idx` (RESOLVED, live since PR #68)

Revision `0007_llm_usage` added `(workflow_id, started_at)` on `workflow_executions` for Insights. Its leading
column makes the older single-column `workflow_executions_workflow_id_idx` redundant. It is kept for now
because dropping it is a separate lock window on a hot table; drop it in a later revision to save write
amplification, after confirming no plan relies on it (`EXPLAIN` the workflow-scoped queries).

Resolved 2026-12-01 by revision `0008_drop_workflow_id_idx`: `EXPLAIN` on 50,000 seeded rows with the old index
dropped used `workflow_executions_workflow_id_started_at_idx` (run list) or the idempotency unique index (counts
and deletes, which also lead with `workflow_id`). Live in production since PR #68 (2026-12-02).

## 🟡 Insights: slim storage for step durations and approval-wait indexes

The Insights "slowest steps" figure reads `workflow_executions.node_results`, whose step records also hold each
step's full input and output. It is capped to the 2,000 most recent runs in the range, and every Insights query
runs under a 10 s statement timeout, so cost is bounded. If the figure must cover every run, store per-node
durations in a slim column or table (or pre-aggregate daily). The approval-wait query has no index for its
`approvals.created_at` filter; approval volume is low, so add one only if it shows up as slow.

## 🟢 `frontend/e2e/admin.spec.ts` was stale (admins now land on `/admin`) (RESOLVED)

**Resolved 2026-12-01.** The shared `loginAs` helper now lives in `frontend/e2e/fixtures/login.ts`, accepts
`/runs` or `/admin`, and is used by both `admin.spec.ts` and `insights.spec.ts`. These two specs still need
seeded data and stay out of the CI smoke set (`auth`, `security-headers`, `builder-race`). The fix was
type-checked but not run against a live backend.

## 🔴 Workflow API returns non-standard secret headers and URL query secrets unmasked

**Raised to 🔴 on 2026-12-03:** the repository is public now, so the masking rules are readable by anyone, and every
user who can view a workflow (owner, admin, assignee, or anyone for a public workflow) receives these values.

`GET /workflows/{id}` (and the other workflow responses) redact only the known credential fields: the Jira and
Confluence `apiToken`, the vector-db keys, and the HTTP headers named in `SENSITIVE_HEADER_NAMES`. A custom secret
header (`X-Custom-Token`, `X-Secret`), a header given as a list of `{key, value}` pairs, a secret in a URL query string
(`?api_key=...`), credentials in a URL (`user:pass@host`) and secrets nested inside other node settings come back as
stored. Widen the redaction (and the matching encrypt-on-save) to cover them. The in-app Documents pages
(`src/documents/workflow_doc.py`) already mask all of these themselves, so they do not add to the exposure.

## 🟢 Dark theme: no ThemeProvider; app is light-only (RESOLVED)

**Resolved 2026-12-03 — see ADR-0043 in `docs/decisions.md`.** `next-themes` now sets the `.dark` class (Light / Dark / System, default System, per browser), the palettes are contrast-checked, and the canvas, charts, Documents and status colours follow the theme. The text below is the original problem statement.

The app had no `ThemeProvider`, so nothing ever sets a `.dark` class and the `.dark` token block in
`frontend/app/globals.css` never applies. Until Tailwind 4 (2026-12-02) the `dark:` utilities followed
the OS `prefers-color-scheme`, so OS-dark users got light text (`dark:prose-invert`, AI panel
classes) on a light page. `globals.css` now declares `@custom-variant dark (&:where(.dark, .dark *))`,
so `dark:` applies only under a `.dark` class, and the app is consistently light. The Shiki and
Mermaid blocks and the sonner toaster read `useTheme()`, which is `undefined` without a provider, so they
use light themes.

A real dark mode needs: a `ThemeProvider` from `next-themes` with `attribute="class"`, a toggle in the
shell, and a check of every `dark:` class and every hard-coded light colour (brand gradients, the
canvas, node visuals, the docs prose) against the `.dark` tokens.

## 🔴 Embedded deployment mode: kept, with known gaps (owner decision 2026-12-18, Q14)

`COMPOSER_DEPLOYMENT_MODE=embedded` (ADR-0014) is implemented and tested, but production runs `standalone`. On
2026-12-18 the owner decided to **keep embedded mode as is** (architect question Q14). Its unused `IEP_JWKS_URL`
setting was removed in Q13; `IEP_SHARED_SECRET` stays.

These gaps from the 2026-11-17 audit (`docs/archive/audit-history/claude-system-audit-fix-list-2026-11-17.md`, P1-8) remain open. Close
them before embedded mode is used for real:

- no active-user check for embedded callers;
- no user rows, so an embedded caller can never be an administrator;
- the shared HMAC secret means rotating it needs coordinated redeploys of Composer and the host platform.

## 🔴 Security follow-ups after the keyless cutover (2026-12-18)

The keyless, approved, canary release (ADR-0045) is live; the first such release reached `promoted` on 2026-12-18. These items remain. Procedures live in the linked runbooks; this list only tracks what is still open.

**Operator actions (each needs explicit approval; none is automated):**

- **Bootstrap phases 5 and 6** ([gcp-cloud-run-setup.md](operations/gcp-cloud-run-setup.md)): strip the legacy roles, release once more to prove the narrow roles suffice, then delete the deployer JSON key and `GCP_SA_KEY`.
- **Provider keys:** rotate the pre-theft keys, move the live-test keys to the `live-providers` environment and delete the repository copies ([secrets.md](operations/secrets.md#credential-inventory-and-rotation)).
- **Disabled secret versions:** destroy version 1 of `composer-database-url` and `composer-database-migrator-url`, which hold the revoked database password ([incident record](archive/incident-history/2026-12-18-neon-credential-exposure.md)).
- **`composer-encryption-key` version 1:** still enabled. Disable it only after a decrypt check proves no stored data needs it; never rotate `ENCRYPTION_KEY` blindly.
- **Branch protection on `main`:** require the "CI required" check in place of the individual jobs, plus the code-owner and conversation rules. Decide how a solo maintainer approves (required checks, code owners and environment approval now; a second reviewer later).
- **App Engine default service account** holds `roles/editor` and is unused by Composer: remove the role or the account.
- **Google Picker key:** keep its API and referrer restrictions; remove the `localhost` referrer from the production key.
- **`JWT_SECRET`** is exactly 32 bytes, the HS256 minimum. Use a longer random key at the next approved rotation (it signs everyone out once).

**Engineering:**

- **Leak and redaction review:** re-audit logs, traces, exceptions and API responses, and add redaction regression tests for workflow documents, execution events and rendered config.
- **Rate limits:** audit admin key verification and provider calls (auth, password reset and run routes are already limited).
- **Audit log of privileged actions** and key lifecycle: new `audit_events` table (actor, action, target, request id, no secret values), with retention. Needs an Alembic revision and a scope decision.
- **Provider kill switch** that works without a deploy, for example an admin-only database flag checked in `build_chat_model` and the tool providers.
- **Encryption key rotation tooling:** ciphertext has no key id, so rotation needs a versioned format and a re-encryption job.
- **Neon roles:** split a schema-owner role for the migrator from a DML-only application role.
- **Artifact Registry retention:** keep recorded rollback targets (for example the last 10 released digests) when a cleanup policy is added.
- **Deploy workflow:** move "Record document dates" into its own job, so released code never runs in a job that later authenticates to Google. Pass the migrator database URL without a shell variable.
- **Release tests not yet automated:** a real fork pull request against the secret boundary, and the previous release's code against a newly migrated schema.
- **Release speed:** shard the backend test job; skip re-testing on `main` when the pushed tree equals a pull-request merge tree that already passed (needs a security review, because deploys trust push CI); consider a shorter observation window at 5%.

## 🔴 Admin "delete user" that also removes what the user owned

Admins can only **deactivate** a user (`POST /admin/users/{id}/deactivate`, `src/api/admin_users.py`); there is no
delete. On 2026-12-18 the owner asked for the 16 inactive users and their abandoned workflows to be removed, and it
was done by hand with SQL in one checked transaction (backup of every deleted row kept outside the repo).

Doing it by hand was needed because most tables that point at a user have no foreign key. Only `api_keys.user_id`
and `workflow_assignments.user_id` cascade (and `workflow_assignments.assigned_by_id` is set to null). Deleting just the
`users` row leaves these behind as orphans with no owner:

- `workflows.user_id` (and through them their executions, approvals and assignments);
- `mcp_servers.user_id` and `mcp_oauth_tokens.user_id` (the clean-up also found 5 tokens whose MCP server had
  already been deleted);
- `cloud_storage_connections.user_id`, `workflow_executions.user_id`, `approvals.approver_user_id`,
  `execution_attempts.actor_user_id`.

Questions to answer before building it:

1. **What counts as abandoned?** Delete every workflow the user owns, or keep the ones that are production
   (`is_production`), public, invoked externally (`external_slug`), assigned to other users, or that have run history,
   and hand them to another owner instead?
2. **Shared MCP servers** (`is_shared`): other users fall back to the creator's token. Delete, reassign, or refuse
   the delete while one exists?
3. **Run history and Insights:** keep the user's executions and `llm_usage` with the user removed (anonymised) for
   audit and cost history, or delete them?
4. **Hard or soft delete?** Should deletion be allowed only for a user who is already deactivated, with a preview
   ("this will delete N workflows, M servers…") and a typed confirmation?

Implementation notes: one transaction in a repository function, with a preview endpoint and a delete endpoint; add the
missing foreign keys (or explicit clean-up) in an Alembic revision so a later user delete cannot leave orphans again;
regression tests that delete a user owning each kind of row and assert nothing points at the missing user.

## 🔴 Extract step for documents: follow-ups (ADR-0046, 2026-12-22)

Left out of the first version on purpose; each is a separate piece of work.

- **Merging in stages.** The assembly call returns one reply, so a merged result larger than one model reply cannot be
  produced. Merge in stages (groups of partial results, then the groups) for those documents.
- **OCR for scanned PDFs.** A PDF with no text layer reads as empty pages; the step cannot extract from it.
- **Live-linked instruction and schema files.** *Load from file* copies the text into the workflow. Linking a file
  (for example on Google Drive) so edits flow through without re-loading is not built.
- **Default models of other steps.** Extract now defaults to Claude Sonnet 5.5; Agent, Guardrails, Jira and MCP still
  default to Haiku 4.5.
- **Saving Extract progress between batches.** A run that is retried after a failure reads every page again; saving
  finished batches would let it resume.
- **Flag an upgraded Extract step with no instructions or schema.** An empty step saves and runs; a save warning
  would catch it earlier.
- **Designer canvas test for dropping an Extract step.** Add a test that dropping an Extract step from the palette
  creates an upgraded step.
- **Design B, rest: File Write CSV and Excel output.** JSON output and the Google Drive destination shipped on
  2026-12-24 (feat/file-write-drive-json). CSV and Excel, for tabular Extract results, are still open.

## 🔴 AI steps do not know today's date (found 2026-12-24)

Found in a Company Snapshot run on production: no Agent, Extract or Guardrails step is told the current date, so the
model assumes a date from its training. With Gemini 3.5 Flash, the web-research steps searched and wrote as if it were
early 2025: a report dated "May 2025", FY24 and 9M FY25 figures, and a patent expiry in early 2026 called "impending".
Any research or news flow is affected, and a builder cannot see why.

The fix: give every LLM step the run's date and time (UTC, plus the user's time zone if known) in its system prompt,
and expose it as a variable such as `{{run.date}}` for instructions and templates. Ship with a regression test that the
date reaches the model. Until then, a flow can take an "As of date" Start input and mention it in its instructions.

## 🔴 An Agent step that runs out of iterations fails the whole run (found 2026-12-24)

When an Agent step reaches `maxIterations` while still calling tools, the run fails with `MaxIterationsExceededError`,
discarding everything the step and its parallel lanes had gathered. Seen in the same Company Snapshot run: a research
step with three topics used all 6 rounds on searches. On the last round the step should instead call the model once
with no tools and ask for its answer from what it has, and record a warning on the step. Raising the limit to 12 and
stating a search budget in the instructions works around it.

## 🔴 Gamma step returns no PowerPoint link (found 2026-12-24)

In the same run, a Gamma step set to export `pptx` completed with `url` filled but `downloadUrl` empty, after the
export wait. `src/executors/gamma_ai.py` only reads a field named `downloadUrl` from `GET /generations/{id}`. Check
the current Gamma API response (the export link may now come back under another name, such as `exportUrl`), accept
it, and add a test using a recorded response. An email that links `{{deck.downloadUrl}}` currently gets an empty link.

## Drive file trigger and File Write follow-ups (found 2026-12-24)

- **A Drive file is marked processed when its run starts, not when it succeeds.** A run that fails later (an Extract
  that cannot read the file, a Drive write that is refused) leaves the file in the processed folder, and only History
  shows the failure. Move the file when the run finishes instead: processed on success, error on failure. This needs
  the poller to record which file started which execution.
- **`composer watch` (local folders) does not pass file details.** `fileInfoVariable` works for Google Drive only; the
  CLI reads its settings from flags, not the node. Add a `--file-info-var` flag that sends the same
  `{name, sha256, sizeBytes}`.
- **Output name keeps the source extension.** `filename: "{{file.name}}"` with format JSON writes
  `syllabus.pdf.json`. Offer the name without its extension (a `stem` field in the file details) for flows that want
  `syllabus.json`.
