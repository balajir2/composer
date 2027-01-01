"""Hard spend caps: detach billing once a budget is spent.

Cloud Billing budgets publish their current spend to a Pub/Sub topic several
times an hour. When a report's cost reaches its budget amount, this function
detaches the projects that budget covers: only its own projects for a
per-project budget, every project on the billing account for an account-wide
one. Billing data lags by hours, so these are backstops, not exact caps.

The budget's scope is looked up on every report, not only when it is reached,
so a missing permission shows up in the log at once. If the lookup fails when
a budget is reached, every project is detached: a cap that cannot tell what
it covers must still stop spend.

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
from google.cloud.billing import budgets_v1

from scope import budget_project_numbers, projects_to_detach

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
    client = billing_v1.CloudBillingClient()
    budget_name = f"billingAccounts/{account_id}/budgets/{attributes.get('budgetId', '')}"
    try:
        found = budgets_v1.BudgetServiceClient().get_budget(name=budget_name)
        scope = budget_project_numbers({"projects": list(found.budget_filter.projects)})
        log.warning("budget %s covers %s", payload.get("budgetDisplayName"), scope or "every project")
    except Exception:
        log.exception("could not read the scope of %s; treating it as account-wide", budget_name)
        scope = None
    if cost < budget:
        return

    protected = _protected()
    linked = [
        info.project_id
        for info in client.list_project_billing_info(name=f"billingAccounts/{account_id}")
        if info.billing_enabled
    ]
    if protected:
        log.info("protected, never detached: %s", sorted(protected))

    def resolve(number: str) -> str:
        return client.get_project_billing_info(name=f"projects/{number}").project_id

    def detach(scope_numbers: list[str] | None) -> list[str]:
        return projects_to_detach(
            scope_numbers,
            linked=linked,
            resolve=resolve,
            protected=frozenset(protected),
            own=os.environ.get("GOOGLE_CLOUD_PROJECT", ""),
        )

    try:
        targets = detach(scope)
    except Exception:
        log.exception("could not resolve the projects of %s; detaching every project", budget_name)
        targets = detach(None)

    if _dry_run():
        log.warning("DRY RUN: budget reached; would disable billing on %s", targets)
        return

    for project in targets:
        try:
            client.update_project_billing_info(
                name=f"projects/{project}",
                project_billing_info=billing_v1.ProjectBillingInfo(billing_account_name=""),
            )
            log.warning("billing disabled on %s", project)
        except Exception:
            log.exception("could not disable billing on %s", project)
