# Composer Documentation

> **Maintained by:** Balaji Rajan (`balajirajan@gmail.com`)

Pick the doc that matches what you're trying to do.

Current guides and runbooks describe the present product. Files under `archive/`, and dated files under `superpowers/specs/` or `superpowers/plans/`, are point-in-time engineering records and are not rewritten when implementation changes. The dated `claude-*audit*` files likewise preserve the evidence available at their audit commit; always check their status banner and re-verify against `main`.

## I want to...

| ...do this | ...read this |
|---|---|
| **Review every shipped product capability** | [product-capabilities.md](product-capabilities.md) |
| **Understand what Composer is and why it exists** | [overview.md](overview.md) |
| **Run Composer locally and build my first workflow** | [getting-started.md](getting-started.md) |
| **Understand how the platform works internally** | [architecture.md](architecture.md) |
| **Build workflows in the Designer (nodes, variables, templates, publishing)** | [designer-guide.md](designer-guide.md) |
| **Set up the documented example flows, parameter by parameter** | [user-training-flow-setup.md](user-training-flow-setup.md); the seed script currently contains 21 templates |
| **Manage users, LLM keys, MCP servers, deployment settings** | [admin-guide.md](admin-guide.md) |
| **Deploy and operate Composer in production** | [operations.md](operations.md) |
| **Call Composer's HTTP API or external-invoke endpoint** | [api-reference.md](api-reference.md) |
| **Understand a specific engineering decision** | [decisions.md](decisions.md) (ADR record) |
| **Host Composer as a SaaS — security, privacy, compliance, SLA, pricing** | [saas/](saas/) |
| **Understand what a log line may contain** | [telemetry/signal-catalog.md](telemetry/signal-catalog.md), [telemetry/privacy-and-cardinality.md](telemetry/privacy-and-cardinality.md) |
| **See known gaps and open follow-ups** | [deferred-backlog.md](deferred-backlog.md) |
| **See what's changed recently, and what is live in production** | [/CHANGELOG.md](../CHANGELOG.md) (the *Live in production* heading names the deployed commit) |
| **Review past audits (documentation, system, the 2026-07 improvement backlog)** | [archive/audit-history/](archive/README.md); later documentation audits are summarized in their pull requests |

## By role

- **First-time visitor / stakeholder** — start with [overview.md](overview.md), then skim [product-capabilities.md](product-capabilities.md).
- **Workflow designer / business user** — [getting-started.md](getting-started.md) → [designer-guide.md](designer-guide.md) → [user-training-flow-setup.md](user-training-flow-setup.md) for worked examples.
- **Engineer adding a new node or fixing a bug** — [architecture.md](architecture.md) → [decisions.md](decisions.md). Recent design specs and implementation plans (SQLAlchemy migration, telemetry, Join barrier, AI Builder) are under [superpowers/specs/](superpowers/specs/) and [superpowers/plans/](superpowers/plans/), each with a status line; Phase 1–10 specs are under [archive/phase-history/](archive/phase-history/).
- **Admin** — [admin-guide.md](admin-guide.md).
- **Ops / SRE deploying Composer** — [operations.md](operations.md), then the relevant runbook under [operations/](operations/).
- **API consumer building an integration** — [api-reference.md](api-reference.md).
- **Customer security / GRC reviewer** — [saas/security.md](saas/security.md), [saas/privacy.md](saas/privacy.md), [saas/compliance.md](saas/compliance.md).
- **Customer procurement / legal** — [saas/sla.md](saas/sla.md), [saas/pricing.md](saas/pricing.md), [saas/legal/](saas/legal/).
- **Customer admin onboarding** — [saas/customer-onboarding.md](saas/customer-onboarding.md).

## In-app Documents

Signed-in users read these docs inside Composer (**Documents** in the navigation, `/docs`). The backend serves them from this folder, so a page appears in the app only when it is listed in [`manifest.json`](manifest.json); anything not listed (audits, backlogs, `saas/`, `archive/`, `superpowers/`) is never served. Decision and rationale: ADR-0041 in [decisions.md](decisions.md).

`manifest.json` holds an ordered list of sections, each with its pages:

```json
{
  "sections": [
    {
      "id": "manuals",
      "title": "User manuals",
      "pages": [
        { "slug": "manuals/designer-guide", "title": "Designer guide", "file": "designer-guide.md" }
      ]
    }
  ]
}
```

- `slug` is the URL (`/docs/<slug>`): lowercase letters, digits and hyphens, with `/` between parts, and unique across the manifest.
- `title` is what the app shows in the navigation, search and page header. It comes from the manifest, not from the file's first heading.
- `file` is a path under `docs/`. Page order follows the manifest.

**To add a page:**

1. Write the Markdown file under `docs/` (relative links to other listed pages are rewritten to in-app links; images referenced from a page are served too).
2. Add a page entry to `manifest.json`.
3. Re-include the file in the `docs/*` allow-list in the repository's `.dockerignore` (`!docs/<file>`), and any image it references. The backend image copies only what the manifest lists.
4. Run `uv run pytest tests/unit/documents` and `python scripts/check_doc_links.py`. The link check is a script you run yourself; no CI workflow runs it, while the unit tests do run in CI.

The tests enforce both halves: `tests/unit/documents/test_manifest.py` (valid slugs, no duplicates, every file exists and stays under `docs/`), `test_dockerignore.py` (every listed page and referenced asset ships in the image and unlisted docs do not), `test_docs_secret_scan.py` (no secret-shaped strings in any listed page) and `test_links.py`. The "last updated" date on each page is written at build time by `scripts/record_doc_dates.py` into `docs/.dates.json`.

## SaaS hosting documentation

If you're considering Composer for an enterprise deployment, or operating Composer as a SaaS yourself, the [saas/](saas/) folder is the customer-facing layer:

- [saas/overview.md](saas/overview.md) — what Composer is, the deployment shapes we support
- [saas/security.md](saas/security.md) — security posture, threat model, encryption, vulnerability disclosure
- [saas/privacy.md](saas/privacy.md) — what we collect, retention, sub-processors, GDPR / CCPA mapping
- [saas/compliance.md](saas/compliance.md) — SOC 2 / GDPR / HIPAA stance, audit-log capabilities
- [saas/multi-tenancy.md](saas/multi-tenancy.md) — single-tenant vs. shared-tenant trade-offs and the path between them
- [saas/sla.md](saas/sla.md) — service level objectives, response targets, exclusions
- [saas/support.md](saas/support.md) — channels, tiers, response time commitments
- [saas/pricing.md](saas/pricing.md) — plan template, included quotas, overage policy
- [saas/roadmap.md](saas/roadmap.md) — what's shipped, what's next, what we're explicitly not doing
- [saas/customer-onboarding.md](saas/customer-onboarding.md) — first-week journey from signup to production
- [saas/legal/](saas/legal/) — Terms of Service, Privacy Policy, AUP, DPA, Sub-processors (templates; review with counsel)

The deeper operational runbooks are under [operations/](operations/) — see the [operations.md](operations.md) hub. Of particular note for SaaS:

- [operations/production-deployment.md](operations/production-deployment.md) — end-to-end deployment checklist
- [operations/incident-response.md](operations/incident-response.md) — what to do when production misbehaves
- [operations/disaster-recovery.md](operations/disaster-recovery.md) — backups, restore, RPO / RTO mechanics
- [operations/observability.md](operations/observability.md) — logs, metrics, traces — what to watch
- [operations/scaling.md](operations/scaling.md) — capacity model and when to add more
- [operations/secrets.md](operations/secrets.md) — where secrets live, leak safeguards, and the leaked-key runbook

## Where the historical material went

`docs/archive/` holds material that was load-bearing during the rebuild but is no longer needed for daily reference:

- **`design-history/`** — the remaining 2026-04-15 brainstorming docs and the 2026-04-20 Python port design. Useful for understanding *why* Composer is the way it is.
- **`phase-history/`** — phase-by-phase implementation specs (`specs/`) and plans (`plans/`) from Phases 1–10. The code that resulted is what's authoritative now; these are kept for traceability.
- **`incident-history/`** — postmortems and defect-class write-ups, with status headers showing what landed in Composer for each.

If you find yourself reading archived material to understand the current system, that's a documentation bug — open a PR.
