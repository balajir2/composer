# Composer

<img width="1907" height="846" alt="image" src="https://github.com/user-attachments/assets/c0fe9110-b7dc-47a0-9e54-2ba4ac45a5d7" />

> **Design, govern, and operate agentic AI workflows.**
> Composer combines a visual workflow canvas with a durable LangGraph runtime, enterprise tools,
> human approvals, published APIs, and node-level execution visibility.

[![Status](https://img.shields.io/badge/status-early%20commercial-blue)](docs/overview.md#product-status)
[![Tests](https://img.shields.io/badge/tests-3592%20collected-success)](#testing)
[![Stack](https://img.shields.io/badge/stack-FastAPI%20%7C%20Postgres%20%7C%20LangGraph%20%7C%20Next.js-blueviolet)](docs/architecture.md)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

---

## Start here

| If you are... | Read... |
|---|---|
| Evaluating product capabilities | [Product Capabilities](docs/product-capabilities.md) and [Overview](docs/overview.md) |
| Building your first workflow | [Getting Started](docs/getting-started.md) and [Designer Guide](docs/designer-guide.md) |
| Performing technical diligence | [Architecture](docs/architecture.md), [Decisions](docs/decisions.md), and [Improvement Backlog](docs/claude-improvement-backlog.md) |
| Evaluating security or procurement | [Security](docs/saas/security.md), [Compliance](docs/saas/compliance.md), and [SaaS Overview](docs/saas/overview.md) |
| Deploying or operating Composer | [Operations](docs/operations.md) |

Composer is a functioning end-to-end platform with broad feature coverage and substantial
automated tests. It is best described today as an **early commercial product**: ready for serious
evaluation and dedicated deployments, with a transparent hardening roadmap for scaled managed
service operation.

---

## What Composer does

Composer turns a visual node graph into a running, observable, resumable AI workflow:

1. **Author**: a designer drags nodes onto a React Flow canvas — Start, agents, HTTP, vector DB, if-else, while, human-approval, MCP tool calls, and more — and connects them with edges that carry data and control flow.
2. **Validate**: Composer compiles the graph into a Pydantic-validated workflow definition with size + safety guards (100 node cap, 200 edge cap, sandboxed expression evaluation, sandboxed code execution). A half-wired canvas still saves, with warnings (an unconnected `approved`/`rejected`/`true`/`false` exit, or a step whose parallel and alternative inputs cannot be waited for); the same problems are refused with a 422 on run, publish, admin promote, external invoke, and resume.
3. **Execute**: at run time, Composer translates the graph into a [LangGraph](https://github.com/langchain-ai/langgraph) state machine, drives it to completion (or to an interrupt for human approval), and persists checkpoints after every node.
4. **Stream**: clients subscribe to the run via WebSocket (`/executions/{id}/ws`) and watch `node_started` → `node_completed` events flow in real time.
5. **Resume**: paused workflows pick up exactly where they left off after a human approval — given in-app or via a one-click emailed link — even across process restarts.
6. **Publish**: a workflow becomes an external API endpoint (`POST /api/run/{slug}`) that customers' systems can call with a per-user API key — sync (block until done) or async (fire-and-forget with a stream URL).

The whole loop is what most agentic-AI teams build from scratch: prompt + tool definitions + retry logic + human approval + durable execution history + operational visibility. Composer ships it as a single product. A dedicated immutable administrator audit log remains a roadmap item (there is no metrics or trace export; in-app Insights covers run health); see [SaaS Security](docs/saas/security.md#logging--audit-trail).

---

## What you can build

| Pattern | What the workflow looks like |
|---|---|
| **RAG pipeline** | Upload a PDF / DOCX / Markdown → in-memory text extraction → chunk + embed → upsert into Pinecone / Qdrant / Chroma / Weaviate / Milvus → at query time, retrieve top-k → grounded LLM answer |
| **Multi-source research agent** | Tavily web search + Firecrawl page scrape → join results → structured-extraction agent → CRM-shaped JSON output |
| **Classify-and-branch ticket triage** | Classifier agent emits `{urgent, category, summary}` JSON → if-else branches on `urgent` → specialist agents draft urgent or standard replies |
| **Document → action items → email** | Upload a meeting transcript → extraction agent emits action items as JSON → drafting agent writes a polished follow-up referencing each item |
| **Human-in-the-loop approval** | Agent drafts content → `user-approval` node pauses execution → reviewer approves or rejects inline on the designer canvas, on the runs page, or via a one-click emailed link (no Composer login required) → branched routing on the verdict |
| **Slide deck generation** | Tavily-grounded research → Gamma AI node renders a slide deck → final agent surfaces the published URL |
| **Lead enrichment** | Company name in → multi-source research → schema-validated profile out (industry, size, products, recent news, executives, competitors) |
| **Code review assistant** | Diff in → review agent flags issues with severity tags → guardrails screen the *output* for accidental secret leaks → branched delivery |

**21 reference templates** ship out of the box covering each pattern above and more — see [`docs/designer-guide.md`](docs/designer-guide.md).

---

## Core capabilities

### 26 node types

| Category | Nodes |
|---|---|
| **Boundary** | `start` (workflow input), `end` (terminate), `note` (canvas annotation) |
| **AI / LLM** | `agent` (multi-turn LLM with tool-calling, structured output, MCP support), `extract` (single-shot structured extraction) |
| **Tools / Integration** | `mcp` (Model Context Protocol — static or OAuth-bound), `http` (any external HTTP API), `vector-db` (query + upsert across 5 providers), `gamma-ai` (slide generation), `email` (Resend delivery; a blank From uses the platform sender `RESEND_FROM_EMAIL`), `arcade` (Arcade tools), `jira` (Jira Cloud issue create/search/update/transition/comment, per-node encrypted credentials), `confluence` (Confluence Cloud page create/update/get + content properties, per-node encrypted credentials), `file-trigger` (visual-only folder-watch config for the `composer watch` CLI or the Google Drive OAuth poller), `file-write` (writes generated content to a file — md/docx/pdf/html), `download-pdf` (renders HTML or Markdown to a PDF and writes it via a storage provider) |
| **Data flow** | `set-state` (write a variable), `transform` (sandboxed expression with optional named output), `data-transform` (collection mapping), `join-chunks` (concatenate text chunks with separator/prefix/suffix), `join` (an optional, explicit merge point; alternatives such as if-else or approval outcomes merge, while any step, a Join included, reached by parallel paths waits for every path and runs once) |
| **Control flow** | `if-else` (boolean branch), `decision` (LLM- or TypeSafe-backed judgment call, binary or multi-option choice), `while` (bounded loop, max 100 iterations), `user-approval` (pause for human verdict; optionally emails the approver a one-click approve/reject link, no login required) |
| **Safety** | `guardrails` (LLM-based PII / moderation / jailbreak / hallucination classifiers, runs concurrently) |

### LLM provider support

- **4 providers**: Anthropic Claude, OpenAI, Google Gemini, Groq
- **Per-model verification**: every model in the catalog gets a real minimal-completion probe (1 token for Anthropic/Google/Groq; 16 for OpenAI, whose current models need headroom past hidden reasoning tokens); auto-disabled on `unavailable` so retired models disappear from designer dropdowns
- **Runtime pre-flight**: agent executor refuses to start on a disabled model with a clear error
- **Centralised key management**: keys live encrypted in Postgres (AES-256-GCM); admin UI tests + rotates them; optional sync to deployment env vars

### Vector database support

- **5 providers** with both query and upsert: Pinecone, Qdrant, Chroma, Weaviate, Milvus
- **OpenAI text-embedding-3-small** for embeddings (configurable)
- **Auto-chunking** for string input on upsert — character window with configurable overlap
- **Stable IDs** for idempotent re-upserts (sha1 / UUIDv5 per provider's native idiom)

### Tool & MCP integration

- **6 built-in tool providers**: Tavily (search), Firecrawl (scrape), Serper (Google search), Browserless (headless Chrome), Gamma (slides), Arcade (tool platform)
- **Full MCP support**: static-auth servers and full OAuth-flow servers (RFC 8707 resource binding for Highspot-grade integrations)
- **Shared MCP servers**: admin can flip an `isShared` flag — one OAuth token serves the team
- **Defensive sanitisation**: MCP responses are scanned for base64-encoded binary content and replaced with metadata-only stubs before the agent sees them (prevents context-window OOM from Highspot xlsx-style fetches)
- **Manual tools/list calling**: bypasses providers' native MCP connector to handle servers with very large tool definitions

### Authentication & authorisation

- **Three-layer auth**: NextAuth v5 (frontend session) → Composer JWT HS256 (backend) → per-user API keys (`ck_...`, bcrypt-hashed) for external invokes
- **Sign-in**: email and password (standalone) or the host platform's JWT (embedded); no SSO integration (the legacy Azure AD path was removed on 2026-12-18)
- **RBAC**: admin / member roles with explicit `Depends(ensure_admin)` enforcement at every API surface
- **404 not 403** on cross-user reads — existence isn't leaked
- **Owner-only delete** even for admins — protects against accidental erasure of another user's work
- **Password reset, two paths**: admin-forced reset (temp password, `mustChangePassword` gate) and self-service "Forgot password?" email link — both share one `password_change` JWT mechanism
- **Workflow sharing**: owners (or admins) grant/revoke full read+write access to other users via `WorkflowAssignment`, independent of the single `userId` owner field that still governs delete/transfer

### Real-time & resilience

- **WebSocket streaming** of `node_started` / `node_completed` / `node_failed` / `workflow_completed` / `approval_required` events
- **Resumable execution** via LangGraph checkpoints stored in Postgres (the official `AsyncPostgresSaver` tables) — paused workflows survive process restarts. If a paused workflow is edited so the paths into a waiting step change, the resume fails closed with `checkpoint_incompatible` rather than completing without that step
- **Attempt-health sweepers** — expired processing leases and lease-less orphaned attempts are conditionally failed without replaying workflow side effects; durable threads and checkpoints are retained
- **Approval-timeout sweeper** — optionally auto-fails `waiting_approval` executions after an operator-configured threshold; disabled by default so durable threads may wait for months subject to retention
- **Resilient detached-task wrapper** — async invocations stamp `failed` to the row even on uncaught crash or worker shutdown
- **Designer autosave** — 3s-debounced background save (same `PUT /workflows/{id}` path as manual Save) with an `idle → dirty → saving → saved/error` status indicator and a `beforeunload` guard against closing the tab with unsaved changes

### Observability

- **LangSmith tracing** on every workflow run (when configured) — full prompt + tool-call detail
- **Application and host logs** through Python logging; collection, formatting, retention, and alerting depend on the deployment platform
- **Execution lifecycle view** — the run-details page shows a status summary and a per-attempt timeline with safe failure guidance; admins also see thread ID, failure code, and lease diagnostics. Failed runs carry a `failureCode` (`execution_timeout`, `lease_expired`, `orphaned_running`, `execution_error`, `checkpoint_missing`, `checkpoint_incompatible`, `checkpoint_sync_failed`)
- **Safe exception logging** — logs carry `exception.type`, `exception.chain`, and `exception.frames` fields, never exception messages or file paths
- **Durable execution history** in Postgres — execution state, node results/timing, approvals, and persisted WebSocket events; this is operational history, not a complete immutable administrator audit ledger
- **OpenAPI spec** auto-generated from FastAPI; consumed by the frontend's typed API client

### Document handling

- **In-memory text extraction** for PDF (pypdf), DOCX (python-docx), Markdown, TXT — no persistence, no S3 dependency
- **Document type** as a first-class Start-node input — designers expose a file picker; the engine sees a regular text variable downstream

### Hardening

- **Sandboxed expression evaluation** with simpleeval — no `eval()`, `exec()`, dunder access, or imports
- **No arbitrary code execution**: `transform` and `data-transform` evaluate expressions with `simpleeval` (never `eval()`); there is no Python sandbox node
- **AES-256-GCM at rest** for LLM API keys, MCP OAuth tokens, and other secrets
- **Postgres-backed token-bucket rate limiting** per route per actor, correct across Cloud Run instances (limits in [docs/api-reference.md](docs/api-reference.md#rate-limits))
- **Size caps**: 100 nodes, 200 edges, 1 MB execution input, 10 MB document upload
- **TLS 1.2+** required everywhere

---

## Quick start

**Prerequisites:** Python 3.11 or 3.12, Node.js 24 (for the frontend only; the backend needs no Node.js), [`uv`](https://docs.astral.sh/uv/), a Postgres 15+ database, and an API key for at least one LLM provider (Anthropic, OpenAI, Google, or Groq).

```bash
# 1. Clone + install
git clone https://github.com/balajir2/composer.git
cd composer
uv sync --all-extras
cd frontend && npm install && cd ..

# 2. Configure
cp .env.example .env
# Edit .env: DATABASE_URL, JWT_SECRET, ENCRYPTION_KEY, ANTHROPIC_API_KEY (or any LLM provider)

# 3. Database + reference templates
uv run alembic upgrade head          # builds the schema on an empty database
uv run python -m scripts.seed_templates

# 4. Run (Windows shortcut: opens both servers in fresh windows)
.\scripts\dev.ps1                                   # backend on 8001, frontend on 3000

# Or start them manually:
uv run uvicorn src.main:app --reload --port 8001   # backend
cd frontend && npm run dev                          # frontend (in another terminal)
```

Open http://localhost:3000 and click into the Templates gallery to start building. Full walkthrough: [`docs/getting-started.md`](docs/getting-started.md).

In **dev mode** (no `ENVIRONMENT=production` env var set) Composer accepts an unauthenticated fallback user `dev`, so you can start clicking around immediately without creating an account.

---

## How execution works

```
┌────────────────────────────────────────────────────────────────────┐
│                  Browser (Next.js 16 frontend)                     │
│   Designer canvas (React Flow)  •  Runs page  •  Admin console     │
└────────┬─────────────────────────┬─────────────────────────┬───────┘
         │ JWT (NextAuth)          │ WebSocket               │ JWT
         ▼                         ▼                         ▼
┌──────────────────────────────────────────────────────────────────────┐
│              FastAPI backend (src/main.py routers)                   │
│  /workflows /executions /api/run/{slug} /uploads /admin/* /events    │
└────────┬──────────────┬──────────────┬──────────────┬────────────────┘
         │              │              │              │
         ▼              ▼              ▼              ▼
   ┌──────────┐    ┌─────────┐    ┌──────────┐   ┌──────────────┐
   │LangGraph │    │Postgres │    │   MCP    │   │     LLM      │
   │executor  │◄───┤(psycopg)│    │ servers  │   │  providers   │
   │+executors│    │         │    │(HTTP/SSE)│   │ (Anthropic / │
   │          │    │         │    │          │   │  OpenAI/...) │
   └──────────┘    └─────────┘    └──────────┘   └──────────────┘
```

A workflow is a JSON pair of `nodes[]` + `edges[]`. The executor:

1. **Loads** the workflow row, validates against a Pydantic discriminated union over node `type`.
2. **Compiles** a LangGraph `StateGraph`. Plain edges become plain edges; `if-else` / `while` / `user-approval` edges become conditional edges keyed off the source node's branch label.
3. **Runs** `compiled.ainvoke(...)`. Each node receives the current state and returns a delta; LangGraph's reducers merge deltas back. Checkpoints persist after every node.
4. **Pauses** at `user-approval` via LangGraph's `interrupt()`. The execution row flips to `waiting_approval`; the original API call returns; the run resumes when `POST /executions/{id}/resume` arrives — from the canvas, the runs page, or (if the node has an `approverEmail` set) a signed one-click Approve/Reject link emailed to the approver and resolved by the public `GET /approvals/email/{token}` endpoint, no Composer account needed.
5. **Persists and emits** sequence-numbered events in Postgres. `LISTEN/NOTIFY` wakes connected WebSocket handlers, and reconnecting clients can replay missed events by sequence number.
6. **Persists** the terminal state (status, output, variables, node results, error) to the execution row before returning.

Deeper architecture: [`docs/architecture.md`](docs/architecture.md).

---

## Stack

| Layer | Choice |
|---|---|
| **Backend runtime** | Python 3.11 / 3.12, FastAPI, Pydantic v2 |
| **ORM** | SQLAlchemy 2.x async on psycopg 3, Alembic migrations |
| **Database** | Postgres 15+ (Neon-compatible, includes PITR) |
| **Orchestration** | LangGraph Python + LangChain |
| **LLM providers** | Anthropic Claude · OpenAI · Google Gemini · Groq |
| **Vector DBs** | Pinecone · Qdrant · Chroma · Weaviate · Milvus (query + upsert) |
| **Tool providers** | Tavily · Firecrawl · Serper · Browserless · Gamma · Arcade · MCP (static + OAuth) |
| **Frontend** | Next.js 16 App Router, React 19, TypeScript 5.9, Tailwind 4, shadcn/ui, React Flow (Node 24) |
| **Auth** | NextAuth v5 (Credentials) · Composer JWT (HS256) · per-user API keys |
| **Real-time** | WebSocket — node-by-node execution events |
| **Encryption at rest** | `cryptography` AES-256-GCM |
| **Sandboxing** | `simpleeval` (expressions); `e2b-code-interpreter` is a declared dependency but no node uses it |
| **Tests** | pytest + pytest-asyncio (3,592 collected on 2026-11-28), Vitest (304 tests), Playwright |
| **Tooling** | `uv` · `ruff` · `pyright` (strict) · Alembic migrations |

Why each piece was chosen, with alternatives considered: [`docs/decisions.md`](docs/decisions.md) (full ADR record).

---

## Documentation

| If you want to... | Read |
|---|---|
| **Understand what Composer is and why** | [`docs/overview.md`](docs/overview.md) |
| **Run it locally and build your first workflow** | [`docs/getting-started.md`](docs/getting-started.md) |
| **Build workflows on the canvas** | [`docs/designer-guide.md`](docs/designer-guide.md) — every node type with examples |
| **Operate Composer in production** | [`docs/operations.md`](docs/operations.md) + the runbooks under [`docs/operations/`](docs/operations/) |
| **Manage users / keys / models / MCP servers** | [`docs/admin-guide.md`](docs/admin-guide.md) |
| **Understand the internals** | [`docs/architecture.md`](docs/architecture.md) |
| **Call the HTTP API** | [`docs/api-reference.md`](docs/api-reference.md) |
| **Trace an engineering decision** | [`docs/decisions.md`](docs/decisions.md) — full ADR record |
| **Host Composer as a SaaS** | [`docs/saas/`](docs/saas/) — security, privacy, compliance, SLA, pricing, legal templates |
| **See what changed** | [`CHANGELOG.md`](CHANGELOG.md) |

### Hosting Composer as a SaaS

The [`docs/saas/`](docs/saas/) folder is the customer-facing layer for anyone running Composer for paying customers:

- [security](docs/saas/security.md) · [privacy](docs/saas/privacy.md) · [compliance](docs/saas/compliance.md) · [multi-tenancy](docs/saas/multi-tenancy.md)
- [SLA](docs/saas/sla.md) · [support](docs/saas/support.md) · [pricing](docs/saas/pricing.md) · [roadmap](docs/saas/roadmap.md)
- [customer onboarding journey](docs/saas/customer-onboarding.md)
- [legal templates](docs/saas/legal/) — Terms of Service, Privacy Policy, Acceptable Use, DPA, Sub-processors (review with counsel)

Operational runbooks under [`docs/operations/`](docs/operations/) cover [production deployment](docs/operations/production-deployment.md), [incident response](docs/operations/incident-response.md), [disaster recovery](docs/operations/disaster-recovery.md), [observability](docs/operations/observability.md), and [scaling](docs/operations/scaling.md).

---

## Testing

```bash
# Everything CI runs
uv run ruff check src tests && \
uv run ruff format --check src tests && \
uv run pyright src tests && \
uv run pytest -m "not integration"

# Frontend gates (CI runs format:check, lint, type-check, test, build)
cd frontend && npm run format:check && npm run lint && npm run type-check && npm test && npm run build
# Lint is a local check only (not in CI): npm run lint
```

The current tree collects **3,835 backend tests** (verified 2026-12-02: 2,794 unit and 1,041 integration-marked, 21 of them `live`), plus **503 frontend Vitest tests** in 70 files.
Integration tests that require real Postgres or external providers are environment-gated. The
frontend adds Vitest component/unit coverage and Playwright end-to-end suites. Pyright runs in
strict mode.

---

## Repository layout

```
composer/
├── src/                              # FastAPI backend
│   ├── main.py                       #   App entry + router wiring + lifespan
│   ├── api/                          #   REST + WebSocket endpoints (workflows, executions, run, uploads, admin, mcp_servers, ...)
│   ├── engine/                       #   LangGraph executor + workflow Pydantic models + event bus
│   ├── executors/                    #   Executable node implementations
│   ├── llm/                          #   Provider dispatch (Anthropic / OpenAI / Google / Groq)
│   ├── mcp/                          #   MCP client + OAuth + base64-blob sanitiser
│   ├── tools/                        #   Built-in tool providers (Tavily, Firecrawl, ...)
│   ├── vectordb/                     #   5 vector DB providers with query + upsert
│   ├── security/                     #   Auth, JWT, encryption, rate limiting, password hashing
│   ├── db/                           #   SQLAlchemy models + repos + Alembic revisions (src/db/migrations)
│   ├── checkpoints/                  #   LangGraph checkpointer (official Postgres saver)
│   ├── maintenance/                  #   Attempt/approval/event-retention sweepers
│   └── telemetry/                    #   Structured logging (safe exception fields) + correlation IDs + redaction
├── frontend/                         # Next.js 16 app
│   ├── app/                          #   App Router pages: designer/, runs/, admin/, (auth)/
│   ├── components/composer/          #   Canvas, panels, role-aware nav
│   ├── lib/api/                      #   Typed REST clients (OpenAPI-generated schema)
│   └── e2e/                          #   Playwright suite
├── alembic.ini                       # Alembic config; revisions live in src/db/migrations/versions/
├── tests/                            # pytest unit + integration
├── scripts/                          # Operational scripts (seed_templates, link checker, ...)
├── docs/                             # Documentation (see docs/README.md for the index)
└── .github/workflows/                # CI pipelines
```

A deeper map is in [`docs/architecture.md#repository-layout`](docs/architecture.md#repository-layout).

---

## Status

Composer is **operational end-to-end** and in early commercial hardening:

- **Backend**: FastAPI + Postgres + LangGraph, all node types implemented + tested
- **Frontend**: Next.js 16 canvas + runs page + admin console, all role-aware audiences shipped
- **Auth**: standalone username/password, embedded JWT (for hosting Composer as a module inside a larger platform), per-user API keys
- **Reference content**: 21 templates seed into every fresh deployment
- **Operations**: full runbook collection + DR procedures + incident-response playbook
- **SaaS readiness**: security / privacy / compliance / SLA / pricing / legal templates ready for customer review

What's on the road ahead: [`docs/saas/roadmap.md`](docs/saas/roadmap.md).

---

## License

MIT — see [`LICENSE`](LICENSE).
