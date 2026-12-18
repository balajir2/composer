# Production Deployment Runbook

> **Maintained by:** Balaji Rajan (`balajirajan@gmail.com`)
> **Audience:** the engineer or platform team standing up Composer for production traffic.
> **Companion runbooks:** [postgres-setup.md](postgres-setup.md), [llm-keys.md](llm-keys.md), [vercel-setup.md](vercel-setup.md), [azure-sso.md](azure-sso.md), [monitoring.md](monitoring.md), [admin-operations.md](admin-operations.md), [incident-response.md](incident-response.md), [disaster-recovery.md](disaster-recovery.md), [observability.md](observability.md), [scaling.md](scaling.md).

This runbook is the **end-to-end checklist** for going live. It is not a replacement for the per-component runbooks above — those have the deep detail. This one keeps the order and the cross-component dependencies in one place so nothing gets skipped.

Read it in full once before starting. Each section ends with a **"Done when"** acceptance criterion you can pin against.

**Release ordering:** complete the database migration prerequisite in Phase 1.1a before starting the release's backend image, running its smoke test, or creating/enabling scheduler jobs that call it. Phase 3 verifies that prerequisite and seeds templates; do not postpone schema application until after the backend starts.

## Phase 0 — Decisions before infrastructure exists

Decisions you'll be locked into until the next major maintenance window. Make them deliberately.

| Decision | Options | Notes |
|---|---|---|
| Hosting region | EU / US / APAC | Anchored by data residency commitments to your customers. See [`../saas/privacy.md`](../saas/privacy.md). |
| Database host | Neon (recommended) / RDS / self-hosted Postgres | Neon's branching + PITR shorten DR drills considerably. |
| Backend host | Fly / Render / Cloud Run / your container platform | Must be **long-lived** for WebSocket support; not Vercel Serverless Functions. |
| Frontend host | GCP Cloud Run (current deployment); Vercel is supported as an alternate | The frontend is a Next.js 16 App Router server application, not a static-only export. |
| Auth mode | Standalone (username/password) / Azure AD SSO / Embedded (IE-issued JWT) | SSO recommended for any customer-facing deployment. See [azure-sso.md](azure-sso.md). |
| LangSmith tracing | Enabled / disabled | Strongly recommended; opt out only if your privacy policy demands it. |
| Initial admin email | A real human's email | Not a shared inbox; promote a second admin on Day 1 ([../admin-guide.md](../admin-guide.md)). |
| Backup region | Same as primary / cross-region | Cross-region adds resilience at the cost of egress fees. |
| Encryption keys (`ENCRYPTION_KEY`, `JWT_SECRET`) | Generated per-deployment | Each is 32 bytes hex. They never leave the secret store after first save. |

**Done when**: every cell above has an answer recorded somewhere durable (a project-tracker ticket, a kickoff doc).

## Phase 1 — Provision infrastructure

### 1.1 Postgres database

Walk through [postgres-setup.md](postgres-setup.md). The end state:

- A Postgres 15+ database in your chosen region
- A connection string in your secret store under the name `DATABASE_URL`
- Point-in-time recovery enabled with a verified retention window that meets the deployment's recovery policy
- Daily backup job verified by checking the most recent backup timestamp in the host's UI
- Network ACL configured so only your backend host's egress IPs (or VPC) can reach the database

### 1.1a Apply release migrations before backend startup

**On GCP Cloud Run with the GitHub Actions pipeline, this happens automatically.** The release workflow's `migrate` job (migrator identity, after approval) runs `uv run alembic upgrade head` against the Neon direct endpoint in the secret `composer-database-migrator-url`, then `python -m src.db.migration_status` proves the database is at the code's head, all before any revision is deployed. (A manual rollback to an older commit is the one exception: see [Rollback](#rollback).) Alembic is the only migration tool. If a migration fails, the release stops and the previous revision keeps serving. Because the old revision runs on the new schema during and after every release, migrations must be expand-only (see [Deploy flow](#deploy-flow)). Run the steps below by hand for first-time setup, for other hosts, or to check a database.

Releases are serialised: the workflow's `concurrency` group (`deploy-gcp-production`, no cancellation) makes a later run wait for the running release rather than run alongside it. A newer pending run replaces an older pending one, and the release skips a commit that is no longer the head of `main`.

If `alembic upgrade head` fails, fix the cause and dispatch the release again: the step is idempotent, and each revision runs in one transaction, so a failed revision leaves nothing half-applied. Rolling back a Cloud Run revision needs no database action (see [Rollback](#rollback)).

**The image does not contain `alembic.ini`** (the Dockerfile copies only `pyproject.toml`, `uv.lock`, `README.md` and `src/`), so the `alembic` CLI cannot run inside the container, for example through `gcloud run jobs execute` or a shell in the instance. Migrations run only from a repository checkout: the deploy workflow's checkout, or yours.

Use an administrative/release environment with the intended `DATABASE_URL` and the release's schema. This step does not need a running new backend:

```bash
# DATABASE_URL must be the DIRECT (non-pooler) host: migrations take locks that PgBouncer
# transaction pooling breaks. For Neon, remove "-pooler" from the hostname.
uv run alembic upgrade head
uv run alembic current               # must print the head revision
```

Alembic is the only migration tool. On an empty database, revision `0001_baseline` creates the base schema (the exact SQL of the 20 Prisma migrations that built every database before 2026-11-20), then the later revisions run in order, so a fresh database needs nothing else. A database that already has an `alembic_version` row is past `0001` and is never changed by it, so this step is a no-op on production until a new revision ships.

A database that only Prisma built (before 2026-11-20, no `alembic_version` table) is adopted by `alembic upgrade head` when its Prisma history is complete: nothing is re-run and Alembic records `0001_baseline`. Otherwise the upgrade refuses and names the missing or unknown migrations, or says that tables exist without any Prisma history. Finish such a database from a pre-phase-6 checkout (commit `58d2829`, the last one that still ships the Prisma tooling) or restore it; the current code cannot do this. `alembic downgrade` below `0001_baseline` is refused.

For this lifecycle release, verify the schema includes the former Prisma migration `20261117000000_execution_attempt_timing` before any new backend code, workers, or sweepers run (any database at or past `0001_baseline` does). It adds nullable `running_since` and `failure_code`; historical rows stay unchanged and new claims/resumes establish attempt timestamps. Inspect legacy running rows with null attempt timestamps separately because orphan sweeping requires `runningSince`. Validate real-Postgres integration races against the migrated schema before promotion.

If migration application or verification fails, keep the new backend revision stopped and its scheduler jobs uncreated/paused; resolve the database error before proceeding. On Cloud Run, this prerequisite comes **before** invoking `scripts/gcp-bootstrap.ps1`, since that script deploys the backend and creates scheduler jobs. Existing jobs must not target the new release until its schema is ready.

**Done when**: `uv run alembic current` prints the head revision of the release you are deploying (compare with `uv run alembic heads`), which includes the `running_since` and `failure_code` columns from `20261117000000_execution_attempt_timing`.

### 1.2 Backend host

Proceed only after Phase 1.1a succeeds. Provisioning the host can happen earlier, but starting the new application image or enabling its scheduler targets cannot.

Provision a container host that supports:

- Long-lived processes (no serverless function-duration cap)
- Outbound HTTPS to LLM providers + LangSmith + your DB
- Inbound HTTPS on a public hostname behind your CDN
- Environment-variable injection from the host's secret store
- Health-check probes against `/health`
- At least 1 vCPU + 1 GiB RAM per replica (more if you expect heavy concurrent execution)

Run a smoke test: `docker run` your built backend image with a minimal env configuration that points at the database, and curl `/health` from the host's network. It should return 200.

If deploying on GCP Cloud Run (the recommended path — see [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md)), this phase also provisions a Cloud Tasks queue and two Cloud Scheduler jobs (`composer-sweep` → `POST /internal/sweep`, `composer-poll-file-triggers` → `POST /internal/poll-file-triggers`), both authenticated via a shared OIDC service account — `scripts/gcp-bootstrap.ps1` handles all of this. This isn't required for local development or CI: `enqueue_execution()` falls back to in-process `asyncio` dispatch whenever `CLOUD_TASKS_SERVICE_ACCOUNT` is unset, so a developer can run a workflow end-to-end with zero Cloud Tasks/Scheduler infra provisioned.

### 1.3 Frontend host

Walk through [vercel-setup.md](vercel-setup.md). The end state:

- Next.js project deployed to your Vercel team in your chosen region
- Production hostname configured (custom domain pointing at the Vercel deployment)
- Environment variables set: `NEXT_PUBLIC_COMPOSER_API_URL` pointing at your backend (build-time), `NEXTAUTH_SECRET` and `NEXTAUTH_URL` for NextAuth, etc.
- Build succeeded on the latest commit of your main branch

### 1.4 DNS + TLS

- Your customer-facing hostname (e.g., `composer.your-org.com`) points at the frontend host
- The backend hostname (e.g., `api.composer.your-org.com`) points at the backend host
- Both have valid TLS certificates (Vercel + most container hosts handle this automatically)
- HTTP requests redirect to HTTPS

**Done when**: `curl -I https://api.composer.your-org.com/health` returns 200 with a valid certificate chain, and `https://composer.your-org.com` loads the Composer login page.

## Phase 2 — Configure environment variables

On Cloud Run the environment is declared in `deploy/cloudrun/backend.toml` and `frontend.toml` (plain values under `[env]`, Secret Manager references pinned to a version under `[secrets]`) and applied whole by every release; change it by pull request, not on the service. Outside Cloud Run, set the following on the backend host's environment. Anything marked **required** must be set; anything marked **recommended** has a sensible default but you almost always want to override it.

### Required — application

```bash
DATABASE_URL=postgresql://user:pass@host/composer  # 1.1 above
JWT_SECRET=<openssl rand -hex 32>                  # session signing
ENCRYPTION_KEY=<openssl rand -base64 32>           # secrets at rest (AES-256-GCM); base64 of 32 bytes
ENVIRONMENT=production                             # disables dev-mode auth fallback
COMPOSER_DEPLOYMENT_MODE=standalone                # or 'embedded' if running inside IE
```

### Required — at least one LLM provider

```bash
ANTHROPIC_API_KEY=sk-ant-...
# or any of: OPENAI_API_KEY, GOOGLE_API_KEY, GROQ_API_KEY
```

These can be added after deployment via the admin UI (Admin → Models & keys → API keys), but at least one must be set or admins can't run a smoke test.

### Recommended — SSO

```bash
SSO_ENABLED=true
SSO_AZURE_AD_TENANT_ID=...
SSO_AZURE_AD_EXPECTED_AUDIENCE=...
```

These are the backend variables. The frontend (NextAuth) needs its own `AZURE_AD_CLIENT_ID`, `AZURE_AD_TENANT_ID`, `AZURE_AD_CLIENT_SECRET` and `NEXT_PUBLIC_AZURE_SSO_ENABLED`; see [azure-sso.md](azure-sso.md) for both sets and a known build-time gap. Set even if you're rolling out SSO post-launch — turning it on is a settings change, not a redeploy.

### Recommended — observability

```bash
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=lsv2_pt_...
LANGCHAIN_PROJECT=composer-production-${customer}
LANGCHAIN_ENDPOINT=https://api.smith.langchain.com
```

### Recommended — sweeper tuning

```bash
EXECUTION_MAX_RUNTIME_SECONDS=1740    # active attempt: positive; default 29 minutes
EXECUTION_SHUTDOWN_GRACE_SECONDS=30   # 1–60 seconds; runtime + grace must be <= 1800
ORPHANED_RUNNING_GRACE_SECONDS=120    # positive lease-less claim grace, measured from runningSince
APPROVAL_WAIT_TIMEOUT_HOURS=0         # disabled; positive hours opt into deployment-wide expiration
EXECUTION_SWEEPER_INTERVAL_SECONDS=300 # default 5min in-process fallback loop; set to 0 on Cloud Run
```

The three timing settings above separate active processing from durable lifetime. Runtime must be positive; shutdown grace must be 1–60 seconds; their sum must not exceed 1800 seconds. Both the Cloud Tasks dispatch deadline and the processing lease derive from that sum (1770 seconds by default). Orphan grace must be positive and applies only to attempts with no lease, using `runningSince`, never the months-old execution's `startedAt`. A valid live lease takes precedence over execution age. Approval resumes start a fresh attempt; approval waits hold no live compute and may last months when retention permits.

On Cloud Run, set `EXECUTION_SWEEPER_INTERVAL_SECONDS=0` and let the `composer-sweep` Cloud Scheduler job (provisioned in Phase 1.2, `POST /internal/sweep` every 5 minutes) do the sweeping instead — the in-process loop requires `--no-cpu-throttling`, which is no longer part of the deploy config (see [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md)). The in-process loop only stays useful for local development or a non-Cloud-Run host without a scheduler equivalent.

`POST /internal/sweep` reports successful conditional failures as `orphaned_running` and `leases_expired`, alongside `approvals_expired` and `events_deleted`; a failed sweep component returns `null`. The response names describe terminal failure counts. **Automatic lease replay has been removed**: an expired attempt fails with `lease_expired`, and an orphan fails with `orphaned_running`, without enqueueing work that could repeat external side effects. Inspect failures before explicitly starting any replacement execution. Cooperative cancellation is terminal; already-started external operations may finish, and ordinary approval resume rejects canceled executions. Durable checkpoint/write/state data remains until explicit deletion or its retention policy removes it.

Approval expiration is disabled by default (`APPROVAL_WAIT_TIMEOUT_HOURS=0`). A positive value opts the entire deployment into approval expiry; it is independent of the emailed link's 72-hour default TTL and of the 29-minute processing budget.

### Recommended — rate limits (defaults are fine for most deployments)

```bash
RATE_LIMIT_EXECUTIONS_PER_MINUTE=30
RATE_LIMIT_API_RUN_PER_MINUTE=60
RATE_LIMIT_LOGIN_PER_MINUTE=10
```

The complete list of supported variables is in [`../../.env.example`](../../.env.example). Each is documented inline.

**Done when**: `/health` returns 200 and the response body shows the deployment mode, environment, and version you expect.

## Phase 3 — Run migrations + seed templates

Migration application was a hard prerequisite in Phase 1.1a, before backend startup and scheduler enablement. This phase verifies the already-applied schema and seeds templates; if the schema check fails, stop the new backend and pause its scheduler targets, then return to Phase 1.1a.

```bash
# Confirm the prerequisite completed against the intended database (direct, non-pooler URL)
uv run alembic current    # must print the head revision (compare with `uv run alembic heads`)

# Seed the 21 reference templates (idempotent — safe to re-run)
uv run python -m scripts.seed_templates
```

If `alembic upgrade head` fails because the database is read-only or hangs on a lock, the connection string is wrong — use the direct (non-pooler) URL for migrations; Neon often has a separate `POSTGRES_URL_NON_POOLING` for migrations vs. `POSTGRES_URL` for app traffic.

If template seeding fails on Windows (cp1252 encoding errors), run with `PYTHONIOENCODING=utf-8` set.

**Done when**: `SELECT count(*) FROM workflows WHERE is_template = true` returns 21 (the number of templates `scripts/seed_templates.py` defines, or your customised count).

## Phase 4 — First admin user

Standalone deployments:

1. Sign up via `https://composer.your-org.com/auth/register` with the admin's email and a strong temporary password.
2. Promote that user to admin via the SQL in [admin-operations.md](admin-operations.md). You don't have an admin yet, so this is a direct DB operation — that's expected.
3. Sign out and sign back in. The admin nav appears.
4. Rotate the password to something the human will remember.

Azure SSO deployments:

1. Sign in via `https://composer.your-org.com/auth/sso-callback` with the admin's Azure AD account.
2. The first SSO sign-in auto-creates the user with `member` role.
3. Promote via SQL as above.
4. Subsequent admins are promoted via the admin UI (Admin → Users → role toggle).

**Done when**: the admin can see Admin → Users, Admin → Models & keys, Admin → Tools & MCP in the left nav.

## Phase 5 — Configure LLM provider keys

Walk through [llm-keys.md](llm-keys.md) for each provider you intend to enable. For each:

1. Admin → Models & keys → API keys → Add → paste the key → save.
2. Click **Test** on the row to confirm the key works (issues a 1-token call).
3. Admin → Models & keys → Models → for each model the customer's workflows will use, click **Verify**. Models that fail Verify are auto-disabled and won't appear in designer dropdowns.

If you've also set the keys as backend env vars (Phase 2), the `composer keys sync --target vercel` CLI keeps the two in sync — see [llm-keys.md](llm-keys.md). Otherwise the Postgres-stored value is authoritative.

**Done when**: Admin → Models & keys → Models shows at least one verified model, with `verificationStatus=ok`.

## Phase 6 — Configure SSO (if not done in Phase 1)

Walk through [azure-sso.md](azure-sso.md). End state:

- Azure AD app registered with the right reply URLs
- `SSO_ENABLED`, `SSO_AZURE_AD_TENANT_ID` and `SSO_AZURE_AD_EXPECTED_AUDIENCE` set on the backend, and the `AZURE_AD_*` variables on the frontend
- A test sign-in from a non-admin Azure account succeeds and creates a `member` user
- The admin UI shows the new user

**Done when**: a clean-slate test user can sign in via SSO and reach the runs page.

## Phase 7 — Wire monitoring + alerting

Walk through [monitoring.md](monitoring.md). Minimum viable monitoring:

- **External uptime monitor** hitting `/ready` every minute (`/health` is only process liveness; `/ready` also checks the database and schema) from at least three regions, with an alert to a paged channel on 3 consecutive failures.
- **Backend log shipping** to your aggregator (CloudWatch, Datadog, Loki, Vercel logs — whichever).
- **LangSmith trace count check** — if traces stop appearing for 30 minutes during expected traffic, paged alert.
- **Postgres connection pool alarm** at 80% of the plan limit.
- **Sweeper alarm**: on Cloud Run, alert on the `composer-sweep` Cloud Scheduler job's failure rate (Scheduler → job → executions) rather than a boot log — the sweeper runs as a real inbound request (`POST /internal/sweep`) on a fixed interval, not an in-process loop. On a non-Cloud-Run host still running the in-process fallback (`EXECUTION_SWEEPER_INTERVAL_SECONDS > 0`), watch for "execution_sweeper: started" once at boot and "execution_sweeper: marked N/M ..." periodically instead.

**Done when**: you can see the probe in the monitor, the backend logs in your aggregator, and a deliberately failing probe triggers the paged alert.

## Phase 8 — Production smoke test

Complete the canonical smoke test before declaring "we're live":

1. Sign in as a non-admin test user.
2. Open `/designer/templates` and clone "Example 1: Simple Agent".
3. Click Save → Run Draft → enter the default question → run. Watch the execution panel show:
   - `workflow_started` event
   - `node_started` for the agent node
   - `node_completed` with the agent's response
   - `workflow_completed`
4. Cross-check: `GET /executions/{id}` returns `status=completed` with the same output.
5. (LangSmith) Open the LangSmith project and confirm the trace appears.
6. As an admin, verify the run shows up in `/admin/workflows` (global feed).
7. Publish the workflow → generate an API key → call the external invoke:

```bash
curl -X POST "https://api.composer.your-org.com/api/run/example-1" \
  -H "Authorization: Bearer ck_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"input": {"question": "smoke test"}, "sync": true}'
```

The response should be a 200 with the agent's output, in under 30 seconds.

**Done when**: every step above passes on the first try.

## Phase 9 — Document the deployment

The GCP backend runs as a single Cloud Run container. It has no telemetry sidecar and needs no Google Telemetry API roles (the OpenTelemetry export was removed 2026-11-30, ADR-0039); logs go to stdout and Cloud Logging.

Update your internal documentation with:

- **Deployment URL** (frontend + backend)
- **Region**
- **Backend host platform** + the project / app id within it
- **Database** connection string (without the password) and host's project id
- **Vercel project id**
- **LangSmith project name**
- **Monitor configuration link**
- **The names of the two admin users** (primary + backup)
- **The runbook owner** (who responds to a Sev-1 paged alert)

This is what your incident-response team needs to know when the deployment misbehaves at 2 a.m. Without this, the first 30 minutes of every incident is just figuring out what's where.

**Done when**: a different engineer (one who didn't deploy it) can find every artefact above starting from the runbook entry alone.

## Phase 10 — Hand over to operations

If you're not the team that will operate the deployment:

- Walk the operations team through every section above
- Run a Sev-3 simulation: file a ticket, escalate it, confirm the response cadence works
- Run a partial DR drill: read [disaster-recovery.md](disaster-recovery.md), verify the team knows how to restore from backup
- Confirm the team has admin access (each person; not via shared credentials)

**Done when**: the operations team has a written sign-off that the deployment is theirs to operate, with clear escalation back to engineering for code-level issues.

## Going live

Once Phases 0–10 are complete, the deployment is ready for production traffic. Communicate the go-live date to the customer per the contract.

After go-live:

- **Hour 1**: watch the backend logs + LangSmith trace volume. Expect a small surge as the customer kicks tires.
- **Day 1**: review the execution success rate. Anything failing systematically? Investigate.
- **Week 1**: run the [disaster-recovery.md](disaster-recovery.md) full drill. You want to know the recovery path works before you need it.
- **Month 1**: run the [scaling.md](scaling.md) capacity review. Adjust the backend replica count + Postgres plan as needed.

## Checkpointer (since phase 5)

Graphs checkpoint with the official `langgraph-checkpoint-postgres` saver, whose tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) come from Alembic revision `0004_langgraph_saver_tables`. The old Prisma tables (`langgraph_checkpoints`, `langgraph_checkpoint_writes`), the copy tool and the deploy guard were removed in phase 7 by `0006_drop_legacy_tables`, which refused to run while an active run still had its newest checkpoint only in the old tables.

### Resume failure codes

- `checkpoint_missing`: a resume found no saved state for the run. The run fails closed instead of restarting from scratch.
- `checkpoint_incompatible`: the workflow was edited while the run was paused, and the edit changed which paths a step waits for, so the run's saved progress cannot be carried over; or the run was paused before ADR-0040 while a step that now waits for all of its paths was mid-wait (some of its paths had reached it and others had not, or all had but it was still about to run again). The run fails closed (it is not completed) and the user is told to start a new run; there is nothing to recover. Reordering edges is not such a change. Before deploying ADR-0040, run `python -m scripts.report_step_barriers` (read-only, with `DATABASE_URL` set to production) to see which workflows change behaviour, which steps now wait, which become refused or runnable, and how many runs are paused at an approval on each affected workflow.
- `checkpoint_sync_failed`: reading the run's saved state failed at the start of a resume. The graph did not run and the state is intact. Fix the cause (database reachability), then start a new run or re-queue it.

Other failure codes a run or attempt can carry: `execution_error` (an executor failed), `execution_timeout` (the attempt exceeded `EXECUTION_MAX_RUNTIME_SECONDS`), `lease_expired` and `orphaned_running` (set by the sweeper; see [incident-response.md](incident-response.md)). Attempt rows can also end with `closed_by_reconciliation` (see the 0005 rollback notes below).

Validation failures are not run failure codes: a workflow with a missing required branch (for example an approval without a `rejected` edge) or a step whose parallel and alternative inputs cannot be waited for (`join_mixed_inputs`) saves with a warning but is refused with HTTP 422 on run, publish, admin promote, external invoke (`POST /api/run/{slug}`) and resume.

The startup probe on the live service is the default TCP probe on port 8080, not `/ready`. An old revision therefore still starts and serves on a database already at 0004; only its `/ready` reports a schema mismatch, which is expected during a rollback. Do NOT switch the startup probe to `/ready` while a rollback or a mixed-version window is possible: the old revision would fail its probe and never take traffic.

Startup budget: the SQLAlchemy connect retry and the saver pool open retry run in series at boot, about 21 s worst case with the defaults. The saver schema check is bounded by `CHECKPOINTER_POOL_TIMEOUT_SECONDS` (10 s), and every database-facing startup step (both of those, the listener setup and the LLM key sync) runs under one deadline, `STARTUP_TIMEOUT_SECONDS` (60 s), after which startup raises and Cloud Run starts another instance; cancelling a query on a connection that stopped answering adds up to about 10 s. Keep the deadline well under the 240 s TCP startup probe, and keep it above the retry budget, before tightening any startup probe or timeout. Every connection also carries libpq `connect_timeout`, TCP keepalives and `tcp_user_timeout` (`src/db/libpq.py`), so a silent peer cannot hold a connection for the kernel's ~15 minute retransmission timeout.

### Notifications and connections

- LISTEN for live WebSocket updates uses one lazy connection per process on the direct (non-pooler) Neon endpoint. `DATABASE_DIRECT_URL` is optional; when unset it is derived from `DATABASE_URL` by removing `-pooler` from the host's first label (what the deploy workflow's `sed` does). The connection opens when the first WebSocket watches and closes `EVENT_LISTENER_IDLE_CLOSE_SECONDS` (default 30) after the last one leaves, so it never keeps Neon compute awake. NOTIFY goes through the normal pool.
- Before phase 5, LISTEN went through whatever `DATABASE_URL` pointed at, which in production is the pooler host; Neon documents that LISTEN does not work through its PgBouncer transaction-mode pooler, so live updates probably fell back to the 15 s poll (not confirmed against production). After phase 5 they should arrive within seconds; verify on a run page after the first deploy.
- Saver pool: its own `psycopg_pool` (`CHECKPOINTER_POOL_MIN_SIZE`=1, `CHECKPOINTER_POOL_MAX_SIZE`=5, `CHECKPOINTER_POOL_TIMEOUT_SECONDS`=10) on the pooler host with `prepare_threshold=None`. Budget per instance: SQLAlchemy 5+5, saver 5, so at most 15 pooler connections (45 at 3 instances) and 1 direct connection (3 at 3 instances), plus one-shot direct connections during deploys. Escape hatch: `CHECKPOINTER_USE_DIRECT_ENDPOINT=true` points the saver pool at the direct endpoint without a code change.
- Never run `AsyncPostgresSaver.setup()`; the saver's tables are Alembic revision 0004, and the app checks the saver schema version at startup.
- Never point a 2 s Cloud Run startup probe at `/ready`. Occasional Neon cold-start 503s from `/ready` are accepted; a short probe would turn them into restart loops.

## Deploy flow

Production releases are keyless, gated and reversible (ADR-0045). The workflow is `.github/workflows/deploy-gcp.yml`. One-time setup (Workload Identity Federation, identities, GitHub environments, the smoke account) is in [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md#step-5--keyless-deploys-github-actions); none of this works until that bootstrap is done.

### How a release flows

A release starts when **CI finishes successfully for a push to `main`** (`workflow_run`), or when you dispatch the workflow by hand with a commit SHA. Every commit on `main` releases, docs-only commits included. Only one release runs at a time and none is cancelled midway; a newer pending run replaces an older pending one, and a commit that is no longer the head of `main` is skipped.

| Job | Identity / environment | What it does |
|---|---|---|
| `verify` | none (no cloud access) | Confirms the CI run succeeded for a push to this repository's `main` and that the commit is `main`'s head (manual runs: the commit is on `main` and has a successful CI run). |
| `build` | `composer-builder`, `production-build` | Builds each image once from that commit, pushes it tagged by commit SHA (never `latest`) with SBOM and provenance attestations, then resolves the pushed image index to its single `linux/amd64` image and scans that **runtime digest** with Trivy. Every later step deploys and verifies the runtime digest; the index digest is kept as the SBOM/provenance anchor. |
| `approve` | `production` (required reviewer) | Waits for a human. Holds no secrets and no cloud access. |
| `migrate` | `composer-migrator`, `production-migrate` | Reads the Neon **direct** URL from the secret `composer-database-migrator-url`, checks the database state, runs `alembic upgrade head`, then `python -m src.db.migration_status` to prove the database is at the code's head. A manual dispatch of an older commit may meet a newer schema; it then skips migrations and records a warning, unless the rollback would cross a contract step, which fails the job (see "The database during a rollback" under [Rollback](#rollback)). |
| `release` | `composer-deployer`, `production-deploy` | `python3 -m src.release.cloudrun release`: canary deploy, smoke tests, traffic shift, automatic rollback (below). |

The release runs from this commit's checkout, so the code, the migration and the service configs in `deploy/cloudrun/backend.toml` and `frontend.toml` always match.

### Approving a release

Open the workflow run (Actions → Deploy to production). The `build` job's summary ("Up for approval") shows the commit the images were built from, the `main` commit the release configuration comes from, and, for the backend and frontend, the scanned runtime image (what Cloud Run will run) and the index it came from (where the SBOM and provenance live); its Trivy reports are the `release-trivy-reports` artifact. Check that the commit is the one you expect and the scan is clean, then use Review deployments → `production` → Approve. Rejecting stops the release before anything touches the database. The approval times out; dispatch again if it lapses.

**Re-runs are refused.** `migrate` and `release` fail on any re-run attempt, because re-running one job would reuse an earlier run's approval and outputs. Every release, including a retry, is a new dispatch with the commit SHA, through verification and approval again.

### What the release does

For the backend, then the frontend:

1. Records the revision serving 100% of traffic (the rollback target). If traffic on a service is already **split**, the release refuses to start: an earlier release or an operator is mid-change (see [When a release fails mid-way](#when-a-release-fails-mid-way)).
2. Deploys a candidate revision with `--no-traffic` and the tag `c-<first 12 characters of the SHA>`, from the complete declarative config in one `gcloud run deploy`. Nothing configured by hand on the service survives; production settings change by pull request in `deploy/cloudrun/*.toml`. Secrets are pinned to version numbers, and the services run as `composer-backend-runtime` and `composer-frontend-runtime`.
3. Registers the candidate and its tag for cleanup, then verifies Cloud Run recorded exactly the scanned runtime image, by full reference (`spec.containers[0].image` and `status.imageDigest`). Why the runtime digest and not the index: Buildx pushes an OCI index whenever it attaches an SBOM or provenance, and Cloud Run resolves an index to its `linux/amd64` image and records that image's digest. `src/release/digest.py` picks that image in the `build` job, after checking the index bytes it read hash to the digest Buildx reported, and fails closed unless there is exactly one `linux/amd64` image. The 2026-12-18 first keyless canary deployed the index digest and was refused here.
4. Smoke-tests the candidate's tag URL. Backend: `GET /ready`, `POST /auth/login` with the dedicated non-admin smoke account, `GET /auth/me`, `GET /workflows`. Frontend: `/login` returns 200 and carries the Content-Security-Policy header.
5. Shifts traffic 5%, then 25%, then 100%, probing the **public** URL during an observation window (120 s by default) at each step with liveness (`/health`) and the authenticated reads; not `/ready`, because the previous revision shares that URL and its `/ready` is 503 once the schema moved past it. The frontend shifts only after the backend has been promoted.

### Reading the release summary and evidence

- **Job summary** (bottom of the run page): the "Approved release" table (commit, runtime images and their indexes, who started it) and the "Release record" table: commit, database revision, actor, run link, outcome, whether production traffic was restored and whether candidate-tag cleanup completed, and per service the runtime image, index digest, candidate revision, rollback target, traffic steps completed, whether it was restored and whether its tag was removed. A failure adds a "Failure" row with the reason, and a failed tag removal its own row.
- **`release-evidence` artifact** (`release-evidence.json`, kept 400 days): the same facts as JSON, including each candidate's Cloud Run conditions when it failed. `outcome` is `promoted`, `rolled_back` (traffic restored and every candidate tag removed), `rolled_back_cleanup_incomplete` (traffic restored, but a candidate tag URL is still live: remove it, below), `rollback_failed` (traffic could not be restored: act at once, see break-glass), `rollback_interrupted` (a second cancel or an unexpected error cut the rollback short: check both services' traffic and tags by hand at once) or `not_started` (refused before any candidate was deployed, for example because traffic was already split). `traffic_restored` and `cleanup_complete` report the two halves separately. Once a rollback starts, the release ignores further cancel signals so it can finish.

### Automatic rollback

Any failure after the first revision is deployed (a failed deploy, a wrong digest, a failed smoke test, a failed probe during the shift) restores **both** services to their recorded revisions at 100% and fails the workflow. A service whose traffic never moved is left alone (no `update-traffic` call); a restored one is re-read to prove it serves 100% on its old revision. Every candidate tag the release created is then removed, found from the live service rather than from bookkeeping, so a deploy that failed part-way loses its tag too. The database is not touched: migrations are expand-only, so the previous revision keeps working on the new schema. If a migration or an earlier job fails, no revision has been deployed and the old one keeps serving.

### Migrations are expand-only

The previous revision serves on the new schema throughout a release and after a rollback, so every migration must be backward compatible: add columns and tables, do not remove or rename what the running revision uses. `tests/unit/test_migration_policy.py` refuses a destructive upgrade unless the revision declares `CONTRACT_STEP = "<what is removed>; unused since <release>"`; ship the contract step in a later release, after no running revision needs the old shape. The same marker blocks any later rollback to code older than that revision. Every revision after `0008` must also classify itself: exactly one of `EXPAND_ONLY = True` or `CONTRACT_STEP` (see "Writing a migration" in [getting-started.md](../getting-started.md#writing-a-migration)); CI fails otherwise, and a rollback across an unclassified revision is refused like one across a contract step. **Production is never downgraded.** `alembic downgrade` stays a development tool; a bad migration is fixed forward with a new revision, or in the worst case recovered by point-in-time restore ([disaster-recovery.md](disaster-recovery.md)).

`src/db/migrations/env.py` takes an advisory lock so two migrations cannot run at once, and bounds the run: it waits at most 120 s for the lock (`advisory_lock_wait`), sets `lock_timeout` to 10 s for the DDL and `statement_timeout` to 10 min. A failure there stops the release safely; dispatch it again. The workflow does not pass overrides: a migration known to need longer is run by hand first, through the migrator's direct endpoint, with `alembic -x key=value upgrade head` (for example `-x statement_timeout=30min`). An unknown key is refused, so a typo cannot silently keep the default.

## Rollback

Prefer rollback over forward-fix during an incident, then investigate calmly. In order of preference:

1. **Automatic.** A release that fails restores the previous revisions by itself. Check the release summary shows `rolled_back`.
2. **Dispatch an older tested commit.** Actions → Deploy to production → Run workflow, with the full 40-character SHA of an earlier commit on `main` that passed CI. It goes through the same verification, build, approval, migrate, canary and checks, and leaves a release record. This is the normal manual rollback (see the note on the database below). Only the **images** come from the older commit: the release configuration (`deploy/cloudrun/*.toml`, pinned secret versions, CORS origins) and the release tooling come from `main` as verified, so a rollback never brings back a rotated (possibly leaked) secret version. If the older code needs a setting `main` has since removed, its candidate fails its checks and nothing changes.
3. **Break-glass: move traffic by hand.** When Actions or WIF is unavailable:

   ```bash
   gcloud run revisions list --service=composer-backend --region=us-central1
   gcloud run services update-traffic composer-backend --region=us-central1 \
     --to-revisions=<previous-revision>=100
   # repeat for composer-frontend if it was released too
   ```

   Roll the frontend back with the backend only if the release changed the API contract. Record what you did in the incident notes, then fix the cause and release normally.

**The database during a rollback.** Rolling back the image never rolls back the database. An older commit usually does not know the newest Alembic revision; the `migrate` job sees that (state `newer`), skips migrations, records a warning in the summary, and tells the release so. Only a manual dispatch may do this: an automatic release that meets an unknown revision fails before deploying. It is safe only because the revisions in between are expand-only, so older code runs on the newer schema, and the workflow checks that rather than assuming it. Before anything deploys, `migration_status --allow-newer` runs the contract guard (`src/db/rollback_guard.py`) against `main`'s revision history. It walks from the database revision down to the target commit's head and **refuses the rollback if any revision in between declares `CONTRACT_STEP`**, printing `Rollback refused:` with each blocking revision and its description. It also refuses when a revision in between declares neither `EXPAND_ONLY = True` nor `CONTRACT_STEP` (only `0001`–`0008` may, being older than the rule), and when it cannot prove the history linear and complete: several heads, a merge or branch point, a missing or duplicated revision, a target head that `main` does not know or that is not an ancestor of the database revision, or a malformed marker. The `migrate` job then fails, so the `release` job never starts: no candidate revision, no traffic change. There is no flag to skip the guard. If it refuses, do not try to work around it: roll forward with a fix, or restore the database from a point in time before the contract step ([disaster-recovery.md](disaster-recovery.md)) and only then deploy the older image. Today the one contract step in the history is `0006_drop_legacy_tables`, so any commit whose head is older than 0006 is refused. The older candidate's `/ready` truthfully reports `schema: mismatch` (503); the release accepts exactly that answer (database and runtime ready, schema mismatch) and only when the `migrate` job proved the schema is newer. While traffic is split, the release probes the public URL with `/health` and authenticated reads, never `/ready`, because the revision not yet replaced shares that URL. Do not make `/ready` the Cloud Run startup probe.

### When a release fails mid-way

- **Rolled back cleanly** (`rolled_back`): production is on the old revisions at 100% and no candidate tag URL is left. Read the failure row, fix, and release again. The candidate revision itself lingers with no traffic; its conditions are in the evidence.
- **Rolled back, cleanup incomplete** (`rolled_back_cleanup_incomplete`): production is on the old revisions at 100%, but a candidate is still reachable at its `c-<sha12>` tag URL. Remove only the tag, which changes no traffic: `gcloud run services update-traffic <service> --region=us-central1 --remove-tags=c-<sha12>`, then confirm with `gcloud run services describe <service> --region=us-central1 --format='yaml(status.traffic)'` that the old revision still has 100% and the tag is gone.
- **Traffic is split** (a run was cancelled or killed mid-shift, or `rollback_failed`): the next release refuses with "traffic is split". Look at `gcloud run services describe <service> --region=us-central1 --format='yaml(status.traffic)'`, decide which revision should serve, and set it with `update-traffic --to-revisions=<rev>=100` for **each** service. Then dispatch a release. Do not delete the candidate before you have read its conditions in the evidence or `gcloud run revisions describe`.
- **Migration job failed:** nothing was deployed. Fix and dispatch again; the upgrade is idempotent and each revision runs in one transaction. Locks that time out (10 s) mean a writer held a table: dispatch again.
- **Approval or build failed:** nothing was deployed or changed.

### Break-glass access

Normal operation needs no human cloud credentials. If the pipeline is unavailable and you must act (revoke traffic, deploy a known-good revision), do it as a project Owner with your own gcloud login, use the narrowest command (`update-traffic`, `services update-traffic`), and write down what you did and why. Never create a service-account key for this; if WIF is the broken part, disable the provider rather than working around it ([incident-response.md](incident-response.md#a-deploy-credential-or-the-release-pipeline-is-compromised)).

### Other failure modes

| Failure mode | Rollback path |
|---|---|
| Backend won't start / crashes on boot | The candidate fails its checks and the release rolls back by itself. If a bad revision is already serving, dispatch an older commit or shift traffic as above. |
| Database migration applied something destructive | Restore from PITR to a pre-migration timestamp ([disaster-recovery.md](disaster-recovery.md)); fix the migration in code with a new revision; release. The expand-only policy and `CONTRACT_STEP` check exist to stop this. |
| Frontend renders white screen after deploy | Shift `composer-frontend` traffic to the previous revision (`gcloud run services update-traffic composer-frontend --to-revisions=<previous-rev>=100 --region=<REGION>`). On the alternate Vercel path, roll back the Vercel deployment (one click in the Vercel UI). |
| Auth misconfigured (nobody can sign in) | Settings are in `deploy/cloudrun/*.toml` and Secret Manager: fix by pull request and release, or shift traffic back. |
| Encryption key rotated incorrectly (existing secrets unreadable) | Restore database from backup, restore prior encryption key, retry rotation more carefully. **The key is more important than any single secret encrypted with it** — never rotate without a tested restore plan ([secrets.md](secrets.md#credential-inventory-and-rotation)). |

### Historical notes: rolling back across older migrations

The sections below record how earlier migrations were handled before the expand-only release flow. They describe `alembic downgrade` commands that are **not** part of a production release now (production is never downgraded, above); keep them for reading a database or image from that period, and for a deliberate break-glass recovery. The lock timeout in the Insights notes was 5 s then; it is 10 s now.

### Rolling back across the Prisma removal (SQLAlchemy migration phase 6)

Phase 6 changed no production data: production was already past `0001_baseline` (at `0004_langgraph_saver_tables`), so its first phase 6 deploy ran `alembic upgrade head` as a no-op, apart from any newer revision that was pending. `_prisma_migrations` and the two old checkpoint tables stayed until phase 7 (see below). That made rollback simple:

- **Rolling back to a pre-phase-6 image is a Cloud Run revision swap with no database action.** Shift traffic to the previous revision (`gcloud run services update-traffic <BACKEND_SERVICE> --to-revisions=<previous-rev>=100 --region=<REGION> --project=<PROJECT>`). The old image still contains the Prisma client but never imports it. If the image is older than phase 7, follow [Rolling back across the phase 7 cleanup](#rolling-back-across-the-phase-7-cleanup-0006_drop_legacy_tables) first.
- **Re-running a pre-phase-6 deploy workflow does not work:** since `0005` it fails at `alembic upgrade head`, and since phase 7 `_prisma_migrations` is gone too. Never re-run one; swap the Cloud Run revision instead.
- **Once a later revision reaches production** (for example `0005_execution_attempts` from the telemetry work), rolling back the image does not roll back the database. An image whose Alembic head is older than the database reports `/ready` 503 with `schema=mismatch`, but it keeps serving traffic, because the live startup probe is TCP on port 8080 and not `/ready`. An old deploy workflow run against that database fails closed at `alembic upgrade head` (the database's revision is not in the old checkout's history), so the deploy stops before `gcloud run deploy`. To redeploy an old build in that state, do it as a Cloud Run revision swap, not by re-running the old workflow.

### Rolling back across the execution-attempts migration (`0005_execution_attempts`)

Rolling the image back from a build whose head is `0005_execution_attempts` to one whose head is `0004_langgraph_saver_tables` is a Cloud Run revision swap; the database stays at 0005. Know three consequences:

- **`/ready` reports `schema=mismatch` (503) while traffic still flows.** The old image's Alembic head (0004) is older than the database's (0005), so the readiness check fails, but the live startup probe is TCP on port 8080, so the revision keeps serving. Do not treat the 503 as an outage signal in this state, and do not gate the swap on it.
- **Open attempts can be left behind.** The 0004 image does not know about `execution_attempts`. It cancels, lease-fails or otherwise ends executions without closing their attempt rows, so an execution is `completed`, `failed` or `canceled` while its attempt keeps `ended_at IS NULL` and the UI shows it as "In progress" forever. The 0005 image repairs this on its own: every `POST /internal/sweep` runs a reconciliation step that closes any open attempt whose execution is already terminal, in one guarded `UPDATE`. It sets `ended_at` to the execution's `completed_at` (or now), `result` from the execution's status, and `failure_code = 'closed_by_reconciliation'`. It is idempotent, never touches the attempt of a running or waiting execution, and runs in its own short session. After rolling forward again, wait for one sweep (or call the endpoint) and the history is consistent. While the 0004 image is live nothing runs this step, so attempts stay open until you roll forward.
- **The 0005 downgrade refuses while history exists.** `alembic downgrade 0004_langgraph_saver_tables` fails if `execution_attempts` has any rows or any `workflow_executions.pending_attempt_approval_id` is set, and the error states the counts. To proceed deliberately: export `execution_attempts` first (for example `\copy execution_attempts TO 'attempts.csv' CSV HEADER`), then `TRUNCATE execution_attempts;` and `UPDATE workflow_executions SET pending_attempt_approval_id = NULL;`, then run the downgrade. Prefer leaving the database at 0005 and swapping only the image.

### Rolling back across the phase 7 cleanup (`0006_drop_legacy_tables`)

1. **Why it matters.** Images built before phase 7 read the old checkpoint tables on every resume and every delete. Without them, a resume fails the run with `checkpoint_sync_failed` and a delete returns HTTP 500.
2. **Order: the downgrade first, then the image.** From a checkout of the phase 7 merge commit (`882cdb1`, or any later commit whose Alembic head is `0006_drop_legacy_tables`, because the downgrade runs from the revision file that is being undone), with the direct `DATABASE_URL` (same `gcloud secrets ... | sed 's/-pooler\././'` as above), run `uv run alembic downgrade 0005_execution_attempts`, and only then `gcloud run services update-traffic ...`. The new image never touches the old tables, so the downgrade is safe while it still serves.
3. **What the downgrade does.** It recreates the two tables EMPTY with their original DDL and restores no data. It does not recreate `_prisma_migrations`.
4. **Old deploy workflows.** Re-running a pre-phase-7 deploy workflow against a database at 0006 fails closed at its guard step (exit 1; it prints `failed: ProgrammingError`, SQLAlchemy's wrapper for the missing table) before touching anything. After the downgrade it works again.
5. **Pre-phase-5 images are not supported** after phase 7: they use a checkpoint layout the current database has no data for. The one-off copy tool that moved runs between the old and new saver tables was removed from the code and survives only at commit `6ce5495`.
6. **If you forgot the downgrade:** run it at once. Runs that were resumed in between failed with `checkpoint_sync_failed`; their users start new runs.
7. **`0006` refusing during a deploy.** Revision 0006 refuses (nothing is dropped, the deploy stops before `gcloud run deploy`) while a queued, running or waiting_approval run has its newest checkpoint only in the old tables. The message names the execution ids and the copy tool at `6ce5495` (a checkout of that old commit, run against the direct `DATABASE_URL`; the tool is not in the current code). In practice this needs a database whose active runs were last checkpointed in the old tables, such as one restored from a pre-phase-5 backup. Prefer waiting for the active runs to finish or cancelling them, then re-run the deploy. The `0004` downgrade message's reference to `composer checkpoints copy` means that same tool at `6ce5495`; no such command exists in the current CLI (`composer` offers `migrate`, `reconcile`, `keys` and `watch`).

The general principle: **prefer rollback over forward-fix during an incident**. Forward-fix lengthens the customer-impact window. Get back to the last-known-good state, investigate calmly, then re-deploy.

### Rolling back across the Insights migration (`0007_llm_usage`)

`0007_llm_usage` adds the `llm_usage` table and two indexes on `workflow_executions`; it is additive, so rolling the image back to one whose head is `0006_drop_legacy_tables` is a Cloud Run revision swap with the database left at 0007. As with `0005`, `/ready` reports `schema=mismatch` (503) on the older image while traffic still flows. The older image ignores `llm_usage`; its rows are deleted with their runs.

- **The 0007 downgrade refuses while `llm_usage` has rows,** because nothing else records token counts. To go below `0007` deliberately: export the table (for example `\copy llm_usage TO 'llm_usage.csv' CSV HEADER` over the direct connection), run `TRUNCATE llm_usage`, then `uv run alembic downgrade 0006_drop_legacy_tables` from a checkout whose head is `0007_llm_usage`.
- **Migration locks.** `0007` holds locks on `workflows` and `workflow_executions` until its transaction commits, including two non-concurrent index builds on `workflow_executions`, so writes to runs wait for the whole migration (seconds at current size). A 5 s `lock_timeout` fails the deploy safely if a writer holds a lock, and re-running the deploy is fine.

### Rolling back across `0008_drop_workflow_id_idx`

`0008_drop_workflow_id_idx` only drops the single-column `workflow_executions_workflow_id_idx`, which 0007's `(workflow_id, started_at)` index made redundant (live in production since PR #68, 2026-12-02). Rolling the image back to a 0007 head is a revision swap with the database left at 0008; `/ready` reports `schema=mismatch` (503) on the older image while traffic still flows, and nothing breaks because the composite index serves the same lookups. Its downgrade rebuilds the index with a plain `CREATE INDEX` (a SHARE lock on `workflow_executions` for the build) and loses no data. The upgrade holds ACCESS EXCLUSIVE only for an instant, under the usual 5 s `lock_timeout`.

## Adjacent docs

- [postgres-setup.md](postgres-setup.md) — Phase 1.1
- [llm-keys.md](llm-keys.md) — Phase 5
- [vercel-setup.md](vercel-setup.md) — Phase 1.3
- [azure-sso.md](azure-sso.md) — Phase 1 / Phase 6
- [monitoring.md](monitoring.md) — Phase 7
- [admin-operations.md](admin-operations.md) — Phase 4 + ongoing
- [incident-response.md](incident-response.md) — what to do when go-live goes sideways
- [disaster-recovery.md](disaster-recovery.md) — backups + restore
- [observability.md](observability.md) — what to watch + how
- [scaling.md](scaling.md) — when to add capacity
- [`../saas/customer-onboarding.md`](../saas/customer-onboarding.md) — the customer-side timeline that pairs with this runbook
