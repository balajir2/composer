# GCP Cloud Run — Deployment Runbook

> **Maintained by:** Balaji Rajan (`balajirajan@gmail.com`)
> **Audience:** the engineer deploying Composer to Google Cloud Platform for the first time, plus anyone operating it day-to-day.
> **Project today:** `composer-497608` (region `us-central1`).

End-to-end recipe for running Composer on GCP. Cheapest possible setup that's still production-quality: Cloud Run (scale-to-zero default), Cloud Tasks + Cloud Scheduler for durable execution (ADR-0033), Secret Manager for secrets, Artifact Registry for images, Neon for Postgres. ~$0–5/month at evaluation volume; ~$25–35/month for always-warm production.

## Architecture

```
                 ┌─────────────────────────────┐
                 │  Browser                    │
                 └────────────┬────────────────┘
                              │ HTTPS + WSS
              ┌───────────────┴───────────────┐
              │                               │
              ▼                               ▼
  ┌──────────────────────┐       ┌──────────────────────┐
  │  Cloud Run service   │       │  Cloud Run service   │
  │  composer-frontend   │       │  composer-backend    │
  │  Next.js 15          │       │  FastAPI + WS        │
  │  256–512 MiB / 1 vCPU│       │  1 GiB / 1 vCPU      │
  │  scale-to-zero       │       │  scale-to-zero,      │
  │                      │       │  default CPU         │
  │                      │       │  throttling (no      │
  │                      │       │  --no-cpu-throttling)│
  └──────────────────────┘       └────────┬─────────────┘
                                          │  OIDC push (claim-and-run)
                                          ▼
                              ┌──────────────────────┐      ┌───────────────────────────┐
                              │  Neon Postgres       │◀─────│  Cloud Tasks queue        │
                              │  (free tier)         │      │  composer-executions      │
                              └──────────────────────┘      └───────────────────────────┘
                                          ▲                  ┌───────────────────────────┐
                                          └──────────────────│  Cloud Scheduler          │
                                             OIDC push        │  composer-sweep (5 min)   │
                                             (/internal/sweep, │  composer-poll-file-      │
                                              /internal/poll-  │  triggers (5 min)         │
                                              file-triggers)   └───────────────────────────┘

  Secret Manager      Artifact Registry      GitHub Actions
  (DATABASE_URL,      (composer/backend,     (build + push +
   JWT_SECRET,         composer/frontend     deploy on push
   ENCRYPTION_KEY,     images, tagged        to main)
   LLM keys, etc.)     by SHA + latest)
```

Cloud Tasks and Cloud Scheduler both push to the backend as real, OIDC-authenticated inbound HTTP requests (`POST /internal/claim-and-run`, `POST /internal/sweep`, `POST /internal/poll-file-triggers`) — this is what keeps a Cloud Run instance alive for the duration of an execution even at `--min-instances=0`, instead of relying on a detached background task that scale-to-zero could kill mid-flight (ADR-0033). Locally or in CI, none of this needs to be provisioned: `enqueue_execution()` falls back to in-process `asyncio` dispatch whenever `CLOUD_TASKS_SERVICE_ACCOUNT` is unset.

## Prerequisites

Already done (per the GCP one-time setup you executed previously):

- [x] GCP project `composer-497608` exists with billing linked
- [x] APIs enabled: `run`, `artifactregistry`, `secretmanager`, `cloudbuild`, `iam`, `iamcredentials`, `logging`, `monitoring`, `cloudtasks`, `cloudscheduler` (the last two back the durable-execution queue + sweep/poll jobs — see Step 2's "1a"/"3c"/"3d")
- [x] Artifact Registry repo `composer` in `us-central1`
- [x] Service account `composer-deployer@composer-497608.iam.gserviceaccount.com` with the four deploy roles
- [x] gcloud CLI installed + authenticated locally
- [x] Neon Postgres reachable via `DATABASE_URL` (the one you've been using locally)

Required to do this first deployment:

- [ ] Docker Desktop installed on your machine (for the first manual build) — verify with `docker --version`
- [ ] `.env` at the repo root populated with the secrets the bootstrap script will push (see the "Secrets" section below)
- [ ] Decision on a domain name (or skip and use `*.run.app` URLs)

## Step 1 — Populate `.env`

The bootstrap script reads from the repo-root `.env` and pushes those values to Secret Manager. The variables it looks for:

```bash
# Required
DATABASE_URL=postgresql://...                  # Neon connection string
JWT_SECRET=<openssl rand -hex 32>              # session signing
ENCRYPTION_KEY=<openssl rand -hex 32>          # secrets at rest (AES-256-GCM)
NEXTAUTH_SECRET=<openssl rand -hex 32>         # frontend session signing
ANTHROPIC_API_KEY=sk-ant-...                   # at least one LLM provider

# Optional — only push the ones you've signed up for
OPENAI_API_KEY=sk-...
GOOGLE_OAUTH_CLIENT_ID=...                     # Google Drive file trigger
GOOGLE_OAUTH_CLIENT_SECRET=...
GOOGLE_PICKER_API_KEY=...
GOOGLE_API_KEY=...
GROQ_API_KEY=gsk_...
TAVILY_API_KEY=tvly-...
FIRECRAWL_API_KEY=fc-...
LANGCHAIN_API_KEY=lsv2_pt_...
```

Anything missing in `.env` is skipped quietly (the script logs which were skipped). You can re-run the script to push more later.

**Note on `DATABASE_URL`** — Composer can use the *pooled* Neon URL for app traffic. If your Neon URL contains `channel_binding=require`, that's fine — Composer's psycopg 3 driver handles it.

## Step 2 — Run the first deploy

Apply `uv run alembic upgrade head` against the intended database **before** running the deploy script for this release (the GitHub deploy workflow does this automatically; use the direct non-pooler host). Alembic is the only migration tool: on an empty database revision `0001_baseline` creates the base schema, then the later revisions run. Confirm with `uv run alembic current` that it prints the head revision (`uv run alembic heads`): new code and workers require the columns and tables that revisions up to head create, for example the nullable `running_since` and `failure_code` columns (in the `0001_baseline` schema) and the `execution_attempts` table (`0005_execution_attempts`). There is no client to generate: the backend image contains no Prisma and no Node.js, and migrations are not run from it (it contains the `alembic` package and revisions, which `/ready` reads, but no `alembic.ini`; see the note in [production-deployment.md](production-deployment.md#phase-3--run-migrations--seed-templates)). Historical rows are preserved without backfill. New claims and approval resumes stamp fresh attempt timestamps; inspect legacy running rows without `runningSince` separately. See [production deployment order](production-deployment.md#phase-3--run-migrations--seed-templates).

The backend uses these three timing settings:

| Environment variable | Default | Constraint / purpose |
|---|---:|---|
| `EXECUTION_MAX_RUNTIME_SECONDS` | 1740 | Positive; active attempt runtime (29 minutes). |
| `EXECUTION_SHUTDOWN_GRACE_SECONDS` | 30 | 1–60 seconds; runtime plus grace must be at most 1800. |
| `ORPHANED_RUNNING_GRACE_SECONDS` | 120 | Positive; grace for a running attempt without a lease, measured from `runningSince`. |

The Cloud Tasks dispatch deadline and worker lease both derive from runtime plus grace (1770 seconds by default). The Cloud Run request timeout is an outer host limit; increasing it cannot extend the processing budget or make a one-hour Cloud Tasks delivery valid. Approval resumes receive a fresh budget. The durable thread may span months while waiting without a worker; retention and approval expiration govern that lifetime separately.

`APPROVAL_WAIT_TIMEOUT_HOURS=0` disables approval expiration by default. Operators may opt into a positive deployment-wide timeout; an expired email link does not itself expire the approval. Cancellation is terminal and cooperative, stopping after the current operation; already-started external side effects may finish. Checkpoints, pending writes, and state remain subject to retention, while ordinary resume rejects canceled executions.

The scheduler's `/internal/sweep` response uses `orphaned_running` and `leases_expired` for successful failure transitions (alongside `approvals_expired` and `events_deleted`; `null` means a component errored). Expired leases now fail with `lease_expired`; lease-less abandoned attempts fail with `orphaned_running`. **There is no automatic lease replay or enqueue from the sweeper.** Review failed attempts before manually starting replacements to avoid repeating external effects. Executor failures use `execution_error`; attempts that exceed the runtime budget use `execution_timeout`.

From the repo root:

```powershell
# Easiest — uses Cloud Run's auto-generated *.run.app URLs (no domain needed)
.\scripts\gcp-bootstrap.ps1

# Or with a custom domain (see Step 4 for the DNS records you'll need to add)
.\scripts\gcp-bootstrap.ps1 `
  -BackendDomain api.composer.example.com `
  -FrontendDomain composer.example.com
```

What it does (idempotent — safe to re-run any time):

1. Pushes every `.env` value to Secret Manager (creates new secrets the first time, adds a new version on re-run).
1a. Provisions the `composer-executions` Cloud Tasks queue and a shared OIDC service account (`composer-tasks@...`) used for both Cloud Tasks push delivery (`claim-and-run`) and Cloud Scheduler push delivery (`sweep`, `poll-file-triggers`) — ADR-0033/P1-2/P1-4.
2. Builds + pushes the backend and OTLP collector images to Artifact Registry, then validates the collector configuration.
3. Deploys `composer-backend` to Cloud Run, with `EXECUTION_SWEEPER_INTERVAL_SECONDS=0` (the in-process sweeper fallback loop is disabled — Cloud Scheduler drives sweeping instead) and the `CLOUD_TASKS_*`/`GCP_PROJECT_ID`/`GCP_REGION` env vars `enqueue_execution()` needs.
3a–3b. Grants the backend's runtime service account permission to enqueue Cloud Tasks and mint the OIDC token embedded in each task; grants the shared OIDC service account `roles/run.invoker` on the backend.
3c. Provisions the `composer-sweep` Cloud Scheduler job (`POST /internal/sweep` every 5 minutes — orphaned running attempts, opt-in approval expiration, expired leases, old `execution_events`). Lease expiry fails the attempt and never automatically enqueues replay.
3d. Provisions the `composer-poll-file-triggers` Cloud Scheduler job (`POST /internal/poll-file-triggers` every 5 minutes — Google Drive file-trigger polling).
4. Builds + pushes the frontend image with `NEXT_PUBLIC_COMPOSER_API_URL` baked in to point at the backend.
5. Deploys `composer-frontend` to Cloud Run.
6. Prints the two `*.run.app` URLs (or your custom domains).

First build takes ~3–5 minutes; subsequent re-runs are faster.

**Common flags:**

```powershell
.\scripts\gcp-bootstrap.ps1 -SkipSecrets  # only rebuild + redeploy; don't touch Secret Manager
.\scripts\gcp-bootstrap.ps1 -SkipBuild    # only redeploy the previously-built :latest images
```

## Step 3 — Smoke test

```powershell
$BackendUrl  = gcloud run services describe composer-backend  --region=us-central1 --format='value(status.url)'
$FrontendUrl = gcloud run services describe composer-frontend --region=us-central1 --format='value(status.url)'

curl "$BackendUrl/ready"
# Expect: {"status":"ready","components":{"database":"ready","schema":"current",...}}

start $FrontendUrl
# Browser opens; you can sign in with the credentials you registered locally
# (the DB is shared — your user already exists in Neon)
```

The very first request after a fresh deploy may take ~5–8 seconds while Cloud Run boots a new container instance. Subsequent requests are fast until the instance scales back to zero (~15 minutes of inactivity).

## Step 4 — Custom domain (optional but recommended)

Each Cloud Run service comes with a free `*.run.app` URL. Map a custom domain when you're ready:

### 4.1 — One-time domain verification

```powershell
gcloud domains verify your-domain.com
```

Browser opens; follow the prompt to add a TXT record to your domain's DNS. Once verified, every project under your Google account can map subdomains of that domain.

### 4.2 — Create the domain mappings

```powershell
gcloud run domain-mappings create `
  --service=composer-backend `
  --domain=api.composer.your-domain.com `
  --region=us-central1

gcloud run domain-mappings create `
  --service=composer-frontend `
  --domain=composer.your-domain.com `
  --region=us-central1
```

### 4.3 — Add DNS records

Both commands print CNAME records you need to add to your domain's DNS. Typically:

```
api.composer.your-domain.com   CNAME   ghs.googlehosted.com
composer.your-domain.com       CNAME   ghs.googlehosted.com
```

Add them, wait 1–10 minutes for propagation, then 15–60 minutes for Google to provision the TLS certificates.

### 4.4 — Re-deploy frontend with the new API URL

The frontend bakes `NEXT_PUBLIC_COMPOSER_API_URL` at build time. With a custom backend domain, re-run the bootstrap so the frontend image is built with the right URL:

```powershell
.\scripts\gcp-bootstrap.ps1 `
  -BackendDomain api.composer.your-domain.com `
  -FrontendDomain composer.your-domain.com `
  -SkipSecrets
```

Or set the `COMPOSER_API_URL` repository variable in GitHub (Settings → Variables → Actions) to `https://api.composer.your-domain.com` and push to `main` — GitHub Actions will rebuild + redeploy with the right URL.

## Step 5 — GitHub Actions CI/CD

After the first deploy works, hand subsequent deploys over to GitHub Actions. One-time setup:

### 5.1 — Create a JSON key for the deploy service account

```powershell
gcloud iam service-accounts keys create composer-deployer-key.json `
  --iam-account=composer-deployer@composer-497608.iam.gserviceaccount.com
```

This produces a JSON file in the current directory. **Treat it like a password** — don't commit it.

### 5.2 — Add it to GitHub

GitHub repo → Settings → Secrets and variables → Actions → New repository secret:

| Secret name | Value |
|---|---|
| `GCP_SA_KEY` | the full contents of `composer-deployer-key.json` |

Add repository variables (same page, "Variables" tab). The frontend build also reads an optional repository secret `GOOGLE_PICKER_API_KEY` (passed as the `NEXT_PUBLIC_GOOGLE_PICKER_API_KEY` build arg).

| Variable name | Value | Purpose |
|---|---|---|
| `COMPOSER_API_URL` | `https://api.composer.your-domain.com` (or the backend `*.run.app` URL) | Baked into the frontend image as `NEXT_PUBLIC_COMPOSER_API_URL`, **and** set as `BACKEND_PUBLIC_URL` on the backend Cloud Run service every deploy (used to build the links inside emailed approve/reject notifications — see `src/engine/approval_email.py`) |
| `CLOUD_TASKS_SERVICE_ACCOUNT` | `composer-tasks@composer-497608.iam.gserviceaccount.com` (created by the bootstrap script's step 1a) | **Required.** The workflow's preflight step fails the deploy when it is unset or empty, and a later step writes it onto the backend as `CLOUD_TASKS_SERVICE_ACCOUNT`, together with `GCP_PROJECT_ID` and `GCP_REGION`. `/internal/*` rejects every call without it and production refuses to start (`src/config_validation.py`) |
| `COMPOSER_FRONTEND_URL` | `https://composer.your-domain.com` (or the frontend `*.run.app` URL) | Set as `NEXTAUTH_URL` on the frontend Cloud Run service, **and** as `FRONTEND_URL` on the backend Cloud Run service every deploy (used to redirect reviewers after an emailed approve/reject link resolves — see `src/api/approval_email.py`) |

### 5.3 — Delete the local key file

```powershell
Remove-Item composer-deployer-key.json
```

The key is now only in GitHub Secrets where it belongs.

### 5.4 — Push a commit

Any push to `main` triggers `.github/workflows/deploy-gcp.yml`. It:

0. Only one deploy runs at a time (`concurrency: deploy-gcp-production`, no cancellation). Pushes that change only `docs/**`, root-level `*.md` files or `.github/ISSUE_TEMPLATE/**` do not trigger it (a Markdown file in a subfolder, such as `frontend/README.md`, still deploys).
1. Authenticates as `composer-deployer` using the JSON key.
2. Builds + pushes the backend image to Artifact Registry (tagged with the commit SHA + `latest`, with SBOM and provenance attestations), then fails early if the `CLOUD_TASKS_SERVICE_ACCOUNT` repository variable is unset. The frontend image is built after the backend deploys, because it bakes in the backend URL. The workflow does **not** build or update the `otel-collector` sidecar image; only the bootstrap script does.
3. Applies database migrations from the workflow's own checkout, against the direct (non-pooler) database URL: `uv run alembic upgrade head`, then `uv run alembic current`. Alembic is the only migration tool.
4. Deploys the backend (`gcloud run deploy --image=...`), re-sets `BACKEND_PUBLIC_URL`, `FRONTEND_URL` (when `COMPOSER_FRONTEND_URL` is set) and the Cloud Tasks env vars, and smoke-tests `GET /ready` (five attempts, five seconds apart). Then it builds and deploys the frontend (it depends on the backend so it picks up the right API URL), sets `NEXTAUTH_URL`, and finally updates the backend's `COMPOSER_FRONTEND_ORIGINS` CORS allowlist.
5. The live backend service uses the default TCP startup probe on port 8080 (not `/ready`) and `/health` for liveness; `/ready` is used by the deployment smoke test. Do not make `/ready` the startup probe while a rollback or mixed-version window is possible: an old revision on a migrated database reports a schema mismatch there. See the rollback runbook in [production-deployment.md](production-deployment.md).

You can also trigger manually via the Actions tab → Deploy to GCP Cloud Run → Run workflow.

## Step 6 — Going from scale-to-zero to always-warm

Default config is **scale-to-zero**: the container shuts down after ~15 minutes of inactivity, costs almost nothing, but first request after idle has a ~5–8s cold start.

For production traffic, flip to always-warm:

```powershell
gcloud run services update composer-backend `
  --region=us-central1 `
  --min-instances=1

gcloud run services update composer-frontend `
  --region=us-central1 `
  --min-instances=1
```

Each `min-instances=1` instance costs ~$20–25/month. Roll back any time with `--min-instances=0`.

Alternative: a free warmup ping (no min-instances cost). Add a cron job (e.g. [cron-job.org](https://cron-job.org)) that hits `/health` every 10 minutes. Cloud Run instances stay warm for ~15 minutes after the last request, so a 10-minute ping keeps one warm indefinitely. ~4,320 pings/month sits inside the free 2M-request Cloud Run quota.

### OTLP collector and IAM

The collector is a sidecar in each backend Cloud Run instance, not a separately reachable service. Its OTLP receivers and health extension bind to `127.0.0.1`; there is no public ingestion endpoint. The app container has no startup dependency on collector health, so collector restart, overload, or export failure can drop telemetry but does not gate API requests or workflow execution. The app exporter has a bounded timeout and the collector applies a memory limiter, batch processor, finite sending queues, and bounded retries.

The bootstrap grants the backend service identity only the additional Google Telemetry API roles needed by the collector: `roles/telemetry.writer` and `roles/serviceusage.serviceUsageConsumer`. The first writes logs, metrics, and traces; the second allows the API calls to consume project quota. The collector uses ADC from Cloud Run; do not create or mount a service-account JSON key. The bootstrap enables `telemetry.googleapis.com` and runs the collector's built-in `validate` command before deployment.

To validate a local collector image without contacting Google Cloud:

```powershell
docker run --rm `
  -e GOOGLE_CLOUD_PROJECT=your-project-id `
  -e ENVIRONMENT=production `
  your-collector-image validate --config=/etc/otelcol-contrib/config.yaml
```

`GOOGLE_CLOUD_PROJECT` is required for both the auth extension and resource processor; `ENVIRONMENT` enriches the resource metadata and defaults to `production` in the config. Native validation succeeded with Collector `0.138.0` and both variables set. No live IAM grant or Cloud Run deployment is part of local validation.

## Operations

### Logs

```powershell
gcloud run services logs read composer-backend --region=us-central1 --limit=100
gcloud run services logs read composer-frontend --region=us-central1 --limit=100
```

Or via the Cloud Console: Cloud Run → service → Logs tab.

### Watch live

```powershell
gcloud run services logs tail composer-backend --region=us-central1
```

### Restart

```powershell
gcloud run services update composer-backend --region=us-central1 --no-traffic --tag=temp
gcloud run services update composer-backend --region=us-central1 --traffic=LATEST=100
```

Cloud Run doesn't have an explicit "restart" — pushing a new deploy is the equivalent. The above pattern forces a new revision without changing the image.

### Rollback

```powershell
# List recent revisions
gcloud run revisions list --service=composer-backend --region=us-central1

# Route 100% of traffic to a previous revision
gcloud run services update-traffic composer-backend `
  --region=us-central1 `
  --to-revisions=composer-backend-00007-xyz=100
```

Rolling back the image does not roll back the database. If the target revision predates the head migration (`0007_llm_usage` today), read [Rollback in production-deployment.md](production-deployment.md#rollback) first: an image from before the phase 7 cleanup needs `alembic downgrade 0005_execution_attempts` run **before** the traffic swap. Going below `0007_llm_usage` needs the `llm_usage` rows exported and truncated first (the downgrade refuses otherwise).

### Rotate a secret

```powershell
# Push the new value
$new = "..."
$tmp = [System.IO.Path]::GetTempFileName()
[System.IO.File]::WriteAllText($tmp, $new)
gcloud secrets versions add composer-jwt-secret --data-file=$tmp
Remove-Item $tmp

# Force the service to pick up the new version (Cloud Run pins `:latest`
# at deploy time)
gcloud run services update composer-backend `
  --region=us-central1 `
  --update-secrets=JWT_SECRET=composer-jwt-secret:latest
```

⚠️ **Rotating `JWT_SECRET` invalidates all active sessions** — users have to sign in again.

⚠️ **Rotating `ENCRYPTION_KEY` will make all encrypted secrets in Postgres unreadable** unless you migrate them first. Don't rotate this without a documented plan.

### Scale (cost) up or down

```powershell
gcloud run services update composer-backend --region=us-central1 `
  --memory=2Gi `        # if you see OOM
  --cpu=2 `             # if you see CPU saturation
  --concurrency=40 `    # if you see 503s under load
  --max-instances=10    # default is 3; raise if hitting the cap
```

The default settings (1 vCPU / 1 GiB / concurrency 80 / max-instances 3) are tuned for single-tenant single-user-at-a-time. Bump as needed.

### Verify scale-to-zero is still pinned

`min-instances=0` is set by [`scripts/gcp-bootstrap.ps1`](../../scripts/gcp-bootstrap.ps1) and preserved by the GitHub Actions deploy step (`gcloud run deploy --image=...` only swaps the image, keeping every other setting). To confirm:

```powershell
gcloud run services describe composer-backend  --region=us-central1 --format='yaml(spec.template.metadata.annotations)' | Select-String "minScale|maxScale"
gcloud run services describe composer-frontend --region=us-central1 --format='yaml(spec.template.metadata.annotations)' | Select-String "minScale|maxScale"
```

You should see only `maxScale: '3'`. The absence of `minScale` is intentional — Cloud Run defaults to zero, which is what we want for cost. Anyone running `gcloud run services update --min-instances=N` (or following Step 6) will add a `minScale` annotation, which is the signal to push back unless production warmup is wanted.

### Image cleanup (Artifact Registry)

A managed cleanup policy keeps the `composer` Artifact Registry repo bounded. It's checked in at [`scripts/artifact-registry-cleanup-policies.json`](../../scripts/artifact-registry-cleanup-policies.json) and runs daily on GCP's side — no CI step required.

Current rules (Keep beats Delete, so anything matched by a Keep rule survives age-based deletion):

| Rule | Action | Effect |
|---|---|---|
| `keep-latest-10-per-package` | Keep | Always retain the 10 most recent versions of `backend` and `frontend` |
| `keep-floating-tags` | Keep | Always retain anything tagged `latest` |
| `delete-untagged-after-7d` | Delete | Remove orphan layers (untagged digests from replaced builds) older than 7 days |
| `delete-tagged-after-90d` | Delete | Long-term cleanup of tagged historical images older than 3 months |

To update the policy, edit the JSON and re-apply:

```powershell
gcloud artifacts repositories set-cleanup-policies composer `
  --location=us-central1 `
  --policy=scripts/artifact-registry-cleanup-policies.json
```

To preview what *would* be deleted without actually removing anything:

```powershell
gcloud artifacts repositories update composer --location=us-central1 --cleanup-policy-dry-run
# (re-apply policy; deletions land in Cloud Logging under "artifactregistry.googleapis.com")
gcloud artifacts repositories update composer --location=us-central1 --no-cleanup-policy-dry-run  # flip dry-run off when satisfied
```

To list current images + storage:

```powershell
gcloud artifacts docker images list us-central1-docker.pkg.dev/composer-497608/composer --include-tags --sort-by=~UPDATE_TIME
gcloud artifacts repositories describe composer --location=us-central1 --format='value(sizeBytes)'
```

### Permissions

| Who needs it | What to grant |
|---|---|
| You (operator) | `roles/owner` on the project (default for the project creator) |
| GitHub Actions | `roles/run.admin`, `roles/artifactregistry.writer`, `roles/iam.serviceAccountUser`, `roles/secretmanager.secretAccessor` (already granted to `composer-deployer`) |
| Read-only auditor | `roles/run.viewer` + `roles/logging.viewer` |
| Anyone running the bootstrap script | Project owner or the four roles above |

## Cost summary

Approximate monthly cost for the recommended config at single-tenant evaluation volume:

| Resource | Cost |
|---|---|
| Cloud Run backend (scale-to-zero, occasional traffic) | ~$0–3 |
| Cloud Run frontend (scale-to-zero) | ~$0–1 |
| Cloud Tasks (composer-executions queue — one task enqueued per execution/resume) | $0 (well under the free tier at evaluation volume) |
| Cloud Scheduler (composer-sweep + composer-poll-file-triggers, 5-min cadence each) | ~$0.20 (2 jobs × $0.10/job/month beyond the 3 free jobs) |
| Secret Manager (10 secrets) | ~$0.30 |
| Artifact Registry (bounded by cleanup policy — keep-10 + 90d) | ~$0.10–0.30 |
| Cloud Logging + Monitoring | $0 (under free tier) |
| Neon Postgres free tier | $0 |
| **Total** | **~$0–5/month** |

Going to always-warm (`min-instances=1` on both): add ~$25–35/month. Going to actually-busy production: see [`scaling.md`](scaling.md) for the cost knobs.

## Troubleshooting

### `gcloud run deploy` says "Permission denied"

Check who you're authenticated as: `gcloud auth list`. If running locally, your user account needs `roles/run.admin` on the project. If running from CI, confirm `GCP_SA_KEY` is set + the SA has the four deploy roles.

### Build succeeds but `/ready` returns 503

The readiness probe returns 503 when the database is unreachable, the Alembic schema is behind, or critical runtime initialization has not completed. Check:
- `DATABASE_URL` points at a reachable Neon endpoint and the expected Alembic migration is applied
- `JWT_SECRET` and `ENCRYPTION_KEY` are set
- The body of the 503 names the failing component (`components.database`, `components.schema`, `components.runtime`); `schema: mismatch` means the database's Alembic revision is not this image's head (after a rollback this is expected and traffic still flows)
- The Neon endpoint isn't suspended (paste the URL into [https://console.neon.tech](https://console.neon.tech) and wake it)

`/health` is the process liveness endpoint and does not check database readiness.

### Frontend loads but calls fail with 404 / CORS / connection errors

The frontend image was built with the wrong `NEXT_PUBLIC_COMPOSER_API_URL`. Either re-run the bootstrap with `-BackendDomain` / `-FrontendDomain` matching your actual setup, or update the `COMPOSER_API_URL` GitHub variable and re-push.

### WebSocket disconnects mid-execution

Cloud Run caps individual WebSocket connections at 60 minutes (matching the `--timeout=3600` we set on deploy). For workflows longer than an hour, the frontend's DB-poll fallback recovers status from the persisted execution row.

### Cold start is slow

Set `--min-instances=1` (costs ~$25/month) or add a warmup ping (free — see Step 6).

### "composer-sweep isn't running" alarm

Production sweeping is a Cloud Scheduler job (`composer-sweep`), not the in-process `asyncio` loop — `EXECUTION_SWEEPER_INTERVAL_SECONDS=0` disables the loop on the deployed backend, and `--no-cpu-throttling` is deliberately **not** set (it was the dominant Cloud Run cost driver before this redesign; see the `Do not re-add --no-cpu-throttling` comment in `scripts/gcp-bootstrap.ps1`). If the alarm fires, check the Scheduler job itself, not CPU allocation:

```powershell
gcloud scheduler jobs describe composer-sweep --location=us-central1 --project=composer-497608
gcloud scheduler jobs run composer-sweep --location=us-central1 --project=composer-497608  # force a run
```

A failing execution usually means the OIDC push auth is misconfigured — check that `CLOUD_TASKS_SERVICE_ACCOUNT` on the backend matches the job's `--oidc-service-account-email`, and that the job's `--oidc-token-audience` still matches the backend's current URL (a custom-domain migration without re-running the bootstrap script is the most common cause of drift here). The same applies to the `composer-poll-file-triggers` job (Google Drive file-trigger polling) — both jobs share the same service account and verification path (`_verify_internal_oidc` in `src/api/internal.py`).

## Adjacent docs

- [`production-deployment.md`](production-deployment.md) — the host-agnostic Phase 0–10 checklist
- [`postgres-setup.md`](postgres-setup.md) — Neon provisioning (Step 1 above depends on it)
- [`monitoring.md`](monitoring.md) — alert + log-drain configuration
- [`incident-response.md`](incident-response.md) — what to do when something breaks at 2am
- [`disaster-recovery.md`](disaster-recovery.md) — backups, restore, RPO/RTO
- [`scaling.md`](scaling.md) — when to add capacity + how
- [`vercel-setup.md`](vercel-setup.md) — alternate deployment shape (Vercel frontend + separate backend host)
- [`../saas/multi-tenancy.md`](../saas/multi-tenancy.md) — single-tenant vs. shared-tenant trade-offs
