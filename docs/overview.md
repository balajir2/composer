# Composer — Product Overview

Composer is a visual platform for designing, governing, and operating agentic AI workflows. It
combines deterministic workflow logic, LLM reasoning, enterprise tools, human approval, durable
state, and published APIs in one inspectable system.

## Product status

Composer is an **early commercial product** with an operational backend, visual Designer, Runs and
Approvals experience, administration console, production invocation API, and 21 reference
templates. The current repository collects 3,835 backend tests (2,794 unit and 1,041
integration-marked) plus 503 frontend Vitest tests, alongside Playwright end-to-end suites.

Durable queued execution, cross-instance execution events, and cross-instance rate limits now run
on Cloud Tasks and Postgres (ADR-0033), so the strongest deployment shape is no longer limited by
single-instance assumptions. What's still tracked openly in the
[Improvement Backlog](claude-improvement-backlog.md): a single canonical credential/connection
model (today's per-integration encrypt-at-rest/redact-on-read pattern covers Jira, Confluence,
vector-DB, HTTP, and MCP secrets, but not shared rotation/ownership) and ongoing dependency modernization.

## Who Composer serves

| Audience | What Composer gives them |
|---|---|
| Workflow designers | A canvas for assembling agents, tools, data operations, control flow, approvals, and delivery. |
| Business reviewers | A focused place to inspect work and approve or reject consequential steps. |
| Application developers | Published synchronous/asynchronous APIs and WebSocket execution events. |
| Platform administrators | User, role, model, key, MCP connection, deployment, and execution management. |
| Security and operations teams | Explicit auth boundaries, encrypted key storage, execution records, runbooks, and deployment controls. |

## The product loop

1. **Author** a typed graph on the visual canvas.
2. **Configure** models, tools, credentials, variables, and guardrails.
3. **Test** the draft with real inputs and node-level execution feedback.
4. **Pause and review** using persisted human-approval checkpoints when required.
5. **Publish** the workflow as an authenticated production endpoint.
6. **Operate** it through execution history, live events, logs, and optional LangSmith traces.

## What you can build

- Requirements intake → structured BRD → human approval → Jira work items → notification.
- RAG ingestion and retrieval across Pinecone, Qdrant, Chroma, Weaviate, or Milvus.
- Multi-source research using search, scraping, browser automation, and MCP knowledge systems.
- Support or operations triage with classification, guardrails, branching, and specialist agents.
- Document processing that turns PDF, DOCX, Markdown, or text into structured business output.
- Approval-controlled email and external-system actions.
- Presentation generation through Gamma.
- Published AI workflow APIs embedded in existing products.

## Capability summary

| Area | Shipped capability |
|---|---|
| Workflow design | 26 Designer node types, variables, aliases, branching, judgment-call routing, loops, every step waits for all its parallel paths (barriers), autosave, templates, draft runs. Half-wired canvases save with warnings and are refused at run, publish, and invoke time. |
| AI models | Anthropic, OpenAI, Google, and Groq families; model catalogue and verification; structured output. |
| Enterprise tools | MCP with static/OAuth auth, Jira, Confluence, HTTP (SSRF-guarded), email, Arcade, Gamma, search, scrape, and browser providers. |
| Data | Five vector DBs, ingestion/upsert, retrieval, embeddings, transforms, structured extraction, document upload, folder-watch triggers and file delivery (local disk or Google Drive). |
| Human oversight | Checkpointed approve/reject steps, in-app decisions, emailed decision links with optional attachments, approval records and expiry. |
| Product integration | Published workflow endpoints, per-user API keys, sync/async invocation, idempotent retries, execution cancellation, WebSocket events. |
| Administration | Users, roles, sharing, models, encrypted LLM keys, MCP servers, deployment settings, run history. |
| Insights | In-app Insights page for admins and designers: runs, success rate, failures, speed, approval wait and LLM token counts, live from Postgres; designers see only workflows they own. |
| Operations | PostgreSQL checkpoints, durable Cloud Tasks execution queueing with bounded processing attempts, an execution lifecycle and attempt-timeline view with failure codes, guarded attempt-health sweepers, host logs with safe exception fields, optional LangSmith integration, deployment and incident runbooks. Vendor-neutral telemetry and a dedicated immutable audit ledger remain roadmap items. |

See [Product Capabilities](product-capabilities.md) and the [Designer Guide](designer-guide.md) for
the complete feature catalogue.

## Why Composer is differentiated

### It is workflow-first

Composer does not hide the application inside a prompt. LLM nodes participate in a visible graph
alongside deterministic conditions, bounded loops, transformations, safety checks, approvals, and
delivery actions.

### Human decisions are durable state

Approval is implemented through LangGraph interrupts and PostgreSQL checkpoints. A workflow can
wait without holding compute and resume later with its state intact.

### MCP is part of the platform, not a demo

Composer includes server administration, tool discovery, static and OAuth authentication,
per-user tokens, shared connections, and response sanitization around the Model Context Protocol.

### It is inspectable and deployable

The code, API, schema, tests, architecture decisions, security posture, and operating runbooks are
available in the repository. Prospects can perform technical diligence before committing to a
deployment model.

## Architecture

| Layer | Current choice |
|---|---|
| Backend | Python 3.11/3.12 (3.12 in the container image), FastAPI, Pydantic |
| Workflow runtime | LangGraph and LangChain |
| Persistence | PostgreSQL through SQLAlchemy 2 (async, psycopg 3) with Alembic migrations, and the official LangGraph Postgres checkpointer |
| Frontend | Next.js 16 App Router, React 19, Tailwind 4, shadcn/ui, React Flow |
| Authentication | NextAuth, Composer JWTs, Azure AD/standalone modes, per-user API keys |
| Real-time | WebSocket execution events |
| Security primitives | AES-256-GCM, bcrypt, sandboxed `simpleeval` expressions (no arbitrary code execution) |
| Observability | Structured logs and optional LangSmith traces |

The architecture is sound for the product. The frontend already runs Next.js 16 and React 19; React Flow is still on the 11.x line. The archived Prisma Client Python dependency that
earlier versions of this page flagged is gone: ADR-0035 replaced it with SQLAlchemy 2 and Alembic,
and ADR-0037 records its removal. See [Architecture](architecture.md) and
[Engineering Decisions](decisions.md).

## Evidence and diligence

- [Product Capabilities](product-capabilities.md) — shipped feature catalogue.
- [Architecture](architecture.md) — runtime and data flow.
- [API Reference](api-reference.md) — integration contract.
- [Security](saas/security.md) and [Compliance](saas/compliance.md) — posture and current limits.
- [Changelog](../CHANGELOG.md) — shipped work.
- [Roadmap](saas/roadmap.md) — directional future work.
- [Improvement Backlog](claude-improvement-backlog.md) — known engineering risks and acceptance criteria.

## Where to go next

- Build locally: [Getting Started](getting-started.md).
- Learn the canvas: [Designer Guide](designer-guide.md).
- Deploy and operate: [Operations](operations.md).
- Evaluate a commercial deployment: [SaaS Overview](saas/overview.md).
