"""Hard spend cap: detach billing from every project once the budget is spent.

A Cloud Billing budget publishes its current spend to a Pub/Sub topic several
times an hour. When the reported cost reaches the budget amount, this function
unlinks every project on the billing account, which stops all paid services.
Billing data lags by hours, so this is a backstop, not an exact cap.

Environment:
  DRY_RUN             "true" (default) logs what would happen and changes nothing.
                      Set to "false" to arm the cap.
  PROTECTED_PROJECTS  Comma-separated project IDs never detached, for example
                      Composer production: the budget covers the whole billing
                      account, so spend elsewhere (such as a stolen API key in
                      another project) must not take production down. Watch
                      protected projects with their own alert-only budget.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from typing import Any

import functions_framework
from cloudevents.http import CloudEvent
from google.cloud import billing_v1

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("billing-cap")


def _dry_run() -> bool:
    return os.environ.get("DRY_RUN", "true").strip().lower() != "false"


def _protected() -> set[str]:
    raw = os.environ.get("PROTECTED_PROJECTS", "")
    return {p.strip() for p in raw.split(",") if p.strip()}


@functions_framework.cloud_event
def stop_billing(event: CloudEvent) -> None:
    message: dict[str, Any] = event.data["message"]
    payload = json.loads(base64.b64decode(message["data"]).decode("utf-8"))
    attributes: dict[str, str] = message.get("attributes", {})

    cost = float(payload["costAmount"])
    budget = float(payload["budgetAmount"])
    currency = payload.get("currencyCode", "")
    account_id = attributes["billingAccountId"]
    # WARNING, not INFO: the runtime drops INFO, and this line is the only record
    # of the figures behind a decision (missed during the 2026-12-11 outage).
    log.warning(
        "budget %s: cost %.2f of %.2f %s (period from %s)",
        payload.get("budgetDisplayName"),
        cost,
        budget,
        currency,
        payload.get("costIntervalStart"),
    )
    if cost < budget:
        return

    client = billing_v1.CloudBillingClient()
    protected = _protected()
    linked = [
        info.project_id
        for info in client.list_project_billing_info(name=f"billingAccounts/{account_id}")
        if info.billing_enabled and info.project_id not in protected
    ]
    if protected:
        log.info("protected, never detached: %s", sorted(protected))
    # Detach the project this function runs in last, so the others go first.
    own = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
    linked.sort(key=lambda project: project == own)

    if _dry_run():
        log.warning("DRY RUN: budget reached; would disable billing on %s", linked)
        return

    for project in linked:
        try:
            client.update_project_billing_info(
                name=f"projects/{project}",
                project_billing_info=billing_v1.ProjectBillingInfo(billing_account_name=""),
            )
            log.warning("billing disabled on %s", project)
        except Exception:
            log.exception("could not disable billing on %s", project)
