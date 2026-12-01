# Monthly telemetry maintenance

**Owner:** execution operations

**Frequency:** once per calendar month and after any material logging or deployment change

**Expected time:** 20 to 30 minutes
**Record:** keep the completed record at the bottom of this document or in the team's operations log

This runbook keeps Composer's logs and in-app Insights useful, affordable and safe. Composer has no OpenTelemetry export, collector sidecar, custom metrics, dashboards or alert policies (removed 2026-11-30, ADR-0039), so the review covers Cloud Run, Cloud Logging, Insights and `/ready`. It does not replace incident response, database maintenance or durable audit records.

## Before starting

- Confirm the production project and environment. Never inspect or modify a different customer or staging project by mistake.
- Open Google Cloud Billing reports, Cloud Logging, the Cloud Run `composer-backend` Metrics tab and `/admin/insights`.
- Use a rolling 30-day window and compare it with the preceding 30 days. Record absolute values as well as percentage changes; a large percentage over a tiny sample is not an incident.
- Review the [SLO definitions and measurement limits](telemetry-slos.md) before interpreting a number.

## Monthly checklist

### 1. Cost and volume

- [ ] Record total Google Cloud spend for the current and preceding 30-day windows.
- [ ] Record Cloud Run CPU, memory, request and active-instance cost for the Composer backend.
- [ ] Record billed log bytes in Cloud Logging.
- [ ] Confirm the billing budget and forecast alerts are enabled and reach an actively monitored recipient.
- [ ] Investigate any log-volume cost increase greater than **20%** or **USD 5**, whichever is larger, unless it is explained by comparable growth in production traffic. Reduce unnecessary verbosity first (for example a `LOG_LEVEL=DEBUG` left on); never remove error logs or redaction to save cost.

### 2. Service health and SLOs

- [ ] Confirm the external `/health` availability SLI meets the 99.9% rolling 30-day objective.
- [ ] Confirm `/ready` returns HTTP 200 and reports database `ready`, schema `current` and runtime `ready`.
- [ ] Review the successful execution result in Insights (or the SQL in [telemetry-slos.md](telemetry-slos.md)) using the minimum-sample rule.
- [ ] Review Cloud Run 5xx rate and latency for the window.
- [ ] Investigate any five-minute availability interruption, breached SLO or unexplained gap.

### 3. Log quality and privacy

- [ ] Sample recent logs from successful and failed requests and confirm that authorization headers, cookies, tokens, API keys, connection strings, prompts, model responses, uploaded content, node inputs and outputs, email content and raw exception text are absent. Exception lines carry only `exception.type`, `exception.chain`, `exception.frames` and `exception.root_frames`.
- [ ] Confirm every line from a sampled request carries the same `request_id`.
- [ ] Confirm no field outside the [log contract](../telemetry/signal-catalog.md) and the [privacy contract](../telemetry/privacy-and-cardinality.md) was added to log lines.

Treat any discovered credential, secret, customer payload or personal data in logs as a security incident: restrict access, preserve only necessary evidence, rotate exposed credentials where applicable, and follow the [incident-response runbook](incident-response.md). Do not paste sensitive samples into tickets.

### 4. Access and retention

- [ ] Confirm Cloud Logging access is still limited to approved operators and service accounts.
- [ ] Review IAM changes involving logging, monitoring or service-usage roles.
- [ ] Confirm log retention matches the approved operational retention policy.
- [ ] Confirm no log sink or export route was added without review.

### 5. Dependency and configuration drift

- [ ] Confirm `LOG_LEVEL` and the other logging settings match the approved production configuration.
- [ ] Confirm `LANGCHAIN_TRACING_V2` and the LangSmith project match intent (LangSmith is the only tracing path left).
- [ ] Create separate, reviewable issues or pull requests for required updates.

## Escalation guide

| Finding | Required response |
| --- | --- |
| Secret, credential, customer payload or personal data in logs | Start security incident response immediately; restrict access and rotate exposed credentials as applicable. |
| `/ready` reports database unavailable or schema mismatch | Treat as a deployment/database incident. |
| SLO breach or confirmed production outage | Follow the incident-response severity and communication process. |
| Log cost increase over the monthly threshold | Identify the logger and volume driver; adjust verbosity through a reviewed change. |

## Maintenance record template

Copy this block for each review. Records must contain aggregates and links only, never secrets, payloads or customer data.

```text
Review month:
Completed at (UTC):
Operator:
Production project/environment:

Cost and volume:
- Total GCP spend, current / previous:
- Billed log bytes, current / previous:
- Budget or forecast alerts:

Health:
- /health availability:
- /ready result:
- Successful execution SLI and sample count:
- Cloud Run 5xx rate:

Safety and quality:
- Privacy sample result:
- IAM/retention changes:

Actions opened (owner and due date):
Exceptions accepted (approver and expiry date):
Evidence links:
Final status: healthy / action required / incident opened
```

The monthly review is complete only when every applicable item is checked, every exception has an owner and expiry date, and material findings have a tracked action or incident.
