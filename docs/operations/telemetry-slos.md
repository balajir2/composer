# SLIs and SLOs

**Owner:** execution operations. These objectives apply to production and are reviewed monthly. The SLO targets are operational objectives, not customer contract terms; customer commitments remain in [the SLA](../saas/sla.md).

## Service availability SLI

**SLI:** successful external HTTPS checks of the production `/health` endpoint divided by all scheduled checks, measured at one-minute intervals. A success is an HTTP 200 response before the probe timeout. This measures process reachability only; `/health` is not database-aware readiness.

**SLO:** at least 99.9% successful checks over each rolling 30-day window. The external uptime monitor is the source of truth; the application emits no request counters or latency histograms (Cloud Run's built-in request metrics are a cross-check). A five-minute outage is an immediate investigation trigger; the monthly objective is assessed from the probe history.

## Successful execution SLI

**SLI:** completed executions divided by completed plus failed executions in the same UTC window. Canceled executions are excluded because cancellation is an intentional terminal outcome. Waiting approvals and queued/running executions are not yet outcomes and are excluded until terminal.

**SLO:** at least 99.0% successful executions over each rolling 30-day window, with a minimum of 100 terminal executions before publishing a percentage. Below the minimum, report the sample count and mark the window insufficient; do not infer success from zero failures.

Use Insights (`/admin/insights`), or the aggregate database query below. Never use trace volume as the denominator. It matches terminal completion times in a UTC window and returns aggregate status counts only:

```sql
SELECT status, count(*) AS executions
FROM workflow_executions
WHERE status IN ('completed', 'failed')
  AND completed_at >= :start
  AND completed_at < :end
GROUP BY status;
```

The successful ratio is `completed / (completed + failed)`; it is the same success rate Insights shows. No alert policy measures this SLO. For the broader execution count, duration and failure definitions, see [the log and query contract](../telemetry/signal-catalog.md#baseline-query-definitions).

## Burn-rate response

For a 99.0% successful-execution objective, the allowed error budget is 1%. Review both a 1-hour and a 6-hour window in Insights. Escalate to Sev-2 if the failure ratio exceeds 14.4% in both windows and the combined window contains at least 100 terminal executions (14.4x budget burn). Escalate to Sev-1 if it exceeds 36% in both windows and the combined window contains at least 100 executions (36x burn). This guard prevents one failure in a low-traffic service from paging. These thresholds are documented policy: nothing pages automatically on them, so an operator applies them when reviewing Insights or after a report. Provider health does not substitute for the successful-execution SLI.

## Current measurement limits

The application emits no metrics: no HTTP request counters, queue age, claim failures, token or cost metrics, and no provider or WebSocket counters. Insights computes run outcomes and token counts from Postgres, and Cloud Run supplies request-level metrics. Do not create alert filters for signals that do not exist; a blank graph for a nonexistent instrument is not evidence of good health.

## Runbooks

- [Monthly telemetry maintenance](telemetry-monthly-maintenance.md)
- [Monitoring overview](monitoring.md)
- [Execution and availability incident triage](incident-response.md#telemetry-slo-triage)
- [Provider and WebSocket trouble](incident-response.md#provider-and-websocket-trouble)
