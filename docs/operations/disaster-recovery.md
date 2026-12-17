# Disaster Recovery Runbook

> **Maintained by:** Balaji Rajan (`balajirajan@gmail.com`)
> **Audience:** SREs, platform team, anyone holding the on-call pager.
> **Companion docs:** [postgres-setup.md](postgres-setup.md) for the backup setup, [incident-response.md](incident-response.md) for the broader incident workflow, [`../saas/sla.md`](../saas/sla.md) for the RPO/RTO commitments.

This is the playbook for restoring Composer after a disaster — meaning loss of data, loss of database, loss of compute, or any combination. It is **not** a general operational guide; for normal operations see [production-deployment.md](production-deployment.md). It is **not** an incident-response guide; see [incident-response.md](incident-response.md) for the broader response. This is specifically: "we've lost something important, get it back."

Read this in full before you need it. Restore-by-Googling is not a thing — by the time you need this, you should already know what's here.

## RPO and RTO commitments

| Plan tier | RPO (max data loss) | RTO (time to restore) | Source of commitment |
|---|---|---|---|
| Free / Self-hosted | Customer's responsibility | Customer's responsibility | n/a |
| Starter | 24 hours | 8 hours | [`../saas/sla.md`](../saas/sla.md) |
| Business | 4 hours | 4 hours | Same |
| Enterprise | 15 minutes | 1 hour | Same (negotiated) |

The numbers above mean:
- **RPO** (Recovery Point Objective) = the most data we'd lose. A 4-hour RPO means at worst we restore to a state from 4 hours ago.
- **RTO** (Recovery Time Objective) = the maximum time from "we noticed the disaster" to "service is back up."

These are commitments to customers. To meet them in practice, our backup + restore mechanics need to support them with margin.

## What we back up

| Component | What's in it | Where it lives | Frequency |
|---|---|---|---|
| Postgres (workflows, executions, users, secrets) | The complete application state, including all execution state (see [Where execution state lives](#where-execution-state-lives)) | Neon (or your Postgres host) | Continuous WAL archiving + daily logical backup |
| Encryption key (`ENCRYPTION_KEY`) | The key that decrypts secrets at rest | Host's secret store | Whenever it's set; rotation requires explicit replacement |
| JWT signing secret (`JWT_SECRET`) | The key that signs session tokens | Host's secret store | Same |
| LLM keys (also encrypted in Postgres) | Already in the Postgres backup | n/a beyond Postgres | Same |
| Frontend code | Versioned in git; deployable from any commit | GitHub | Continuous (every push) |
| Backend code | Same | Same | Continuous |
| Container images | Built from code; tagged per release | Container registry (ghcr / ECR / equivalent) | Per release |

Importantly, we **do not** independently back up:
- LangSmith traces (LangSmith owns those)
- Vector DB contents (the customer's vector-DB hosts own those)
- MCP server data (the third-party MCP server owns it)
- Documents uploaded for extraction (we don't store them at all — see [`../saas/privacy.md`](../saas/privacy.md))

### Where execution state lives

Everything a run needs to continue, show history or be audited is in Postgres, so a database restore brings it back together. Nothing about a run is kept only in Cloud Run memory or in Cloud Tasks.

| Tables | What they hold |
|---|---|
| `workflow_executions` | One row per run: status (`queued`, `running`, `waiting_approval`, `completed`, `failed`, `canceled`), lease, `thread_id`, `failure_code`, `pending_attempt_approval_id` |
| `execution_attempts` | One row per processing attempt (Alembic `0005_execution_attempts`): ordinal, trigger kind, lease owner and expiry, result, `failure_code`, approval link |
| `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` | The official LangGraph saver tables (Alembic `0004_langgraph_saver_tables`): the state a paused or running graph resumes from. `checkpoint_migrations` records the saver schema version that startup checks; never run `AsyncPostgresSaver.setup()` against a restored database |
| `execution_events` | The sequence-numbered event history replayed over `GET /executions/{id}/ws` (retention `EXECUTION_EVENTS_RETENTION_DAYS`, default 30) |
| `approvals` | Approval decisions (approver, decision, note) linked to an execution and node |
| `llm_usage` | LLM token counts per model response (Alembic `0007_llm_usage`): ids, provider, model and counts, never text. Feeds Insights; nothing else records token counts, so a restore that predates a row loses it |

The tables `langgraph_checkpoints` and `langgraph_checkpoint_writes` no longer exist (dropped by `0006_drop_legacy_tables`); a backup older than 2026-11-28 may still contain them, and they are not used.

The queue (Cloud Tasks) holds only a pointer to an execution id. After a restore the queue and the database can disagree, which the next section covers.

## What "loss" looks like

The disasters we plan for:

| Disaster | RPO impact | RTO impact | Most likely cause |
|---|---|---|---|
| **Postgres host corrupted / destroyed** | Up to RPO | Full RTO | Hosting provider failure, accidental DROP DATABASE |
| **Region-wide cloud outage** | Possibly significant | Possibly significant | Major incident at AWS / GCP / similar |
| **Encryption key lost** | Effectively all encrypted secrets gone | Variable | Secret store misconfiguration, key rotation gone wrong |
| **Bad migration applied** | From migration timestamp | Time to restore + re-apply | Untested migration |
| **Mass deletion (admin error)** | From deletion event | Quick if recent | Misuse of "Delete all" admin action |
| **Ransomware or data tampering** | From compromise | Variable | Compromised admin credentials |
| **Backup corruption discovered late** | From most recent valid backup | Full RTO + fallback to older backup | Storage corruption, backup process failure |
| **Code regression deployed** | Zero | Time to roll back | Bad deploy that gets through review |

For each, the response is below.

## Pre-incident: the things that must be true *now*

If any of these isn't true today, fix it before you need this runbook for real.

- [ ] Postgres backups are running daily, with verification (the host's backup-status indicator says "successful" within the last 24 hours).
- [ ] Point-in-time recovery is enabled and the configured retention window meets the deployment's approved RPO/RTO policy.
- [ ] The encryption key is stored in a system that will survive the backend host being destroyed (e.g., a separate secret store, a password manager exported to encrypted offline storage, or a managed KMS).
- [ ] The encryption key has been **tested for restoration** at least once — you've decrypted a known secret using the stored key, not just confirmed the file exists.
- [ ] You have admin access to the Postgres host's UI (not just the application's connection string).
- [ ] You have access to the container registry where backend images live.
- [ ] You have sign-in access to the frontend host (Cloud Run console / `gcloud`, or Vercel on the alternate path) to roll back deployments.
- [ ] At least two team members have all of the above access (no single point of human failure).
- [ ] The DR drill (below) has been run within the last 6 months.

If you've inherited a deployment and any of these are unclear, **stop and verify before continuing**. The cost of unclear DR posture is paid during the next disaster, not now.

## The DR drill

Run a full DR drill at least every 6 months. The drill exercises the restore path against a non-production deployment so the steps are familiar when you need them.

### Drill script (copy this; modify only as needed)

1. **Trigger**: pick a calendar date. Coordinate with the on-call rotation so people aren't paged for the drill.
2. **Scenario**: provision a parallel non-production deployment (or use your staging environment if it's representative). Decide what kind of disaster you're simulating (e.g., "Postgres lost, restore from PITR").
3. **Restore from backup**: walk through the procedure below for the relevant scenario. Document elapsed time at each step.
4. **Validate**: run the smoke test from [production-deployment.md](production-deployment.md#phase-8--production-smoke-test) against the restored deployment.
5. **Compare**: against the RTO commitment for the relevant plan tier — did you meet it?
6. **Postmortem**: short write-up of what worked, what didn't, what to fix in the runbook. File under [`../archive/incident-history/`](../archive/incident-history/) tagged as a drill.

The point isn't to demonstrate flawless execution; it's to find the steps where execution was unclear and fix them.

## Restoration procedures

### A. Postgres host corrupted / destroyed

The fastest path is point-in-time restore (PITR), which Neon and RDS both support.

1. **From the Postgres host's UI, branch from a known-good timestamp.** Pick a timestamp earlier than the corruption event by at least the RPO margin. For Neon: branch the database. For RDS: restore-to-point-in-time creates a new instance.
2. **Validate the branched/restored database.** Connect with `psql`, run:
   ```sql
   SELECT count(*) FROM users;
   SELECT count(*) FROM workflows;
   SELECT count(*) FROM workflow_executions WHERE status = 'completed';
   ```
   The numbers should match what you'd expect from the timestamp. If they're zero, the restore failed — try a different timestamp.
3. **Cut traffic to the new database.** On Cloud Run, add a new version to the Secret Manager secret `composer-database-url` (the deploy workflow reads the same secret to run migrations), then force a new revision so the backend picks it up (see "Rotate a secret" in [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md#rotate-a-secret)). Elsewhere, update the backend's `DATABASE_URL` and restart.
   - Compare the restored database's revision with the deployed image: `uv run alembic current` (direct, non-pooler `DATABASE_URL`) against `uv run alembic heads`. If the restore point is older than the image's head, run `uv run alembic upgrade head` before sending traffic; until then `/ready` returns 503 with `schema: mismatch`. If the restore point is newer than the image, see [Rollback in production-deployment.md](production-deployment.md#rollback).
   - Reconcile in-flight runs (next section) before telling users the service is healthy.
4. **Smoke test.** Run the smoke test from [production-deployment.md](production-deployment.md#phase-8--production-smoke-test). If it passes, you're done.
5. **Communicate to customers.** Post the resolution update per [incident-response.md](incident-response.md). Be honest about what was lost between the RPO timestamp and the disaster.
6. **Schedule the postmortem**.

**Estimated time**: 1-2 hours for Neon (branching is fast); 2-4 hours for RDS (instance restore is slower).

#### Reconcile runs after any restore

A restore rewinds `workflow_executions`, `execution_attempts` and the saver tables together, but not what already happened outside the database: Cloud Tasks may still hold or redeliver tasks, and external side effects (emails, HTTP calls, Jira writes) are not undone.

1. Let the next `composer-sweep` run (or call `POST /internal/sweep` with a valid OIDC token): it fails attempts whose lease expired (`lease_expired`) and lease-less abandoned attempts (`orphaned_running`) and closes attempt rows left open by terminal executions (`closed_by_reconciliation`). Nothing is replayed automatically.
2. Runs restored in `waiting_approval` still have their checkpoint and pending-approval state (the `approvals` row is only written when someone decides), so approving them resumes normally. A restored `queued` run starts from the beginning when its delivery arrives. A restored `running` run whose lease has expired is failed by the sweeper with `lease_expired`. Only a run whose resume is delivered after the restore lost its checkpoint fails with `checkpoint_missing`; it fails closed rather than restarting from scratch, and the user starts a new run.
3. Runs that finished after the restore point are gone from the database but their external effects remain; tell affected users which window is lost.
4. Check `GET /ready` returns 200 and that `execution_events` still replays for a restored run.

### B. Region-wide cloud outage

Wait. There's no DR action for "AWS us-east-1 is down" except move to a different region, which is a multi-day project, not an incident response. Communicate to customers that the region-wide outage is the cause and updates will follow as the cloud provider restores service.

If your contract demands cross-region failover, that's a roadmap conversation — see [`../saas/roadmap.md`](../saas/roadmap.md). Today we don't run active-passive cross-region.

### C. Encryption key lost

This is the one that hurts. **The Postgres backup contains encrypted blobs that are useless without the key.** If the key is gone, the encrypted data is effectively destroyed.

1. **Confirm the key is actually gone.** Check every place it could be: secret store, password manager, deployment-specific encrypted notes, the original engineer who set it up. Sometimes "lost" is "the new admin doesn't know where the previous admin filed it."
2. **If the key is truly lost**: the encrypted secrets (LLM API keys, MCP OAuth tokens) cannot be recovered. The application can still run — non-encrypted data (workflows, users, executions) is fine — but customers will need to re-add their LLM keys + re-complete OAuth flows for MCP servers.
3. **Generate a new key.** `openssl rand -base64 32` (the key is base64 of exactly 32 bytes; a hex string is rejected at startup). Store it in the secret store with multiple redundant copies + a documented restoration test.
4. **Set the new key as `ENCRYPTION_KEY`.** Restart the backend.
5. **Notify customers.** They will see "no LLM keys configured" on their Admin → Models & keys → API keys page; they need to re-add. Same for MCP OAuth.
6. **Schedule the postmortem** — this should never happen again. The action item is "encryption key has been tested for restoration at least once."

**Estimated time**: minutes to swap the key; days to weeks for customers to fully re-onboard their integrations.

### D. Bad migration applied

The migration ran, applied a destructive change (dropped a column, deleted rows), and rolled forward to the next deploy.

1. **Stop more migrations from running.** The GCP deploy workflow (`.github/workflows/deploy-gcp.yml`) runs `uv run alembic upgrade head` on every push to `main`, right before `gcloud run deploy`. Pause that workflow (disable it in the Actions tab) or hold merges to `main` until the bad revision is fixed; if you migrate by hand or from another pipeline, pause that step.
2. **Identify the migration.** `SELECT version_num FROM alembic_version;` (or `uv run alembic current` with the direct `DATABASE_URL`) names the revision the database is at; `uv run alembic history --verbose` lists the revision files in order, and the file in `src/db/migrations/versions/` is the change. Alembic records no timestamps, so take the time the migration ran from the deploy workflow's "Apply database migrations" step log. (`_prisma_migrations` was dropped by `0006_drop_legacy_tables` in phase 7; a restore from before 2026-11-20 still has it, and `0001_baseline` adopts such a database.)
   - **Restoring a backup taken before 2026-11-20** (a database only Prisma built, with no `alembic_version`): `alembic upgrade head` adopts it when its Prisma history is complete, runs the Alembic revisions after the base schema, and otherwise refuses and names the missing migrations. See [production-deployment.md](production-deployment.md#phase-3--run-migrations--seed-templates).
3. **Restore from PITR** to a timestamp before the bad migration applied. Procedure A above.
4. **Fix the migration in code.** Either revert the bad migration entirely or write a corrected version.
5. **Re-apply** the corrected migration after testing.
6. **Postmortem.** The action item is typically "migration tests on a copy of production data before promoting."

### E. Mass deletion (admin error)

Someone clicked "Delete all" in admin → executions and meant to delete only their staging environment but did production by accident.

1. **Determine the deletion timestamp.** Backend logs around the action will show the actor + timestamp.
2. **Restore from PITR** to a timestamp before the deletion. Procedure A above.
3. **Smoke test** to confirm executions are back.
4. **Notify customers** of any data-residency window between deletion and restore.
5. **Postmortem.** Action items typically include: a confirmation flow that names the impact size, a separation between "delete all (this customer's runs)" vs "delete all (system wide)," and admin-permission tightening.

### F. Ransomware / data tampering

Someone has modified the database in a way that's unsafe to operate from. The trustworthy state is the backup.

1. **Isolate the deployment.** Cut external access while you investigate (taking the backend down is acceptable if the alternative is serving compromised data).
2. **Determine the compromise window.** Backend logs + Postgres audit logs (if you have them) + the host's IAM access log will show when the unauthorised access started.
3. **Restore from PITR** to a timestamp before the compromise.
4. **Rotate every secret.** `JWT_SECRET`, `ENCRYPTION_KEY`, all LLM API keys, all MCP OAuth tokens (these get re-encrypted with the new `ENCRYPTION_KEY` so customers may need to re-complete OAuth flows depending on how the rotation is staged).
5. **Force every user to re-authenticate.** Rotating `JWT_SECRET` invalidates all existing sessions automatically.
6. **Investigate the compromise vector.** What credential was used? How was it obtained? Close the path before bringing the deployment back online.
7. **Communicate to customers** per [`../saas/compliance.md`](../saas/compliance.md) breach-notification commitments — within 24 hours of confirming the breach.

**Estimated time**: half a day to a week, depending on the investigation.

### G. Backup corruption discovered late

The backup you wanted to restore from is itself corrupt.

1. **Try the next-most-recent backup.** Most hosts retain multiple days of backups; older is more likely to predate the corruption.
2. **If all recent backups are corrupt**: the corruption likely happened at the host level. Open a support ticket with the host immediately.
3. **Communicate the wider RPO impact** to customers — they're losing more than the standard window.
4. **Postmortem** items usually include: backup-integrity testing as part of the daily backup pipeline, not just "backup completed."

### H. Code regression deployed

Pre-deploy testing missed something; the deployed version misbehaves.

1. **Roll back via the host.** On Cloud Run, shift traffic to the previous revision with `gcloud run services update-traffic` (see [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md#rollback)); on the alternate Vercel path, promote the previous deployment. If the bad release shipped a migration, rolling back the image does not roll back the database: read [Rollback in production-deployment.md](production-deployment.md#rollback) first (an image from before `0006_drop_legacy_tables` needs `alembic downgrade 0005_execution_attempts` before the swap; going below `0007_llm_usage` first needs the `llm_usage` rows exported and truncated, see Rollback in production-deployment.md).
2. **Validate** with the smoke test.
3. **Investigate offline** in your dev environment.
4. **Re-deploy with a fix** once the regression is identified + tested.
5. **Postmortem**: the action item is to close the test gap that allowed the regression through CI.

This is the most common "DR" event by far, and it's not really DR — it's a regular release rollback. The runbook is here because rollbacks are sometimes mistaken for incidents.

## After every restoration

Regardless of which procedure you ran:

- [ ] Customer-facing comms updated (resolution status, postmortem ETA)
- [ ] Status page updated (managed customers)
- [ ] Backups verified resuming on the new infrastructure
- [ ] Monitoring confirmed the deployment is stable
- [ ] Postmortem scheduled
- [ ] Action items from the postmortem assigned with dates

## When to call for backup

Specifically for managed customers, escalation up the chain when:

- The restoration estimate exceeds the RTO by more than 50%
- Customer impact is larger than initially scoped
- The disaster's cause is unclear after the first hour of investigation
- A second pair of eyes would speed the response

## Adjacent docs

- [postgres-setup.md](postgres-setup.md) — backup configuration that this runbook depends on
- [incident-response.md](incident-response.md) — broader incident workflow
- [`../saas/sla.md`](../saas/sla.md) — RPO + RTO commitments
- [`../saas/compliance.md`](../saas/compliance.md) — breach-notification obligations
- [production-deployment.md](production-deployment.md) — the smoke test referenced from validation steps
- [`../archive/incident-history/`](../archive/incident-history/) — past DR-relevant write-ups
