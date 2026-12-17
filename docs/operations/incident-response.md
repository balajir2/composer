# Incident Response Runbook

> **Maintained by:** Balaji Rajan (`balajirajan@gmail.com`)
> **Audience:** the on-call engineer, the customer success contact, and anyone who'll be in the war room.
> **Companion docs:** [`../saas/sla.md`](../saas/sla.md) for severity classification and response targets, [disaster-recovery.md](disaster-recovery.md) for the recovery procedures, [observability.md](observability.md) for what to look at, [`../saas/support.md`](../saas/support.md) for customer-facing channels.

This runbook is what you reach for when something is **on fire right now**. Read it before an incident — calm reading is faster than panicked reading.

## The incident lifecycle

```
        ┌──────────────────────────────────────────────────────────┐
        │                                                          │
        ▼                                                          │
   1. DETECT  ──→  2. ACKNOWLEDGE  ──→  3. TRIAGE  ──→  4. MITIGATE│
                                                          │       │
                                                          ▼       │
                                                     5. RESOLVE   │
                                                          │       │
                                                          ▼       │
                                                     6. POST-     │
                                                        MORTEM ──┘
```

The runbook walks each step. The phrase **"escalate up the chain"** means notify the next contact in the escalation list per the customer's contract — typically engineering manager, then product/exec.

## 1. Detect

Detection happens via:

| Channel | Latency | Coverage |
|---|---|---|
| External uptime monitor | ~1 min | `/health` (process liveness) and `/ready` (database, schema, runtime) reachability |
| LangSmith trace volume alert | ~5 min | Real workflow throughput |
| Customer ticket | minutes to hours | Customer-visible symptoms |
| Backend log error rate | ~1 min | Internal exceptions, 5xx counts |
| Postgres connection pool alarm | ~1 min | DB capacity issues |
| Sweeper inactivity alarm | Deployment cadence | Cloud Scheduler delivery to `POST /internal/sweep` failed, or a configured local maintenance loop stopped |

When any channel fires, the on-call engineer is paged. Multiple firings on the same incident are collapsed by the alerting tool.

Composer has no Google Cloud metric alert policies of its own (the OpenTelemetry export and its alerts
were removed 2026-11-30, ADR-0039). Page on the external uptime checks, Cloud Run's built-in 5xx and
latency metrics, and log-based alerts. See [telemetry SLO triage](#telemetry-slo-triage) before
treating a signal as an execution availability or successful-execution SLO breach.

### Telemetry SLO triage

Open the [SLO definition](telemetry-slos.md) and the in-app Insights page (`/admin/insights`). Check
the external `/health` uptime history for service availability. For successful execution, use
Insights or the aggregate terminal-execution query in the
[log and query contract](../telemetry/signal-catalog.md#baseline-query-definitions). Do not infer
workflow success from HTTP availability. For service impact and severity, use the regular
[SLA triage](#3-triage).

### Provider and WebSocket trouble

There is no provider-failure or WebSocket-send-failure alert. A provider outage shows up as failed
executions in Insights (failure codes) and as `exception.type` values in the backend logs; check the
affected provider's status page and credential health, then follow
[Specific LLM provider is failing](#specific-llm-provider-is-failing). For WebSocket delivery, filter
the backend logs to the `execution_id`; a send failure alone does not establish that the execution
failed, because events are persisted and replayed on reconnect.

## 2. Acknowledge

Within the response SLA for the customer's plan ([`../saas/sla.md`](../saas/sla.md)):

1. **Acknowledge the page** (PagerDuty / Opsgenie / your tool).
2. **Open a war-room channel** — Slack `#incident-yyyy-mm-dd-shortname` is the convention. Invite the customer's primary technical contact for Sev-1 with material customer impact.
3. **Drop a status update** in the customer-facing channel:

   > "We're aware of an issue affecting *<scope>*. We're investigating. Next update by *<time>*."

   Even one line is better than silence. Update at the cadence in [`../saas/sla.md`](../saas/sla.md).

4. **Assign roles** in the war room:
   - **Incident lead** — the person who owns the decision authority. Often the on-call engineer.
   - **Comms** — updates to the customer + status page. Often a customer success / TAM.
   - **Investigator** — actively looking at logs / DB / traces. Can be the same person as the lead for a small incident.

   For Sev-1, these should be three different people. For Sev-2, two. For Sev-3, one is fine.

## 3. Triage

Determine severity per [`../saas/sla.md`](../saas/sla.md):

| Severity | Definition |
|---|---|
| Sev-1 | Production workflows broken; no workaround |
| Sev-2 | Production workflows degraded; workaround exists |
| Sev-3 | Inconvenience; non-blocking |
| Sev-4 | Question, request, observation |

Severity drives:
- Response cadence (how often you update the customer)
- Who you escalate to (Sev-1 may go straight to engineering manager)
- Whether the postmortem is required
- Whether a service credit applies per the SLA

Once severity is set, **send the second status update** to the customer with:
- Confirmed scope (what's affected, what's working)
- Suspected cause (if any) — be careful not to commit before evidence
- Next-update time

## 4. Mitigate

Pick the mitigation that **minimises customer impact fastest**, even if it doesn't fix root cause. Investigation continues; mitigation buys time.

Common mitigations by failure class:

### Backend won't start / crashes

```
1. A failed release rolls itself back; if it did not (or the failure shows later), dispatch the deploy workflow with an older tested SHA, or as break-glass shift traffic with `gcloud run services update-traffic` (see "Rollback" in production-deployment.md), or roll back the Vercel deployment. If the bad release applied a migration, read "Rollback" in production-deployment.md first: an image from before `0006_drop_legacy_tables` needs `alembic downgrade 0005_execution_attempts` before the swap (going below `0007_llm_usage` first needs the `llm_usage` rows exported and `TRUNCATE llm_usage`, or the downgrade refuses), and `/ready` reports `schema: mismatch` (503) on an older image while it still serves traffic
2. If rollback is unavailable, scale the failing replicas to 0 — this returns 502 honestly instead of intermittent timeouts
3. Investigate the failing image offline
```

### Database is degraded (slow queries, connection-pool exhaustion)

```
1. Check the host's status page — is it a host issue or a Composer issue?
2. If host: comms to the customer, wait it out (with periodic updates)
3. If Composer: scale the connection pool, kill long-running queries, look at recent migrations for slow plan changes
4. Postgres `pg_stat_activity` shows the active query mix; that's where you start
```

### Specific LLM provider is failing

```
1. Confirm with the provider's status page (Anthropic / OpenAI / etc.)
2. If single-provider outage: comms to the customer, no Composer-side mitigation possible
3. If Composer-side (key issue / verification mismatch): rotate the key in Admin → Models & keys → API keys, click Verify on the affected models
4. If the provider's outage is sustained, point customer workflows at a different provider as a temporary fallback
```

### Sweeper isn't running

On Cloud Run (the production path), `composer-sweep` calls `POST /internal/sweep` at its configured Cloud Scheduler cadence (the bootstrap default is every 5 minutes). Check the job's execution history first:

```bash
gcloud scheduler jobs describe composer-sweep --location=<region> --project=<project>
gcloud scheduler jobs run composer-sweep --location=<region> --project=<project>
```

If deliveries return 401, compare `CLOUD_TASKS_SERVICE_ACCOUNT` and `BACKEND_PUBLIC_URL` with the job's `--oidc-service-account-email` and `--oidc-token-audience` and the checks in `src/api/internal.py`. A successful `/internal/sweep` response reports `orphaned_running`, `approvals_expired`, `leases_expired`, and `events_deleted`; a component returning `null` failed even if the HTTP status is 200.

If Scheduler cannot deliver, run the current sweep functions from an administrative environment using the deployed release's code, migrated schema, and settings. Save this as `sweep_incident.py` in the repository root and run `uv run python sweep_incident.py`. It performs the same maintenance operations as `/internal/sweep` (the four counted ones plus the open-attempt reconciliation) without creating a replacement execution:

```python
import asyncio
from datetime import UTC, datetime

from src.config import get_settings
from src.db.engine import build_engine
from src.db.session import build_sessionmaker
from src.maintenance.execution_sweeper import (
    sweep_expired_approvals,
    sweep_expired_leases,
    sweep_old_execution_events,
    sweep_orphaned_running,
    sweep_terminal_open_attempts,
)


async def main() -> None:
    settings = get_settings()
    # One-shot engine: no pool, so nothing lingers after the script exits. Use the direct
    # (non-pooler) DATABASE_URL, as the deploy does.
    engine = build_engine(settings, for_migrations=True)
    sessionmaker = build_sessionmaker(engine)
    try:
        now = datetime.now(UTC)
        orphaned = await sweep_orphaned_running(
            sessionmaker, grace_seconds=settings.orphaned_running_grace_seconds, now=now
        )
        approvals = await sweep_expired_approvals(
            sessionmaker, timeout_hours=settings.approval_wait_timeout_hours, now=now
        )
        leases = await sweep_expired_leases(sessionmaker, now=now)
        await sweep_terminal_open_attempts(sessionmaker, now=now)  # closes attempts left open by a rolled-back image
        events_deleted = await sweep_old_execution_events(
            sessionmaker, retention_days=settings.execution_events_retention_days, now=now
        )
        print({
            "orphaned_running": orphaned,
            "approvals_expired": approvals,
            "leases_expired": leases,
            "events_deleted": events_deleted,
        })
    finally:
        await engine.dispose()


# psycopg async needs a selector event loop on Windows (asyncio.run uses the Proactor loop there).
with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
    runner.run(main())
```

The three attempt/approval results are `SweepResult` values: inspect `marked_failed` and `errored`, not just `scanned`. Approval expiration is disabled when `APPROVAL_WAIT_TIMEOUT_HOURS=0`. The orphan sweep requires `status='running'`, no lease expiry, and `runningSince` older than the configured positive claim grace; its update rechecks these predicates. The lease sweep requires a running row with an expired lease and rechecks that exact lease expiry before failing it. A live lease or a fresh resumed attempt must survive regardless of the original `startedAt`.

If a customer-impacting execution needs a manual SQL transition instead, inspect and lock that **specific execution**, then use the current attempt predicates in the same transaction. Replace the execution/incident placeholders and use the deployment's actual `ORPHANED_RUNNING_GRACE_SECONDS` (120 seconds below is only the default):

```sql
BEGIN;
SET LOCAL TIME ZONE 'UTC';

SELECT id, status, running_since, lease_owner, lease_expires_at
FROM workflow_executions
WHERE id = '<execution-id>'
FOR UPDATE;

UPDATE workflow_executions
SET status = 'failed',
    failure_code = CASE
        WHEN lease_expires_at IS NOT NULL THEN 'lease_expired'
        ELSE 'orphaned_running'
    END,
    error = 'Manually failed during incident <incident-id>',
    completed_at = now(),
    running_since = NULL,
    lease_owner = NULL,
    lease_expires_at = NULL
WHERE id = '<execution-id>'
  AND status = 'running'
  AND (
      lease_expires_at < now()
      OR (
          lease_expires_at IS NULL
          AND running_since IS NOT NULL
          AND running_since < now() - interval '120 seconds'
      )
  )
RETURNING id, status, failure_code;

COMMIT;
```

The lock prevents renewal/resume between inspection and the update, and the conditional update still protects a live lease or recent attempt. Zero updated rows means leave it alone: it is no longer an eligible abandoned attempt. Never bulk-fail rows by their original creation/start time. A legacy lease-less row with null `running_since` needs separate investigation; age alone does not prove abandonment. These procedures retain checkpoints and pending writes and never enqueue automatic replay. Review already-started external effects before deliberately creating any replacement execution.

On a non-Cloud-Run host with `EXECUTION_SWEEPER_INTERVAL_SECONDS > 0`, expect `execution_sweeper: started (interval=...s, orphan_grace=...s, approval_timeout=...h)` once at boot. That local loop handles lease-less orphan attempts and opt-in approval expiration; lease expiry and event retention require `/internal/sweep` or the full manual sweep above. Check the interval and lifespan wiring if the local loop did not start.

### MCP server returning bad data

```
1. The base64-blob sanitiser (src/mcp/sanitize.py) handles this defensively, but if a different shape of malformed response is causing failures:
2. Disable the offending MCP server (Admin → Tools & MCP → MCP servers → toggle enabled=false). Workflows that reference it will fail fast with a clear error.
3. Investigate the server's actual response with `curl -X POST <mcp-url>/rpc -d '{"method":"tools/list",...}'` to see the raw shape.
4. If a sanitiser update is needed, that's a code change → release path; not a runtime mitigation.
```

### Memory / CPU exhaustion on backend host

```
1. Identify the runaway with the host's metrics (`top` / `htop` if you have shell access)
2. Common culprits: a huge document upload, a workflow with an iteration cap that's too high, a memory leak in a recently changed dependency
3. Restart the affected replicas one at a time; new replicas pick up traffic without a service interruption
4. Profile in a non-production replica if the issue persists
```

### Auth misconfigured (no one can sign in)

```
1. Check that ENVIRONMENT, JWT_SECRET and ENCRYPTION_KEY are set on the backend, NEXTAUTH_SECRET and NEXTAUTH_URL on the frontend, and (for SSO) SSO_ENABLED, SSO_AZURE_AD_TENANT_ID, SSO_AZURE_AD_EXPECTED_AUDIENCE on the backend and AZURE_AD_* on the frontend
2. If JWT_SECRET was rotated unintentionally: roll back to the previous secret version (all sessions signed with the new one are lost either way) and tell users to sign in again
3. If Azure AD app misconfigured: validate the reply URL matches the deployment's hostname exactly; redeploy if needed
4. Do NOT set ENVIRONMENT=development on a public deployment as an emergency sign-in: it turns on the dev-mode fallback (ADR-0015), under which a request without a token is treated as the `dev` user, and it switches off the production configuration checks. Standalone email + password sign-in still works when SSO is broken; for a locked-out admin, use the SQL promotion in admin-operations.md or a password reset
```

## 5. Resolve

After mitigation has stabilised the customer-impact:

1. **Confirm with the customer** that they're seeing recovery. ("Are your workflows running again?")
2. **Send the resolution status update**:

   > "Resolved at *<time>*. Symptoms: *<what they saw>*. Mitigation applied: *<what we did>*. We'll send a postmortem within *<SLA>*."

3. **Update the public status page** (managed customers) with the incident as resolved.
4. **Close the war room** — but archive the channel; you'll need it for the postmortem.

## 6. Postmortem

Required for Sev-1 incidents per the SLA. Recommended for Sev-2 incidents that surfaced a previously-unknown failure mode.

The postmortem document follows the template at [`../archive/incident-history/`](../archive/incident-history/) (use any existing entry as a starting point). Required sections:

| Section | Content |
|---|---|
| **Summary** | One paragraph: what happened, what the impact was, what we did. |
| **Timeline** | UTC timestamps from detection to resolution, with key events. |
| **Customer impact** | How many customers, what were they unable to do, did anyone lose data. |
| **Root cause** | Not what triggered the failure; what *allowed* the trigger to cause failure. ("The deploy was bad" is the trigger; "we have no automated check that catches this class of bad deploy" is the root cause.) |
| **Why didn't we catch it sooner?** | Detection-side analysis. |
| **Action items** | Specific, owned, with dates. Each item closes a path the incident exposed. |
| **What went well** | The parts of the response that worked. Worth naming so they don't atrophy. |

Postmortem cadence per [`../saas/sla.md`](../saas/sla.md). For customer-facing postmortems, edit the document to remove sensitive operational details and share with the customer.

File the postmortem under [`../archive/incident-history/`](../archive/incident-history/) with a date-prefixed filename.

## Specific runbooks for known failure modes

The following are responses to incidents we've seen before. They're shorter than the general framework above because the diagnosis is already done.

### Mass execution failures with "model X is marked unavailable"

The Verify probe noticed an LLM model is no longer reachable for the configured key, auto-disabled it, and workflows referencing it now fail fast. This is **expected behaviour** — better to fail clearly than to retry ambiguously.

Mitigation:
1. Admin → Models & keys → Models → find the disabled model
2. Verify it again to confirm it's still unavailable
3. If a replacement model exists (e.g., Google retired `gemini-2.0-flash` → switch to `gemini-2.5-flash`), enable the replacement
4. The agent panel surfaces "(unavailable — pick a replacement)" for affected workflows; designers can swap in the replacement and re-publish

### A run shows a failure code

The execution history API maps `failure_code` to the guidance users see (`src/api/execution_observability.py`). What each code means and what to do:

| `failure_code` | Meaning | Action |
|---|---|---|
| `execution_error` | An executor raised while the graph ran | Read the run's event history and the node error; fix the workflow or provider; user starts a new run |
| `execution_timeout` | The attempt exceeded `EXECUTION_MAX_RUNTIME_SECONDS` (default 1740 s) | Shorten or split the workflow; do not raise the runtime above the 1800 s Cloud Tasks ceiling (runtime plus `EXECUTION_SHUTDOWN_GRACE_SECONDS` must be at most 1800) |
| `lease_expired` | The worker's lease ran out (instance died or stalled); set by `/internal/sweep` | Check Cloud Run restarts/OOM around the time; review external effects before starting a replacement; nothing is replayed automatically |
| `orphaned_running` | A running row with no lease and an old `running_since` | Same as `lease_expired` |
| `checkpoint_missing` | A resume found no saved state | Check the saver tables for the run's `thread_id`; the run failed closed, so the user starts a new run |
| `checkpoint_sync_failed` | Saved state could not be read at the start of a resume; the graph did not run and the state is intact | Fix database reachability, then the user starts a new run (a failed run cannot be resumed or re-queued) |
| `checkpoint_incompatible` | The workflow was edited while paused and the edit changed which paths a step waits for, or the run was paused before ADR-0040 while a step that now waits for all of its paths was mid-wait (some of its paths had reached it and others had not, or all had but it was still about to run again) | None to recover; the user starts a new run (reordering edges alone does not cause this) |

Attempt rows can also carry `closed_by_reconciliation` (a sweep closed an attempt left open by a rolled-back image; informational).

Separately, a run, publish, admin promote, external invoke or resume can be refused with HTTP 422 before anything runs: a workflow with a missing required branch (for example an approval without a `rejected` edge) or a step whose parallel and alternative inputs cannot be waited for (`join_mixed_inputs`) is only a warning on save but a refusal there. (`join_lane_escapes` is a warning only and never refuses.) The fix is in the workflow, not the platform. A scheduled `composer watch` backs off per workflow after a 422 (doubling, capped at 900 s), so a refused workflow does not hammer the API.

### A deploy credential or the release pipeline is compromised

Production deploys use no stored Google key (ADR-0045): GitHub OIDC tokens are exchanged through Workload Identity Federation, and each job gets one least-privilege service account. So there is no key to hunt down, and no JSON key to create or replace. The response is to cut the trust, then investigate.

```
1. Disable the provider so no GitHub token can mint a Google credential:
   gcloud iam workload-identity-pools providers disable composer-repo \
     --workload-identity-pool=github-actions --location=global --project=<project>
   (Or remove the workloadIdentityUser binding of the one identity involved: builder, migrator
   or deployer. Re-enable it only once the cause is fixed.)
2. Pause the pipeline: cancel running "Deploy to production" runs, and reject any pending
   `production` approval.
3. Check what already happened: Actions run history and the `release-evidence` artifacts,
   Cloud Run revisions (`gcloud run revisions list`), Artifact Registry tags, Cloud Audit Logs
   for the three service accounts.
4. If a bad revision is serving, shift traffic back to the last known good one
   (`gcloud run services update-traffic <service> --to-revisions=<rev>=100`).
5. Rotate whatever the compromised identity could read. The migrator reads the Neon direct
   URL (rotate the Neon password); the deployer reads nothing but can run revisions as the
   runtime accounts; the runtime accounts read the production secrets. See the order in
   secrets.md "Credential inventory and rotation".
6. Re-enable the provider only after the workflow file, environments and branch rules have been reviewed.
```

A leaked `PRODUCTION_SMOKE_PASSWORD` is the lowest-impact case: the account is non-admin and owns nothing. Change its password in the app and update the `production-deploy` environment secret. For leaked provider or application keys, follow [secrets.md](secrets.md#when-a-key-leaks-or-is-abused).

### "Stuck running" execution rows

`POST /internal/sweep` conditionally fails expired leased attempts and lease-less orphan attempts. To act sooner than the configured scheduler cadence, follow "Sweeper isn't running" above. A months-old execution with a live lease or a fresh `running_since` may be healthy; do not fail it based on `started_at`.

### Highspot MCP returning huge base64 responses

The base64-blob sanitiser handles this. If a customer reports it's still happening:
1. Confirm the sanitiser path is wired (`grep strip_binary_blobs src/mcp/base.py`)
2. Look at the raw MCP response in LangSmith — has Highspot changed the response format?
3. If yes, update the sanitiser to handle the new format, ship a patch release

### Customer's external invoke returns 401 unexpectedly

Most common cause: the customer's API key was revoked or expired. Confirm via the runs API keys page. If the key is fine:
1. Check that the workflow is still `isProduction=true` (someone may have unpublished it)
2. Check that the workflow's owner exists and is `isActive=true`
3. Check the rate-limit bucket for that API key (is it being throttled?)
4. Backend logs around the failed call will show the exact rejection reason

### LangSmith traces stop appearing

1. Check that `LANGCHAIN_TRACING_V2=true` is still set
2. Check that `LANGCHAIN_API_KEY` is valid (LangSmith may have rotated keys)
3. Check the LangSmith status page for an outage
4. Tracing failures don't break execution — workflows continue to run; you just lose the trace data

## Coordinating with the customer

For Sev-1 with material customer impact:

- **Set up a dedicated war-room channel** (Slack Connect / Teams / shared Zoom). The channel persists across the incident; updates flow there.
- **Update at the cadence in [`../saas/sla.md`](../saas/sla.md)** — every 1 hour for Sev-1, every 4 hours for Sev-2. Even "no progress, still investigating" is better than silence.
- **Don't speculate on root cause** until you have evidence. Premature attribution backfires when the real cause turns out to be different.
- **Be honest about ETA**: "We don't have an ETA yet" is better than a date you'll miss.
- **Summarise at the end** with a clear "resolved" message and a commitment to a postmortem.

## What we don't do during incidents

- **Don't disable monitoring** to silence noise. Investigate the noise; that's signal.
- **Don't push speculative fixes** to production without testing — your "fix" can become the next incident.
- **Don't deflect blame to the customer** unless their action is genuinely the cause. Even then, be careful with the language.
- **Don't promise features as compensation** — service credits per the SLA, not improvised offers.
- **Don't hide the postmortem** — internal versions can stay internal; the customer-facing version is shareable.

## Adjacent docs

- [`../saas/sla.md`](../saas/sla.md) — severity classification + response targets
- [disaster-recovery.md](disaster-recovery.md) — recovery procedures referenced from mitigation steps
- [observability.md](observability.md) — what to look at while investigating
- [`../saas/support.md`](../saas/support.md) — the customer-facing comms channels
- [`../archive/incident-history/`](../archive/incident-history/) — past postmortems for pattern recognition
