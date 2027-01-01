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
  │  Next.js 16          │       │  FastAPI + WS        │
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
  (DATABASE_URL,      (composer/backend,     (keyless: build, approve,
   JWT_SECRET,         composer/frontend     migrate, canary release
   ENCRYPTION_KEY,     images, tagged        after CI passes on main)
   LLM keys, etc.)     by commit SHA)
```

Cloud Tasks and Cloud Scheduler both push to the backend as real, OIDC-authenticated inbound HTTP requests (`POST /internal/claim-and-run`, `POST /internal/sweep`, `POST /internal/poll-file-triggers`) — this is what keeps a Cloud Run instance alive for the duration of an execution even at `--min-instances=0`, instead of relying on a detached background task that scale-to-zero could kill mid-flight (ADR-0033). Locally or in CI, none of this needs to be provisioned: `enqueue_execution()` falls back to in-process `asyncio` dispatch whenever `CLOUD_TASKS_SERVICE_ACCOUNT` is unset.

## Prerequisites

Already done (per the GCP one-time setup you executed previously):

- [x] GCP project `composer-497608` exists with billing linked
- [x] APIs enabled: `run`, `artifactregistry`, `secretmanager`, `cloudbuild`, `iam`, `iamcredentials`, `logging`, `monitoring`, `cloudtasks`, `cloudscheduler` (the last two back the durable-execution queue + sweep/poll jobs — see Step 2's "1a"/"3c"/"3d")
- [x] Artifact Registry repo `composer` in `us-central1`
- [x] Service account `composer-deployer@composer-497608.iam.gserviceaccount.com` (no key; it is reached only through Workload Identity Federation after [Step 5](#step-5--keyless-deploys-github-actions))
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
ENCRYPTION_KEY=<openssl rand -base64 32>       # secrets at rest (AES-256-GCM); base64 of 32 bytes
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

Apply `uv run alembic upgrade head` against the intended database **before** running the deploy script for this release (the GitHub release workflow does this automatically as its `migrate` job, with the migrator identity and the direct non-pooler host). Alembic is the only migration tool: on an empty database revision `0001_baseline` creates the base schema, then the later revisions run. Confirm with `uv run alembic current` that it prints the head revision (`uv run alembic heads`): new code and workers require the columns and tables that revisions up to head create, for example the nullable `running_since` and `failure_code` columns (in the `0001_baseline` schema) and the `execution_attempts` table (`0005_execution_attempts`). There is no client to generate: the backend image contains no Prisma and no Node.js, and migrations are not run from it (it contains the `alembic` package and revisions, which `/ready` reads, but no `alembic.ini`; see the note in [production-deployment.md](production-deployment.md#phase-3--run-migrations--seed-templates)). Historical rows are preserved without backfill. New claims and approval resumes stamp fresh attempt timestamps; inspect legacy running rows without `runningSince` separately. See [production deployment order](production-deployment.md#phase-3--run-migrations--seed-templates).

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
2. Builds + pushes the backend image to Artifact Registry.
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

These flags are for standing up a new environment only. Once the keyless release (Step 5) is in place, never redeploy production with this script: production releases deploy an exact image digest through `deploy-gcp.yml`, with approval, canary and automatic rollback ([production-deployment.md](production-deployment.md#deploy-flow)).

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

## Step 5 — Keyless deploys (GitHub Actions)

After the first deploy works, hand subsequent deploys over to GitHub Actions. **There is no stored Google credential.** `.github/workflows/deploy-gcp.yml` signs in with a short-lived GitHub OIDC token exchanged through Workload Identity Federation (WIF), and each job gets its own least-privilege service account. Do not create a JSON key for any service account (ADR-0045; see also [secrets.md](secrets.md)).

How a release runs is in [production-deployment.md](production-deployment.md#deploy-flow). This section is the one-time operator bootstrap, done by a project Owner with [`scripts/gcp-keyless-bootstrap.sh`](../../scripts/gcp-keyless-bootstrap.sh). The script prints its commands and changes nothing unless you set `APPLY=1`:

```bash
scripts/gcp-keyless-bootstrap.sh <phase>          # print only: read it first
APPLY=1 scripts/gcp-keyless-bootstrap.sh <phase>  # run it
```

Run the phases **one at a time, in order**, and check each result before the next.

| Phase | What it does | Verify afterwards |
|---|---|---|
| `1-wif` | Creates the Workload Identity pool `github-actions` and the provider `composer-repo`. The provider's attribute condition is the trust boundary: it accepts only this repository (by numeric id), the `deploy-gcp.yml` workflow on `refs/heads/main`, a `workflow_run` or `workflow_dispatch` event, and one of the three job environments. Forks, pull requests, other branches and other workflows get no credential. | `gcloud iam workload-identity-pools providers describe composer-repo --workload-identity-pool=github-actions --location=global` shows the condition and state `ACTIVE`. |
| `2-identities` | Creates `composer-builder`, `composer-migrator`, `composer-backend-runtime` and `composer-frontend-runtime`; binds each CI identity to exactly one GitHub environment (`production-build`, `production-migrate`, `production-deploy` for the existing `composer-deployer`); gives the builder write access to the one Artifact Registry repository, the deployer `roles/run.developer` on the two services and `serviceAccountUser` on the two runtime accounts only, and each runtime account only its own secrets, queue and log roles. | `gcloud iam service-accounts get-iam-policy` on each identity lists a single `workloadIdentityUser` principal. The deployer holds no project-level role you did not expect. |
| `3-secrets` | Creates the secret `composer-database-migrator-url` from stdin (never echoed) and lets the migrator read it. The value must be Neon's **direct** endpoint (no `-pooler` in the host), ideally for a role that owns the schema; the script refuses a pooled URL. | `gcloud secrets versions list composer-database-migrator-url` shows version 1 enabled. `deploy/cloudrun/backend.toml` `[migrator]` pins that version. |
| `4-github` | Creates the GitHub environments: `production` (required reviewer, `main` only, holds no secrets: it is the approval gate), `production-build`, `production-migrate`, `production-deploy` and `live-providers` (all `main` only). | Settings → Environments lists all five; `production` shows a required reviewer. |

Still in phase 4, finish by hand what the script prints:

- **The smoke account.** In the app, create a standalone, **non-admin** account with no workflows of its own and clear its `must_change_password` flag. Store it as the variable `PRODUCTION_SMOKE_EMAIL` and the secret `PRODUCTION_SMOKE_PASSWORD`, both on the `production-deploy` environment. Every release signs in as this account (`POST /auth/login`, `GET /auth/me`, `GET /workflows`) against the candidate revision, then probes the public URL with it throughout the traffic shift. It needs no admin rights, so a leak of its password exposes almost nothing.
- **Provider keys for live tests.** Move each provider key from repository secrets to the `live-providers` environment (`gh secret set <NAME> --env live-providers`), then delete the repository-level copy. Pull-request CI gets no provider key.
- **Repository variables.** `COMPOSER_API_URL` and `COMPOSER_FRONTEND_URL` are still read by the build job (they set the frontend's baked-in API URL). The runtime values the old workflow wrote onto the services (`BACKEND_PUBLIC_URL`, `FRONTEND_URL`, `NEXTAUTH_URL`, `CLOUD_TASKS_SERVICE_ACCOUNT`, the CORS origins) now live in `deploy/cloudrun/*.toml` and change only through a reviewed pull request.

Then merge the pull request, approve the release when the `production` environment asks, and **let one keyless release finish end to end** (verify, build, approve, migrate, release, `promoted` in the release summary). Only after that:

| Phase | What it does | Verify afterwards |
|---|---|---|
| `5-strip-legacy` | Removes the broad roles left on old identities: the deployer's project-wide `run.admin`, `iam.serviceAccountUser`, `secretmanager.secretAccessor` and `artifactregistry.writer`; the default compute account's `editor`, `secretAccessor` and `cloudtasks.enqueuer`; and `composer-tasks`'s `cloudtasks.enqueuer`. | **Release again** (dispatch the current `main` commit). The first keyless release still had the deployer's old project-wide roles, so only this second one proves the narrow roles (`run.developer` on the two services, `run.viewer`, `artifactregistry.reader`, `actAs` on the two runtime accounts) are enough. The App Engine default account's `editor` role is not touched by the script; decide on it separately. |
| `6-revoke-key` | Deletes every user-managed key of `composer-deployer` and the GitHub secret `GCP_SA_KEY`. Run only after the second release succeeded. | `gcloud iam service-accounts keys list --iam-account=composer-deployer@... --managed-by=user` prints nothing. |

**Do not run phase 5 or 6 early.** Until a keyless release has succeeded, the old key and the old roles are your only way to deploy. If the release after phase 5 fails on a permission, add the missing narrow grant (Policy Troubleshooter names it); do not restore the broad role, and keep the key until it passes. The first release on the new runtime identities is also the check that `composer-backend-runtime` and `composer-frontend-runtime` can read everything they need: if it fails, fix the grant, do not strip roles.

Any push to `main` that passes CI starts a release (docs-only commits included). You can also redeploy or roll back from Actions → Deploy to production → Run workflow, giving a full commit SHA that is on `main` and passed CI.

### If a deploy credential is compromised

Disable the provider (`gcloud iam workload-identity-pools providers disable composer-repo --workload-identity-pool=github-actions --location=global`). Nothing can then mint a Google token from GitHub, and there is no key to find. See [incident-response.md](incident-response.md#a-deploy-credential-or-the-release-pipeline-is-compromised).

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

The normal way back is another release: Actions → Deploy to production → Run workflow with the full SHA of an older commit that passed CI. It rebuilds that commit's images (same source, new digests, scanned again), goes through the same approval, canary and checks, and leaves a release record. A failed release already restores the previous revisions by itself. The break-glass command, when Actions is unavailable, is:

```powershell
gcloud run revisions list --service=composer-backend --region=us-central1
gcloud run services update-traffic composer-backend `
  --region=us-central1 `
  --to-revisions=composer-backend-00007-xyz=100
```

Rolling back the image does not roll back the database: migrations are expand-only and are never downgraded in production. Details, including what to do when a release stops mid-way, are in [Rollback in production-deployment.md](production-deployment.md#rollback).

### Rotate a secret

Secrets are pinned to a **version number** in `deploy/cloudrun/backend.toml` and `frontend.toml`, never `:latest`, so adding a Secret Manager version changes nothing until a reviewed pull request bumps the number and a release deploys it. The full procedure, the order to rotate in and the traps (`JWT_SECRET` signs everyone out; `ENCRYPTION_KEY` needs a re-encryption plan) are in [secrets.md](secrets.md#credential-inventory-and-rotation).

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

`min-instances=0` is set in `deploy/cloudrun/backend.toml` and `frontend.toml`, and every release applies those files whole in one `gcloud run deploy`, so a setting changed by hand on the service does not survive the next release. Change it in the file, by pull request. To confirm what is live:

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
| GitHub Actions | Four identities, each reachable from one GitHub environment only: `composer-builder` (Artifact Registry writer on the `composer` repository), `composer-migrator` (read the migrator secret), `composer-deployer` (`roles/run.developer` on the two services, `serviceAccountUser` on the two runtime accounts). No keys. See [Step 5](#step-5--keyless-deploys-github-actions) |
| Cloud Run runtime | `composer-backend-runtime` (its own secrets, enqueue on the one queue, act as `composer-tasks`, logs and metrics) and `composer-frontend-runtime` (the NextAuth secret only) |
| Read-only auditor | `roles/run.viewer` + `roles/logging.viewer` |
| Anyone running the bootstrap scripts | Project owner |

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

Check who you're authenticated as: `gcloud auth list`. If running locally, your user account needs `roles/run.admin` on the project. If running from CI, there is no key to check: confirm the job ran from its GitHub environment on `main` (the WIF provider rejects anything else), that the provider is `ACTIVE`, and that the environment's service account still has its bindings from bootstrap phase 2.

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
