# Documentation audit — 2026-11-28

> **Update 2026-11-30:** the OpenTelemetry export, collector sidecar, staging workflow, Cloud Monitoring dashboard and alerts, and `/ready`'s `telemetry` component were removed (ADR-0039). Statements below about them (the six metrics, the collector image, `telemetry-staging.md`, the alert bundle) describe the 2026-11-28 state and are kept as a record. The affected documents were rewritten; see the CHANGELOG.

## Outcome

Every Composer document was checked against the code at `main` `882cdb1`, the commit running in production since 2026-11-28. Production runs both backend and frontend on GCP Cloud Run, with Neon Postgres at Alembic head `0006_drop_legacy_tables`. Current-state documents were corrected wherever they had drifted. Historical records keep their original text and gained a dated status line. This replaces [documentation-audit-2026-11-20.md](documentation-audit-2026-11-20.md) as the latest audit.

Like the previous audit, this one checks documents against the repository. It is not a legal review, a penetration test or a compliance attestation. Production's live Cloud Run settings (environment variables, probes, telemetry state) were not inspected. Where a document depends on them, it tells the operator how to check.

**Why this audit was needed.** Since the 2026-11-20 audit, about 25 PRs have merged, the largest being:
- the Prisma → SQLAlchemy + Alembic migration (phases 0–7, ADR-0035/0036/0037);
- telemetry phase 5 and the execution observability UI;
- required-branch and Join-barrier validation;
- the claim-lock fix;
- the Dependabot catch-up (React 19, ESLint 9, Node 22);
- the `composer watch` back-off.

The main sources of drift were Prisma-era instructions, old checkpoint tables, old version numbers and test counts, and shipped behaviour that no document described.

## Method

- **Shared baseline.** Every reviewer worked from the same list of facts, each checked in code before the audit started: versions, migration chain, deploy topology, test counts, executor list and CI jobs.
- **Five reviews, run in parallel.** Each covered one group of files:
  1. core product docs;
  2. operations runbooks;
  3. API, designer and admin guides;
  4. SaaS and telemetry docs;
  5. decision records, backlogs, specs and plans.
- **How each document was checked.** Every factual claim was checked against `src/`, `frontend/`, `scripts/`, the Dockerfiles, `.github/workflows/` and the Alembic revisions. The API reference was reconciled in both directions against every registered route.
- **Template check.** All 21 seeded templates were run through `Workflow.model_validate` and `validate_workflow_runnable`, and all pass.
- **Independent verification.** A separate pass re-checked every added or changed claim in the runbooks, API reference, architecture, designer, admin and getting-started guides. That reviewer saw only the diff and the code, not the reviewers' conclusions. It found 10 errors in the new text, and all were corrected before this report was finalised. The errors:
  - The bucket-lock 429 header is `Retry-After: 2`, not 1.
  - The emailed-approval GET only redirects; the confirming POST applies the run gate. The older "Behavior" paragraph had the same mistake and was rewritten too.
  - A run that failed with `checkpoint_sync_failed` cannot be resumed or re-queued; the user starts a new run. This was wrong in two places.
  - Revoking another user's API key is API-only.
  - A rejected OIDC token is logged at `WARNING`, not `ERROR`.
  - The migration dry-run lists only users and per-user LLM keys.
  - Production startup refuses only the *exact* dev `DATABASE_URL`.
  - A paused run has no `approvals` row until someone decides.
  - The README's "CI runs" command block listed lint instead of build.
- **Mechanical checks:**
  - `scripts/check_doc_links.py` finds no broken links;
  - a scan of current-state documents finds no Prisma commands, old checkpoint tables, `node:20`, `next lint`, React 18 or old test counts;
  - `tests/unit/test_configuration_reference.py` passes.

## Checklist — current-state documents

Status meanings:
- **Updated:** corrected in this audit.
- **Current:** checked, no change needed.
- **New:** created in this audit.

| Document | Status | What was checked or changed |
|---|---|---|
| [README.md](../../../README.md) | Updated | Test counts (3,592 backend, 304 frontend), Node 22, React 19, TypeScript 5.9 and Tailwind 3.4. Now 26 node types with `decision`, and Join merge vs barrier. Warn-on-save and refuse-on-run. Email From fallback. Official saver tables and `checkpoint_incompatible`. Observability fields. Removed two false security claims: "E2B sandboxed code execution" (no node uses E2B) and "in-memory rate limiting" (now Postgres). |
| [CLAUDE.md](../../../CLAUDE.md) | Updated | Phase status now as of 2026-11-28. New table for work done since the original plan (durable execution, SQLAlchemy migration, telemetry phases 0–5, validation). Test count. Production topology. |
| [CHANGELOG.md](../../../CHANGELOG.md) | Updated | Now separates `[Unreleased]` from **Live in production**, with a table of deployed PRs #54–#58. Fills in two `2026-11-xx` dates. Adds the missing entry for the frontend's Node 22 move (PR #58) and marks two stale Node 20 notes resolved. |
| [frontend/README.md](../../../frontend/README.md) | Updated | Node 22 and the stack versions. Notes that `npm run lint` is a local check only; CI does not run it. Backend port 8000 vs 8001 explained. |
| [docs/README.md](../../README.md) | Updated | Links to the telemetry docs, the backlog, this audit and the CHANGELOG's production heading. Points engineers to `superpowers/` specs and plans. |
| [overview.md](../../overview.md) | Updated | Capability rows, test counts, node count, Next.js 15 / React 19. Removed the E2B claim. |
| [architecture.md](../../architecture.md) | Updated | SQLAlchemy/Alembic data layer with all six revisions. `execution_attempts`. Sections on run-gate validation, Join merge vs barrier, and the three checkpoint failure codes. Code layout (`db/`, `telemetry/`, `_runnable.py`, `execution_observability.py`). Fixed a duplicated diagram box. |
| [product-capabilities.md](../../product-capabilities.md) | Updated | Decision and Join rows. Email From fallback and the unverified-domain error. Join barriers, validation, failure codes, safe log fields, `composer watch` back-off. |
| [getting-started.md](../../getting-started.md) | Updated | Node 22. No `prisma migrate`; migrations use the direct Neon host. 21 templates (was 20). `npm run` test scripts. |
| [designer-guide.md](../../designer-guide.md) | Updated | New `join` node entry, which was missing (now 26 node types). The End rule for parallel paths. Approvals need both `approved` and `rejected`. An unrunnable edited workflow blocks both in-app and emailed approval. Warnings, badges and the three Join fixes were checked and already correct. |
| [admin-guide.md](../../admin-guide.md) | Updated | Admin console has six sections; Built-in tools was missing. Deployment settings have no UI page. Reactivate user and revoke API key. Build-with-AI models card. Full LLM-key provider list (DeepSeek, Qwen, Resend, TypeSafe). The Arcade key is the `ARCADE_API_KEY` env var, not an admin-UI key. Failure-code diagnostics. |
| [user-training-flow-setup.md](../../user-training-flow-setup.md) | Updated | All 21 templates validate and are runnable. Template 8 notes that both approval exits are wired. Template 18 explains the email From fallback. Arcade key location corrected. |
| [api-reference.md](../../api-reference.md) | Updated | Routes reconciled both ways: previously undocumented routes added (`/auth/me`, builder, expression tester, admin builder-models, reactivate, reset-password, API-key revoke, tool test-connection). Table of 422 run-gate refusals. `failureGuidance` table copied from the code. Standalone-only auth routes corrected. The rate-limit section was rewritten: storage is Postgres, not in memory, and all 15 limits are listed with their defaults (5 were missing). |
| [operations.md](../../operations.md) | Updated | Saver tables (`0004`) and `execution_attempts` (`0005`). Alembic runs on the direct host. |
| [operations/configuration-reference.md](../../operations/configuration-reference.md) | **New** | Every one of the 110 backend settings, with default and purpose, generated from `src/config.py`, plus variables read outside `Settings` and the frontend variables. Before this, 52 settings were not documented anywhere operators would look. A unit test keeps the page in sync with the code. |
| [operations/admin-operations.md](../../operations/admin-operations.md) | Updated | Access-token TTL is 8 h, not 1 h. User actions. |
| [operations/azure-sso.md](../../operations/azure-sso.md) | Updated | Backend SSO variable names. `SSO_AZURE_AD_CLIENT_ID` is not read by the backend. Removed the advice to re-run the bootstrap script. Documents the build-argument gap (see "Code and configuration issues found" below). |
| [operations/disaster-recovery.md](../../operations/disaster-recovery.md) | Updated | New section on where execution state lives now. Restore check with `alembic current` vs `alembic heads`. Reconciling runs after a restore. Rollback rule for revision `0006`. |
| [operations/gcp-cloud-run-setup.md](../../operations/gcp-cloud-run-setup.md) | Updated | Alembic replaces the Prisma verification. Adds the `CLOUD_TASKS_SERVICE_ACCOUNT` repository variable, which the preflight requires. Picker and Drive secrets. CI step list rewritten to match `deploy-gcp.yml`. Rollback pointer. |
| [operations/incident-response.md](../../operations/incident-response.md) | Updated | Table of failure codes. The 422 validation refusals. Watch back-off. Rollback with the migration caveat. Frontend auth variables (`NEXTAUTH_SECRET`). Removed the unsafe "set `ENVIRONMENT=development`" emergency advice. |
| [operations/llm-keys.md](../../operations/llm-keys.md) | Updated | 14 providers (was 11). `composer keys` output formats. Sync stops at the first Vercel error. |
| [operations/monitoring.md](../../operations/monitoring.md) | Updated | Rewritten for Cloud Run structured logs, with `gcloud` and Cloud Logging filters. Removed a log line the code never emits. All rate-limit variables listed. `/ready` telemetry component. |
| [operations/observability.md](../../operations/observability.md) | Updated | Now describes the real JSON log fields, the safe `exception.*` fields, the events emitted, and the six metrics actually emitted. Removed the claim that no JSON formatter or OpenTelemetry exists. |
| [operations/postgres-setup.md](../../operations/postgres-setup.md) | Updated | Revisions `0001`–`0006`. Never run `saver.setup()`. |
| [operations/production-deployment.md](../../operations/production-deployment.md) | Updated | Backend SSO variables (the `AUTH_AZURE_AD_*` names were wrong). Frontend auth variables. 21 templates (was 17). Uptime check on `/ready`. Failure codes and refusals. Phase 7 rollback section checked, with the `882cdb1` detail added. |
| [operations/scaling.md](../../operations/scaling.md) | Updated | Current Cloud Run sizing. Connection budget (15 pooled + 1 direct per instance). Sweeper signals. Storage tables and event retention. |
| [operations/telemetry-monthly-maintenance.md](../../operations/telemetry-monthly-maintenance.md) | Updated | `/ready` telemetry component. Only the bootstrap and staging workflows build the collector. |
| [operations/telemetry-slos.md](../../operations/telemetry-slos.md) | Updated | The alert import command could not work: `alerts.yaml` is a bundle, so each policy must be created separately. |
| [operations/telemetry-staging.md](../../operations/telemetry-staging.md) | Current | Checked against `telemetry-staging.yml`. |
| [operations/vercel-setup.md](../../operations/vercel-setup.md) | Updated | Alternate frontend path only. Node 22. Picker variable. Removed a WebSocket claim that doesn't match current hosting. |
| [telemetry/signal-catalog.md](../../telemetry/signal-catalog.md) | Updated | New "Implementation status" section: 6 of the 18 contracted metrics are emitted (provider and WebSocket), and there is one HTTP server span. Operational log events. Corrected meanings of `checkpoint_sync_failed` and `checkpoint_incompatible`. The machine-readable contract already matched `src/telemetry/attributes.py`. |
| [telemetry/privacy-and-cardinality.md](../../telemetry/privacy-and-cardinality.md) | Updated | The rules are enforced in code now; the document had said they were not. |
| [saas/overview.md](../../saas/overview.md), [saas/security.md](../../saas/security.md) | Updated | E2B is a declared dependency only, so there is no code-execution sandbox. Execution-data tables. Safe JSON logs and opt-in OTLP export. |
| [saas/privacy.md](../../saas/privacy.md) | Updated | `execution_events` and `execution_attempts`. Saver tables. Resend and Cloud Tasks as sub-processors. Log-content policy. 30-day event retention. |
| [saas/roadmap.md](../../saas/roadmap.md) | Updated | Shipped: the SQLAlchemy migration, execution observability, Join and validation, and partial OTLP telemetry. |
| [saas/legal/subprocessors.md](../../saas/legal/subprocessors.md) | Updated | Added Resend. No legal terms or placeholders changed. |
| saas/README, compliance, customer-onboarding, multi-tenancy, pricing, sla, support | Current | Checked; no technical drift. Commercial and legal text was not changed. |
| saas/legal/README, acceptable-use, data-processing-addendum, privacy-policy, terms-of-service | Current | Templates; the DPA security annex matches the code. Placeholders are intentional. |
| [`.env.example`](../../../.env.example) | Current (by design) | Lists the common variables. The complete list is now [configuration-reference.md](../../operations/configuration-reference.md). |

## Checklist — records (not rewritten)

| Document | Status | What was done |
|---|---|---|
| [decisions.md](../../decisions.md) | Status lines | Dated note that Prisma mentions in ADR-0001 to ADR-0034 are historical. ADR-0031 is superseded by ADR-0035. ADR-0035 now has a status line: implemented, complete 2026-11-28. ADR-0036 and ADR-0037 say what is in force and what is historical. ADR-0034 notes that its migration now lives in Alembic. All 37 ADRs are present. |
| [deferred-backlog.md](../../deferred-backlog.md) | Updated | Review note for 2026-11-28 on which items are still open (P0-5, P2-1 to P2-3). P2-4 and P3-1 updated. New "Open follow-ups" section; see below. |
| claude-improvement-backlog.md, claude-system-audit-fix-list.md, claude-system-audit-fix-list-2026-11-17.md | Status lines | Dated notes on what has changed since each audit. Findings kept as written. |
| [documentation-audit-2026-11-20.md](documentation-audit-2026-11-20.md) | Status line | Superseded by this report. |
| `superpowers/` specs (11), plans (25), notes (1) | Status lines | Each now opens with a dated line saying whether it shipped, with PR and date taken from `git log`. Stale "Draft", "in design" and "awaiting review" statuses are flagged. The telemetry roadmap is partly shipped (phases 0–5 of 0–8). The decision-node spec already said "Shipped" and was left alone. |
| [archive/README.md](../README.md) | Updated | The index said 16 phase specs and 16 plans; there are 23 of each. The archived files themselves are unchanged. |

## Code and configuration issues found

> **Note 2026-11-30:** items 2 and 5 below, and the `tests/unit/telemetry/test_collector_config.py` reference in item 2, describe the collector and `TELEMETRY_ENABLED=true` bootstrap as of 2026-11-28; both were removed with the OpenTelemetry export (ADR-0039).

These came up while checking the documents. They need a code or configuration change rather than a documentation edit, so they were not fixed in this audit. Each one is documented where an operator will run into it.

1. **Azure SSO cannot be switched on in a Cloud Run build.** `NEXT_PUBLIC_AZURE_SSO_ENABLED` is baked in at build time, but neither `frontend/Dockerfile` nor `deploy-gcp.yml` passes it as a build argument. The Microsoft sign-in button therefore can't appear. The fix is a Dockerfile `ARG` plus a `build-args` line. **Owner decision (2026-11-28): accepted as is.** SSO is not used in this deployment; the gap is documented in [operations/azure-sso.md](../../operations/azure-sso.md) for whoever enables it.
2. **Re-running `scripts/gcp-bootstrap.ps1` against the live service is destructive.** It deploys with `--set-env-vars` / `--set-secrets`, which replace every variable and secret, so anything added later would be dropped. It also sets a `/ready` startup probe and `TELEMETRY_ENABLED=true`, while production reports telemetry as `disabled`. The script's "idempotent" label is only safe for a new project. **Owner decision (2026-11-28): keep the script.** It causes no regression: nothing runs it automatically (CI and `deploy-gcp.yml` only mention it in comments). It is the only record of how the GCP project is built from zero, which disaster recovery needs, and `tests/unit/telemetry/test_collector_config.py` reads it. Do not run it against the live service.
3. **The AI Builder describes `transform` wrongly.** `src/builder/node_catalog.py` tells the model that `transform` "run[s] sandboxed Python (E2B)". It actually evaluates a `simpleeval` expression, so the Builder can be led to write Python that won't run. Separately, `e2b-code-interpreter` is a declared dependency that nothing imports. **Fixed (2026-11-28):** the catalog now says `transform` evaluates one safe `simpleeval` expression, and `join` says it waits for every parallel path and runs once. Regression tests are in `tests/unit/builder/test_node_catalog.py`. The `e2b-code-interpreter` dependency is still declared; removing it needs a `pyproject.toml` change.
4. **CI doesn't run ESLint.** `ci.yml` runs the format check, type check, tests and build, but not `npm run lint`. The lint gate, including the three React Compiler rules switched off in PR #58, is enforced only by hand.
5. **The collector sidecar image is never updated by `deploy-gcp.yml`.** It is built by the bootstrap and staging workflows only, so production's collector can fall behind the repository.
6. **A frontend label for a value that doesn't exist.** `frontend/components/composer/execution-attempt-timeline.tsx` labels an attempt result `superseded`, which `AttemptResult` does not have. It is harmless dead code.

## Open follow-ups

These are recorded in [deferred-backlog.md](../../deferred-backlog.md):
- A plain step reached by two parallel paths outside a Join still runs twice.
- Two timing-sensitive tests are flaky: `test_in_app_resume_vs_email_confirm[3]` and the `test_rate_limits` lock-timeout test.
- Three React Compiler lint rules are switched off (23 spots) and need turning back on.
- TypeScript 7 and ESLint 10 wait until Next.js supports them.
- `test_legacy_tables_gone`'s allow-list should be made per-line.

## Maintenance rules

- When code changes any of the following, update the matching current-state document in the same PR:
  - a public route, schema or migration;
  - a setting;
  - a dependency's major version;
  - the template inventory;
  - deployment topology;
  - the execution lifecycle;
  - a failure code;
  - a security control.
- **Settings.** `tests/unit/test_configuration_reference.py` fails if a setting is added to or removed from `src/config.py` without updating [operations/configuration-reference.md](../../operations/configuration-reference.md).
- **CHANGELOG.** New entries go under `[Unreleased]`. When the branch merges and deploys, move them under **Live in production** and update that heading's commit, date and PR table.
- **Historical records.** Don't rewrite archived designs, ADR decision text, dated specs or plans, or dated audits. Add a dated status line instead.
