# CLAUDE.md — Composer

**This file is auto-loaded by Claude Code. Read it in full before taking any action.**

---

## ⚠️ CRITICAL: Open Agent Builder repo access

The `D:/GitHub/open-agent-builder` directory on this machine contains Open Agent Builder (OAB). You have **READ-ONLY** access to it.

**Allowed:**
- `Read` files, `Glob`, `Grep` — for lookups and behavioral reference
- Browse the code to understand what a feature does
- Check test assertions (OAB's `tests/*.spec.ts`) to understand expected behavior
- Check OAB's git history (`git log`, `git blame`, `git show`) for historical context

**Strictly forbidden:**
- ❌ `Write`, `Edit`, `NotebookEdit` against any file in `D:/GitHub/open-agent-builder`
- ❌ `git add`, `git commit`, `git push`, `git checkout` (except read-only operations like `git log`), `git merge`, `git rebase`, `git reset` — any git command that modifies OAB's state
- ❌ Copy/pasting OAB code into Composer (build fresh, not port)
- ❌ Changing OAB's files even if you find bugs or think you can improve them

If a user asks you to modify OAB while working from the composer repo, refuse and remind them OAB is frozen. The only way to change OAB is to switch to an agent explicitly working in the OAB repo — and even then, the governing rule is "no changes, no fixes."

See §2 below for the full context on why OAB is frozen and how to use it correctly as reference.

---

## What Composer is

A from-scratch Python rebuild of an earlier TypeScript/Convex workflow-automation prototype, on a fresh FastAPI + Postgres + LangGraph stack chosen for portability and enterprise integration.

**Goal:** ship a standalone, self-hostable visual workflow platform on a modern, dependency-light stack, built from the operational lessons of the earlier prototype rather than a line-by-line port.

---

## Authoritative design — read this first

**[`docs/archive/design-history/2026-04-20-composer-python-port-design.md`](docs/archive/design-history/2026-04-20-composer-python-port-design.md)** is the active design. Before any non-trivial work, skim it. Every decision below is documented there with rationale.

Supporting docs in `docs/design/` provide historical context and product/strategic framing. The 2026-04-20 doc supersedes earlier 2026-04-15 ones where they conflict.

---

## ⚠️ Four governing rules (non-negotiable)

1. **Migration plan.** Work follows the 10-phase plan in the design doc (scaffolding → engine → LLM → MCP → executors → approval → more executors → API parity → security → cutover → UI). Don't skip phases.

2. **Open Agent Builder (OAB) is completely frozen.**
   - OAB lives at `D:/GitHub/open-agent-builder`
   - **Never `git commit` in OAB. Never.** Not even critical bug fixes.
   - OAB is read-only behavioral reference for Composer
   - If you find a bug in OAB while using it as reference, log it in Composer's `CHANGELOG.md` as "fixed in Composer"; do NOT fix in OAB

3. **Build fresh, not line-by-line port.**
   - Composer is written idiomatically in Python, not translated from TypeScript
   - Do NOT copy/paste OAB code
   - Do NOT mirror OAB's file structure if a cleaner Python structure exists
   - OAB source is behavioral reference only — read it to understand *what* a feature does, then design *how* in idiomatic Python

4. **Completion = OAB's regression suite passes against Composer.**
   - Objective behavioral parity, not structural parity
   - Internal architecture is free to be cleaner than OAB's
   - Port OAB's ~72 tests to pytest; those are the oracle

---

## Current phase status (as of 2027-01-01)

All ten phases of the original plan are done and Composer is live in production (backend and frontend on GCP Cloud Run, Neon Postgres), released from `main` by `deploy-gcp.yml`: keyless (Workload Identity Federation, no stored Google key), approved by the operator, then a canary with automatic rollback (ADR-0045). The Notes column records what each phase delivered *at the time*; where the platform has since changed (Prisma → SQLAlchemy, in-memory → Postgres rate limits), the later work is listed in the second table.

| Phase | Status | Notes |
|---|---|---|
| 0 — Scaffolding | ✅ Complete | Repo, FastAPI skeleton, `/health`, Prisma placeholder, CI green |
| 1 — Execution engine core | ✅ Complete | LangGraph Python executor, Start+End nodes, Postgres checkpointer, real Prisma schema |
| 2 — Agent + LLM providers | ✅ Complete | Agent executor + 10-iter loop, 4 LLM providers, Tool Provider Framework + 4 providers, MCP skeleton |
| 3a — MCP infrastructure (static auth) | ✅ Complete | DeepWiki + Firecrawl MCP verified end-to-end on `/mcp` streamable HTTP transport |
| 3b — MCP OAuth (Highspot + the six fixes) | ✅ Complete | All six OAB lessons encoded; real-Highspot MCP stack verified to auth boundary |
| 4a — Linear executors (http, set-state, transform, data-transform, extract) | ✅ Complete | 5 executors + simpleeval wrapper + recursive substitution; integration verified against real Anthropic |
| 4b — Control-flow (if-else, while) | ✅ Complete | add_conditional_edges; while cap 100; both if-else branches + while countdown verified against real Neon |
| 7a — Deployment-mode toggle + auth middleware | ✅ Complete | standalone vs embedded; User table; dev-mode fallback (ADR-0015); brought forward from Phase 7 |
| 5a — User-approval + interrupt/resume | ✅ Complete | `interrupt()` pause via `aget_state`; `/executions/{id}/resume`; `Approval` table; both branches verified against real Neon |
| 5b / 9a — execution streaming | ✅ Complete | persisted, sequence-numbered Postgres events streamed over `GET /executions/{id}/ws`, with `LISTEN/NOTIFY` wake-ups and reconnect replay |
| 6a — Note + Join-Chunks | ✅ Complete | note visual-only (skip lock-test from Phase 1); join-chunks concatenates chunk lists with separator/prefix/suffix/metadata; verified against real Neon |
| 6b — Guardrails | ✅ Complete | LLM-classifier (pii/moderation/jailbreak/hallucination); concurrent via asyncio.gather; verified against real Anthropic + Neon |
| 6c — Gamma-AI | ✅ Complete | HTTP integration with gamma.app; 60s/10s/4min polling; exportAs pptx/pdf supported; 13 unit tests, smoke test manual |
| 6d — Arcade | ✅ Complete | HTTP integration with auth-interrupt flow; reuses Phase 5a `/resume`; retry counter MAX_RETRIES=3; 14 unit tests, smoke test manual |
| 6e — Vector-DB | ✅ Complete | 5 providers (Pinecone/Qdrant/Chroma/Weaviate/Milvus) + OpenAI embeddings; provider framework per ADR-0020; ~30 unit tests, smoke test manual |
| 7b — Workflow CRUD | ✅ Complete | GET list/search, GET/PUT/DELETE by id, GET /executions list; owner-only PUT/DELETE; cascade via Prisma; verified against real Neon |
| 7c — API auxiliaries | ⏸ | vector-db test endpoint, config endpoint (optional) |
| 7d — Regression suite port from OAB | ⏸ | deferred; Composer's own suite (3,835 backend tests + 503 frontend unit tests + Playwright e2e, as of 2026-12-02) already covers behavioral parity |
| 8 — Security + hardening | ✅ Complete | authz (private = 404 for non-owner; execution owner-only), size caps (100 nodes / 200 edges / 1 MB input), in-memory token-bucket rate limits, security regression tests; verified against real Neon (two-user) |
| 9 — Cutover (Convex→Postgres migration, WebSocket) | ✅ Complete | OAB→Composer migration + email-based reconciliation; admin capabilities; Postgres-SoT LLM keys w/ Vercel sync; WebSocket replaces SSE (DES-007); deployment docs |
| 10 — Composer frontend + enterprise UX | ✅ Complete | Next.js 16 + Tailwind 4 + shadcn/ui; three role-aware audiences (Designer / End User / Admin); Azure SSO via NextAuth (removed as legacy 2026-12-18, never enabled in production); production workflows + external-invoke API (`POST /api/run/{slug}` with per-user API keys); unified tools/MCPs catalog; Playwright e2e suite |

Backend phases 0–9 ≈ 10 weeks. UI phase 10 ≈ 3 weeks. Total ≈ 13 weeks.

### Platform work since the original plan

| Work | Status | Notes |
|---|---|---|
| Durable execution (Cloud Tasks) + shared rate limits | ✅ Live | ADR-0033/0034; Postgres-backed events and token buckets replace the in-memory ones; bounded processing attempts in `execution_attempts` (revision 0005) |
| Prisma → SQLAlchemy 2 + Alembic (phases 0–7) | ✅ Live (PR #58, 2026-11-28) | ADR-0035/0036/0037; official LangGraph saver tables (0004); Prisma, asyncpg and the legacy checkpoint bridge removed; head `0006_drop_legacy_tables` when it shipped (production is now at `0008_drop_workflow_id_idx`) |
| Telemetry roadmap phases 0–5, then OpenTelemetry export removed | ✅ Shipped (phase 5 in PR #57); export removed 2026-11-30 (ADR-0039) | Kept: structured JSON logs with `request_id` correlation and safe exception fields (`docs/telemetry/`), execution observability UI and failure codes, in-app Insights. Removed: the OTLP export, collector sidecar, Cloud Monitoring dashboard and alerts, and `/ready`'s `telemetry` field. Plan `docs/superpowers/plans/2026-11-20-telemetry-roadmap.md` is superseded. |
| In-app Insights (ADR-0038) | ✅ Live (PR #59, 2026-11-30) | `GET /insights`, `/admin/insights` and `/designer/insights`, `llm_usage` table filled by a callback in `build_chat_model`. Alembic revision `0007_llm_usage` added it; production is now at `0008_drop_workflow_id_idx` |
| Every step reached by parallel paths waits for all of them (ADR-0040) | ✅ Live (PR #68, 2026-12-02) | A step (End included) fed by parallel paths waits for every path and runs once; a path that may not arrive is a save warning (`join_lane_escapes`); loop repeats warn (`loop_repeats`) |
| In-app Documents (ADR-0041) | ✅ Live (PR #68, 2026-12-02) | `/docs` for every signed-in user, backend `/documents` routes; content is `docs/` chosen by `docs/manifest.json` (adding a page also needs a `.dockerignore` re-include); generated step reference and per-workflow pages |
| Platform upgrades (ADR-0042) | ✅ Live (PR #70, 2026-12-02) | Anthropic SDK 2.x (`langchain-anthropic` 1.7, API 2026-10-21): no `temperature`/`top_p`/`top_k` to Claude, native structured output on Claude 5.x, guardrails no-verdict fails the step; frontend on Node 24, Next.js 16 (`proxy.ts`), Tailwind 4 (light-only until ADR-0043) |
| Task-named navigation, pinned shell, account menu, merged admin pages and dark theme (ADR-0043) | ✅ Live (PR #72) | Frontend only: one sidebar (Workflows, Run, History, Insights, Documents, Admin) with remembered tuck-ins and icon rail; `/admin/models` and `/admin/tools` tabs with old URLs redirecting; `next-themes` Light/Dark/System per browser, contrast-tested palettes, print stays light |
| Key-theft hardening (ADR-0044) | ✅ Live (PRs #76, #78, 2026-12-18) | Pre-commit and CI gitleaks; pull-request CI never receives provider keys; GCP billing hard cap; secrets runbook (`docs/operations/secrets.md`) |
| Keyless, approved, canary releases (ADR-0045) | ✅ Live (PRs #80, #82, 2026-12-18) | GitHub OIDC + WIF, per-job identities, dedicated runtime service accounts, pinned secret versions, image digests (the runtime image, not the index), expand-only migrations with a contract-step rollback guard (`docs/operations/production-deployment.md`) |
| Dependency security and PyJWT (PRs #81, #83, 2026-12-18) | ✅ Live | Full-tree npm audit gate with fail-closed reports and expiring, owned exceptions (policy in `docs/operations/threat-model.md`); python-jose replaced by PyJWT; startup refuses a bad `JWT_ALGORITHM`, a short `JWT_SECRET` or a set `IEP_JWKS_URL`; legacy Azure SSO removed |
| Extract step for documents (ADR-0046) | ✅ Live (PRs #86, #87, 2026-12-23) | Instructions plus any JSON Schema; reads long documents in batches, then assembles one result; untitled schemas get a title before binding to Claude |
| File Write to Google Drive and JSON; Drive trigger file details; Extract known values | ✅ Live (PR #89, released 2027-01-01) | Drive destination and JSON format on File Write; `fileInfoVariable` gives `{name, sha256, sizeBytes}`; `knownValues` overwrite model answers before the schema check |
| Per-project billing caps | ✅ Live (PR #102, 2027-01-01) | `security/billing-cap/` detaches only the projects a reporting budget covers; INR 500 per project plus the INR 1,000 account cap; the function is deployed by hand, not by `deploy-gcp.yml` (`docs/operations/secrets.md`) |
| January 2027 dependency batch | ✅ Live (PRs #101, #103, 2027-01-01) | All of Dependabot's January updates with the audit fixes; `langchain-anthropic` 1.9.3 (limit `<1.10`), zod 4, mermaid 13; `@types/node` majors ignored while the image runs Node 24 |
| Workflow validation: required branches + Join barrier | ✅ Live (PR #57) | Warn on save, refuse (422) on run / publish / promote / invoke / resume; a Join fed by parallel paths waits for all of them and runs once |

Open follow-ups live in [`docs/deferred-backlog.md`](docs/deferred-backlog.md).

---

## Stack (locked — do not change without user approval)

| Layer | Choice |
|---|---|
| Language | Python 3.11 or 3.12 (`>=3.11,<3.13`) |
| Web framework | FastAPI |
| ORM | **SQLAlchemy 2.x (async) + Alembic.** Alembic is the only migration tool; `0001_baseline` creates the base schema on an empty database. Prisma Python (archived upstream) was removed in phase 6 of `docs/superpowers/specs/2026-11-20-prisma-to-sqlalchemy-migration-design.md` (ADR-0037); the migration is complete (phase 7, `0006_drop_legacy_tables`, dropped the old checkpoint tables and `_prisma_migrations`). **Schema changes go through Alembic revisions only.** |
| Postgres driver | **psycopg 3** (asyncpg and Prisma were removed in phase 6) |
| Database | Postgres 15+ (Neon for dev, Docker fallback) |
| Orchestration | LangGraph Python + LangChain |
| LLM providers | `langchain-anthropic`, `langchain-openai`, `langchain-google-genai`, `langchain-groq` |
| Validation | Pydantic v2 |
| Auth | JWT via PyJWT (HS256; `JWT_ALGORITHM` limited to HS256/HS384/HS512) |
| Real-time | WebSocket (replaced SSE in Phase 9, DES-007) |
| Encryption | `cryptography` (AES-256-GCM) |
| Safe expressions | `simpleeval` (NEVER `eval()`) |
| Code sandbox | `e2b_code_interpreter` (declared; no step uses it yet: `transform` and `data-transform` use `simpleeval`) |
| Package manager | **uv** |
| Lint + format | **ruff** |
| Type check | **pyright strict mode** |
| Tests | **pytest** + pytest-asyncio |
| CI | GitHub Actions (`.github/workflows/ci.yml`) |

---

## Development commands

```bash
# Install / update dependencies
uv sync --all-extras

# Schema changes: write an Alembic revision (Alembic is the only migration tool)
uv run alembic revision -m "<what changed>"

# Apply Alembic migrations (on an empty database this builds the whole schema)
uv run alembic upgrade head

# Apply Alembic to your test database before running integration tests
DATABASE_URL=$TEST_DATABASE_URL uv run alembic upgrade head

# Run the dev server
uv run uvicorn src.main:app --reload

# Lint + format
uv run ruff check src tests
uv run ruff format src tests

# Type check (strict)
uv run pyright src tests

# Run tests
uv run pytest

# Run everything CI runs (before pushing)
uv run ruff check src tests && \
uv run ruff format --check src tests && \
uv run pyright src tests && \
uv run pytest
```

---

## 1. The six critical MCP fixes (from OAB's April 2026 debugging session)

Phase 3 MUST include all of these from day one. They are not optional — they are the hard-won lessons from a multi-day debugging session that made OAB's Highspot MCP integration work.

1. **RFC 8707 `resource` parameter** on OAuth authorize, token exchange, token refresh, AND client credentials grant. All four. Highspot rejects token exchange with "resource mismatch" if missing.
2. **Manual MCP tool calling.** Do NOT use Anthropic's native `mcp_servers` connector + `betas: ['mcp-client-2025-04-04']`. It fails on servers with large tool definitions (Highspot's tools/list exceeded 73K chars and triggered a JSON parse error). Fetch tools via `tools/list` JSON-RPC yourself and pass them as regular LangChain `Tool` objects.
3. **`inputSchema` (camelCase) support.** MCP spec uses `inputSchema`; OAB-era code used `input_schema`. Both schemas exist in the wild. Accept `inputSchema` first, fall back to `schema` and `input_schema`.
4. **Server-side OAuth token retrieval.** Tokens must NEVER transit through the client. When testing a connection or resolving servers for execution, the backend retrieves tokens from Postgres directly.
5. **Shared MCP servers (`isShared` flag) with service-account token fallback.** When a user can see a shared MCP but doesn't have their own OAuth token for it, fall back to the creator's token. Shared servers are discoverable by any user; OAuth tokens are per-server-record, not per-user-per-server.
6. **LangSmith config threaded explicitly.** Don't rely on `process.env` / env vars at runtime for LangSmith. Pass the config object through the execution path. OAB learned this when LangSmith tracing silently broke in production.

Reference: `docs/design/2026-04-15-composer-06-oab-knowledge-dump.md` §15 has detailed background on each.

---

## 2. Using OAB as reference (what's allowed, what's not)

OAB lives at `D:/GitHub/open-agent-builder`. See the **CRITICAL** callout at the top of this file — you have **read-only** access there. Below is the expanded rationale and examples.

### Why OAB is frozen

The user's four governing rules (above) include Rule 2: "Open Agent Builder continues as-is. No changes. No fixes. The repo is only available to the composer repo for lookup (read only)."

This is a deliberate strategic choice. OAB serves a handful of internal users in its current TypeScript form. During the ~13-week Composer rebuild, OAB is NOT maintained in parallel. Bugs that would be introduced by changes in OAB (merge conflicts, broken tests, regressions) would tax the user's time and distract from Composer. The policy is: OAB stays exactly as it was on 2026-04-20, forever, until it is replaced by Composer.

### Allowed operations on OAB

```bash
# All of these are fine:
cat D:/GitHub/open-agent-builder/lib/workflow/langgraph.ts
grep -r "executeAgentNode" D:/GitHub/open-agent-builder/lib/
git -C D:/GitHub/open-agent-builder log --oneline -20
git -C D:/GitHub/open-agent-builder show 61dfb69 -- docs/
```

With Claude Code tools:
- `Read` a specific OAB file
- `Glob` for patterns in OAB's tree
- `Grep` OAB's code for symbols/references
- `Bash` with read-only commands (`cat`, `grep`, `git log`, `git show`, `git diff HEAD~1`)

### Forbidden operations on OAB

```bash
# All of these are VIOLATIONS of Rule 2:
echo "anything" > D:/GitHub/open-agent-builder/any-file.ts       # ❌
git -C D:/GitHub/open-agent-builder add .                        # ❌
git -C D:/GitHub/open-agent-builder commit -m "..."              # ❌
git -C D:/GitHub/open-agent-builder push                         # ❌
git -C D:/GitHub/open-agent-builder checkout -b feature/fix      # ❌
cp some-file D:/GitHub/open-agent-builder/lib/workflow/          # ❌ (writes to OAB)
```

With Claude Code tools:
- `Write`, `Edit`, `NotebookEdit` → the file path must NEVER start with `D:/GitHub/open-agent-builder/`
- `Bash` must not run any command that modifies OAB's filesystem or git state

### What to do if you find a bug in OAB during reference lookups

- Log it in Composer's `CHANGELOG.md` with a note like "Phase 3 — found bug in OAB's MCP resolver at lib/mcp/resolver.ts line N; fixed in Composer's `src/mcp/resolver.py`"
- Do NOT fix it in OAB
- Do NOT mention the bug to the user unless they ask — the frozen policy means the bug persists in OAB by design until Composer replaces OAB

### How to extract behavioral specs from OAB

Use OAB's tests as the definitive source of truth for "what this feature does":

```bash
# Find all tests touching a feature:
grep -r "Approval" D:/GitHub/open-agent-builder/tests/

# Read the full test to understand inputs, outputs, and edge cases:
cat D:/GitHub/open-agent-builder/tests/approval-flow.spec.ts
```

Then design Composer's Python implementation to produce behaviorally-equivalent results. Port the test to pytest when the feature is ready.

---

## 3. Conventions

### Commit messages

Balaji Rajan is the **author** of every commit: author and committer email must be `balajirajan@gmail.com`. This repo's local git config sets it; verify with `git log -1 --format='%an <%ae>'`. Do not use the GitHub noreply address.

When Claude helped write the change, end the message with one co-author line naming the model that actually did the work (the current session's model, not a copied older name). For example:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

Don't add a `Co-Authored-By` line for Balaji, since he is already the author.

### Git discipline

- Commit messages explain *why*, not *what* (the diff shows what)
- One conceptual change per commit
- CI must be green before merge

### Type safety

- Pyright runs in **strict mode**
- All functions have typed parameters and return types
- FastAPI route handlers trigger `reportUnusedFunction` false positive — use `# pyright: ignore[reportUnusedFunction]` inline; see `src/main.py` for pattern (or refactor to `APIRouter` which pyright understands correctly)

### Tests

- Every executor, route, and integration gets tests
- Aim for >80% coverage per module (pytest-cov reports)
- Integration tests marked `@pytest.mark.integration` for ones that need external services

### Secrets / config

- No secrets in source files
- Local `.env` (gitignored) for dev
- `.env.example` documents the expected format
- Production config via deployment env vars (Phase 9)

---

## 4. Known gotchas from Phase 0

Record of issues hit during scaffolding — watch for these:

1. **`alembic downgrade base` is refused:** `0001_baseline` is the base schema and downgrading below it would drop every table. Restore from a backup instead.
2. *(Historical, no longer applicable: the Prisma `generate` and model-naming gotchas. Prisma was removed in phase 6; the number is kept so other docs' references to gotcha 6 and 8 stay valid.)*
3. **Ruff's UP035** — `AsyncIterator` must come from `collections.abc`, not `typing`.
4. **Pyright's `reportUnusedFunction`** on FastAPI `@app.get` handlers is a false positive. Suppress inline or use APIRouter pattern.
5. **LF/CRLF warnings in Git on Windows** — harmless. `.gitattributes` could be added if it becomes annoying.
6. **psycopg async needs a selector event loop on Windows.** `uv run uvicorn src.main:app --reload` (the documented command) uses one; without `--reload`, uvicorn uses the Proactor loop and SQLAlchemy fails at startup with `Psycopg cannot use the 'ProactorEventLoop'`. Alembic's env.py handles this itself. CI and production are Linux.
7. **Far from the database? Raise the local startup timeout.** SQLAlchemy's first connection makes extra round trips (about 4 s from a distant region), above the 3 s `DB_CONNECT_TIMEOUT_SECONDS` default that guards Cloud Run against crash loops. Set `DB_CONNECT_TIMEOUT_SECONDS=10` in your local `.env`; keep production at 3.
8. **Never run `AsyncPostgresSaver.setup()`; the saver's tables are Alembic revision 0004.** Startup checks the recorded saver schema version.

---

## 5. When to ask the user vs. just do it

**Just do it (auto mode acceptable):**
- Implementing features per the phase plan
- Adding tests
- Fixing CI failures caused by your own changes
- Documentation updates
- Dependency additions for phases already in flight

**Ask the user first:**
- Adding a new dependency NOT in the design doc (e.g., replacing Prisma with SQLAlchemy)
- Changing phase order
- Touching the OAB repo (per Rule 2, answer is almost always "no")
- Changing the stack decisions listed above
- Anything that would affect the communication plan (i.e., external-visible actions)
- Actions with blast radius beyond composer repo (e.g., creating other GitHub repos, deploying to external infra)

---

## 6. Quick "getting started" for a new Claude agent session

1. Read this file (done if you're here)
2. Read `docs/archive/design-history/2026-04-20-composer-python-port-design.md` — the active design spec
3. Run `git log --oneline -10` to see recent commits
4. Check current phase status (§Current phase status above)
5. Start on the next phase's deliverables

That's it. Everything you need is here or linked from here.

---

## Links

- **Composer repo:** `https://github.com/balajir2/composer` (public, MIT licence)
- **OAB repo (frozen reference):** `D:/GitHub/open-agent-builder` → `https://github.com/balajir2/open-agent-builder`
- **Original OAB design discussion lives in:** `open-agent-builder/docs/archive/phase-history/specs/` (mirrored here in `composer/docs/design/`)
