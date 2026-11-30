# In-app Insights Implementation Plan

**Status:** Shipped in PR #59 (merged `455b9d6`, deployed to production 2026-11-30).

> **Amended during execution (2026-11-29):** Task 4 review added a `canceled` daily bucket (`DayVolume.canceled`), deterministic orderings, a scope guard in `InsightsScope.__post_init__`, and made `failure_guidance` return `str`. Task 8 code below includes the Canceled series. The committed code is authoritative where it differs from Tasks 1-4 here.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an Insights page inside Composer. Admins see all workflows and designers see their own, for 24h, 7d, 30d or 90d. The page shows run volume and success rate, failures and their causes, speed (runs, steps, approval wait) and LLM token usage.

**Architecture:**
- Live SQL aggregates over the existing tables (`workflow_executions`, `execution_attempts`, `approvals`), plus one new table, `llm_usage`.
- `llm_usage` is filled by a LangChain callback attached in `build_chat_model`.
- One API route, `GET /insights`, returns the whole page.
- Scope is decided on the server: everything, or workflows owned by the caller.
- Next.js renders one scrolling page with plain SVG bar charts.

**Tech Stack:** FastAPI, SQLAlchemy 2 async + psycopg 3, Alembic, LangChain callbacks, Pydantic v2, Next.js 15 / React 19, TanStack Query, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-29-in-app-insights-design.md`. Read it before starting; this plan implements it task by task.

## Global Constraints

- **Python:** 3.11/3.12. Pyright **strict**: every function has typed parameters and a typed return. `ruff check` and `ruff format --check` must pass on `src tests`.
- **Schema:** changes go through Alembic only. The new revision is `0007_llm_usage` with `down_revision = "0006_drop_legacy_tables"`. Never run `AsyncPostgresSaver.setup()`.
- **Timestamps:** every timestamp column is `TIMESTAMP(precision=3, timezone=False)` holding UTC, mapped through `src.db.types.UTCDateTime`. Raw `text()` SQL must bind datetimes with `bindparam(name, type_=UTCDateTime())`.
- **IDs:** text primary keys from `src.db.models.base.id_column()`; the generator is `src.db.ids.new_id()` (UUIDv7).
- **Token capture must never fail a workflow run.** Catch everything, log with `exc_info` (the JSON formatter emits only `exception.type`/`chain`/`frames`, never messages), and continue.
- **`llm_usage` stores counts, model and provider only,** never prompt or response text.
- **Run access is not widened.** A run is "viewable" only by its runner (`workflow_executions.user_id`) or an admin. Non-viewable runs never expose `execution_id`, links or `error` text.
- **No new Python or npm dependencies.** Charts are plain SVG.
- **Every new setting** needs a row in `docs/operations/configuration-reference.md`; `tests/unit/test_configuration_reference.py` enforces this.
- **Docs are updated in the same branch as the code.**
- **Commits:**
  - The author is `Balaji Rajan <balajirajan@gmail.com>`; the repo's local git config already sets it.
  - Messages explain why.
  - Each ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, or the model that actually did the work.
- **Test commands:**
  - Prefix test commands with `LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false`.
  - Integration tests also need `TEST_DATABASE_URL` and `DATABASE_URL` pointing at a throwaway local Postgres with `alembic upgrade head` applied. Never point them at Neon or production.
- **Off-limits:** don't edit `pyproject.toml`, `uv.lock`, `.github/**` or anything under `D:/GitHub/open-agent-builder`.
- **Branch:** work on `feat/in-app-insights`, created from `docs/audit-2026-11-28`, so one PR carries the docs audit, the Builder fix and Insights.

Throughout, `$PY` means `.venv/Scripts/python`. Test commands, in full:
- **Unit:** `LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false $PY -m pytest <path> -q`
- **Integration:** `TEST_DATABASE_URL=<local> DATABASE_URL=<local> LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false $PY -m pytest <path> -q -m integration`

## File map

| File | Responsibility |
|---|---|
| `src/db/migrations/versions/0007_llm_usage.py` | Create `llm_usage`, its 2 indexes, and 2 new `workflow_executions` indexes |
| `src/db/models/llm_usage.py` | `LlmUsage` ORM model |
| `src/db/models/executions.py` | Declare the 2 new indexes on `WorkflowExecution` |
| `src/db/models/__init__.py` | Export `LlmUsage` |
| `src/db/repos/llm_usage.py` | `record(...)`: one `INSERT … SELECT` copying `workflow_id` from the run |
| `src/engine/context.py` | `_current_node_id` ContextVar + set/reset/get |
| `src/engine/events_wrapper.py` | Set the node id around `executor.arun` |
| `src/insights/__init__.py` | Package marker |
| `src/insights/usage_callback.py` | `UsageRecorder` callback + `usage_from_result` |
| `src/llm/providers.py` | Attach `UsageRecorder` in `build_chat_model` |
| `src/api/execution_observability.py` | Public `failure_guidance(code)` |
| `src/insights/models.py` | Pydantic response models (camelCase) |
| `src/insights/scope.py` | `InsightsScope`, `RANGES` |
| `src/insights/queries.py` | Aggregate queries + `build_insights` |
| `src/api/insights.py` | `GET /insights` |
| `src/config.py` | `rate_limit_insights_per_minute` |
| `src/main.py` | Register the router |
| `frontend/lib/api/generated/schema.ts` | Regenerated OpenAPI types |
| `frontend/lib/api/insights.ts` | `getInsights` + types |
| `frontend/components/composer/bar-chart.tsx` | Stacked SVG bar chart |
| `frontend/components/composer/insights/*.tsx` | Page + sections |
| `frontend/app/admin/insights/page.tsx`, `frontend/app/designer/insights/page.tsx` | Routes |
| `frontend/components/composer/role-nav.tsx` | Nav items |
| `frontend/e2e/insights.spec.ts` | E2E smoke |
| Docs | ADR-0038, API reference, guides, architecture, capabilities, privacy, configuration reference, runbook head refs, CHANGELOG |

---

### Task 1: `llm_usage` table, model and run indexes (revision 0007)

**Files:**
- Create: `src/db/migrations/versions/0007_llm_usage.py`
- Create: `src/db/models/llm_usage.py`
- Modify: `src/db/models/executions.py` (`__table_args__` of `WorkflowExecution`, lines 18–36)
- Modify: `src/db/models/__init__.py`
- Modify: `tests/unit/db/test_revision_0006.py` (the single-head test)
- Create: `tests/unit/db/test_revision_0007.py`
- Create: `tests/integration/db/test_alembic_0007_llm_usage.py`

**Interfaces:**
- Produces: table `llm_usage(id, execution_id, workflow_id, node_id, provider, model, input_tokens, output_tokens, created_at)`; model `src.db.models.LlmUsage`; indexes `llm_usage_created_at_idx`, `llm_usage_workflow_id_created_at_idx`, `workflow_executions_started_at_idx`, `workflow_executions_workflow_id_started_at_idx`.

- [ ] **Step 1: Write the failing unit tests**

`tests/unit/db/test_revision_0007.py`:

```python
"""Revision 0007 without a database: it is the single head, on top of 0006."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))


def test_0007_is_the_single_head_on_top_of_0006() -> None:
    script = _script()
    assert script.get_heads() == ["0007_llm_usage"]
    revision = script.get_revision("0007_llm_usage")
    assert revision is not None
    assert revision.down_revision == "0006_drop_legacy_tables"
```

In `tests/unit/db/test_revision_0006.py`, replace the body of `test_0006_is_the_single_head_on_top_of_0005` so it no longer claims 0006 is the head, and rename it:

```python
def test_0006_sits_on_top_of_0005() -> None:
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_revision("0006_drop_legacy_tables").down_revision == "0005_execution_attempts"
```

Keep that file's existing imports. If `ROOT`, `Config` or `ScriptDirectory` aren't already imported there, add them exactly as in `test_revision_0007.py`.

- [ ] **Step 2: Run them to verify they fail**

Run: `$PY -m pytest tests/unit/db/test_revision_0007.py -q`
Expected: FAIL, because the heads are `['0006_drop_legacy_tables']`.

- [ ] **Step 3: Write the model**

`src/db/models/llm_usage.py`:

```python
"""Token counts per LLM call made during a workflow run (counts only, never text)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.db.models.base import Base, created_at_column, id_column


class LlmUsage(Base):
    """One model response's token counts, attributed to a run, workflow and node."""

    __tablename__ = "llm_usage"
    __table_args__ = (
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0",
            name="llm_usage_tokens_nonnegative_check",
        ),
        Index("llm_usage_created_at_idx", "created_at"),
        Index("llm_usage_workflow_id_created_at_idx", "workflow_id", "created_at"),
    )

    id: Mapped[str] = id_column()
    execution_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "workflow_executions.id",
            name="llm_usage_execution_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    workflow_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "workflows.id",
            name="llm_usage_workflow_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    node_id: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = created_at_column()
```

In `src/db/models/executions.py`, add two entries to `WorkflowExecution.__table_args__`, after `Index("workflow_executions_user_id_idx", "user_id")`:

```python
        Index("workflow_executions_started_at_idx", "started_at"),
        Index("workflow_executions_workflow_id_started_at_idx", "workflow_id", "started_at"),
```

In `src/db/models/__init__.py`, add `from src.db.models.llm_usage import LlmUsage` after the `llm` import, and `"LlmUsage",` to `__all__` in alphabetical position, after `"LlmModel"`.

- [ ] **Step 4: Write the revision**

`src/db/migrations/versions/0007_llm_usage.py`:

```python
"""Add llm_usage (token counts per LLM call) and two run indexes for Insights.

llm_usage holds counts, provider and model only, never prompt or response text. It is
derived accounting, not run state: downgrade drops it and its rows are lost.
workflow_executions gains (started_at) and (workflow_id, started_at) so Insights'
time-ranged aggregates use an index. CONCURRENTLY is not used: env.py runs the whole
upgrade in one transaction; lock waits are bounded by the 5 s lock_timeout.

Revision ID: 0007_llm_usage
Revises: 0006_drop_legacy_tables
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP

revision: str = "0007_llm_usage"
down_revision: str | None = "0006_drop_legacy_tables"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TABLE = "llm_usage"
EXECUTIONS = "workflow_executions"


def _bound_locks() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("SET LOCAL statement_timeout = '60s'")


def upgrade() -> None:
    _bound_locks()
    op.create_table(
        TABLE,
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("execution_id", sa.Text(), nullable=False),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("node_id", sa.Text()),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            TIMESTAMP(precision=3, timezone=False),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["workflow_executions.id"],
            name="llm_usage_execution_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name="llm_usage_workflow_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0",
            name="llm_usage_tokens_nonnegative_check",
        ),
    )
    op.create_index("llm_usage_created_at_idx", TABLE, ["created_at"])
    op.create_index("llm_usage_workflow_id_created_at_idx", TABLE, ["workflow_id", "created_at"])
    op.create_index("workflow_executions_started_at_idx", EXECUTIONS, ["started_at"])
    op.create_index(
        "workflow_executions_workflow_id_started_at_idx", EXECUTIONS, ["workflow_id", "started_at"]
    )


def downgrade() -> None:
    _bound_locks()
    op.drop_index("workflow_executions_workflow_id_started_at_idx", table_name=EXECUTIONS)
    op.drop_index("workflow_executions_started_at_idx", table_name=EXECUTIONS)
    op.drop_table(TABLE)
```

- [ ] **Step 5: Run the unit tests to verify they pass**

Run: `$PY -m pytest tests/unit/db -q`
Expected: PASS, including `tests/unit/db/test_models_metadata.py` and `test_legacy_tables_gone.py`.

- [ ] **Step 6: Write the integration round-trip test**

`tests/integration/db/test_alembic_0007_llm_usage.py`:

```python
"""Revision 0007 round-trips, and llm_usage rows go away with their run."""

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
PREV = "0006_drop_legacy_tables"
THIS = "0007_llm_usage"


def _alembic(*args: str) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": os.environ["TEST_DATABASE_URL"]},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def _conn() -> psycopg.Connection:
    return psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)


def _table_exists(conn: psycopg.Connection, name: str) -> bool:
    row = conn.execute("SELECT to_regclass(%s)", (f"public.{name}",)).fetchone()
    return row is not None and row[0] is not None


def test_downgrade_then_upgrade_round_trips() -> None:
    try:
        _alembic("downgrade", PREV)
        with _conn() as conn:
            assert not _table_exists(conn, "llm_usage")
            assert not _table_exists(conn, "workflow_executions_started_at_idx")
        _alembic("upgrade", THIS)
        with _conn() as conn:
            assert _table_exists(conn, "llm_usage")
            assert _table_exists(conn, "workflow_executions_workflow_id_started_at_idx")
    finally:
        _alembic("upgrade", "head")


def test_usage_rows_are_deleted_with_their_run() -> None:
    with _conn() as conn:
        user = conn.execute(
            "INSERT INTO users (id, email, name, password_hash) "
            "VALUES (gen_random_uuid()::text, gen_random_uuid()::text || '@t.local', 'u', 'x') "
            "RETURNING id"
        ).fetchone()
        assert user is not None
        wf = conn.execute(
            "INSERT INTO workflows (id, user_id, name, nodes, edges, updated_at) "
            "VALUES (gen_random_uuid()::text, %s, 'wf', '[]', '[]', now()) RETURNING id",
            (user[0],),
        ).fetchone()
        assert wf is not None
        ex = conn.execute(
            "INSERT INTO workflow_executions (id, workflow_id, user_id, status, node_results, "
            "variables, thread_id) VALUES (gen_random_uuid()::text, %s, %s, 'completed', '{}', "
            "'{}', gen_random_uuid()::text) RETURNING id",
            (wf[0], user[0]),
        ).fetchone()
        assert ex is not None
        conn.execute(
            "INSERT INTO llm_usage (id, execution_id, workflow_id, provider, model, "
            "input_tokens, output_tokens) VALUES (gen_random_uuid()::text, %s, %s, 'openai', "
            "'gpt', 3, 4)",
            (ex[0], wf[0]),
        )
        conn.execute("DELETE FROM workflow_executions WHERE id = %s", (ex[0],))
        left = conn.execute(
            "SELECT count(*) FROM llm_usage WHERE execution_id = %s", (ex[0],)
        ).fetchone()
        conn.execute("DELETE FROM users WHERE id = %s", (user[0],))
        assert left == (0,)
```

Before running, check the real `NOT NULL` columns of `users`, `workflows` and `workflow_executions` in `src/db/migrations/versions/0001_baseline.py`, and adjust the three INSERT column lists so they satisfy them. The names used above (`password_hash`, `updated_at`, `thread_id`) must match the baseline exactly.

- [ ] **Step 7: Run the integration tests**

Run: `$PY -m pytest tests/integration/db/test_alembic_0007_llm_usage.py tests/integration/db/test_schema_parity.py -q -m integration`
Expected: PASS. `test_models_match_the_migrated_database_exactly` proves that the model and the revision agree.

- [ ] **Step 8: Commit**

```bash
git add src/db/migrations/versions/0007_llm_usage.py src/db/models/llm_usage.py src/db/models/executions.py src/db/models/__init__.py tests/unit/db/test_revision_0006.py tests/unit/db/test_revision_0007.py tests/integration/db/test_alembic_0007_llm_usage.py
git commit -m "feat(db): 0007 adds llm_usage and time indexes for Insights

Insights needs LLM token counts, which nothing stored, and time-ranged
aggregates over runs, which had no started_at index.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Current node id in the engine context

**Files:**
- Modify: `src/engine/context.py` (after `get_current_execution_id`, about line 73)
- Modify: `src/engine/events_wrapper.py` (around `result = await executor.arun(state)`, about line 202)
- Test: `tests/unit/engine/test_events_wrapper.py` (append)

**Interfaces:**
- Produces: `set_current_node_id(node_id: str | None) -> Token[str | None]`, `reset_current_node_id(token: Token[str | None]) -> None` and `get_current_node_id() -> str | None` in `src.engine.context`.

- [ ] **Step 1: Write the failing test** (append to `tests/unit/engine/test_events_wrapper.py`)

```python
class _NodeIdProbe:
    """Records the node id visible to code running inside the node."""

    def __init__(self) -> None:
        self.seen: str | None = None

    async def arun(self, state: Any) -> dict[str, Any]:
        from src.engine.context import get_current_node_id

        self.seen = get_current_node_id()
        return {"variables": {}, "node_results": {}}


async def test_node_id_is_set_while_the_node_runs_and_cleared_after() -> None:
    from src.engine.context import get_current_node_id

    probe = _NodeIdProbe()
    arun = wrap_executor_with_events(probe, _FakeNode("node-7"))  # type: ignore[arg-type]
    await arun(initial_state({}))
    assert probe.seen == "node-7"
    assert get_current_node_id() is None
```

If `initial_state` needs different arguments, call it exactly as the existing tests in this file do.

- [ ] **Step 2: Run it to verify it fails**

Run: `$PY -m pytest tests/unit/engine/test_events_wrapper.py -q -k node_id`
Expected: FAIL with `ImportError: cannot import name 'get_current_node_id'`.

- [ ] **Step 3: Implement**

In `src/engine/context.py`, add `from contextvars import Token` alongside the existing `ContextVar` import, then:

```python
_current_node_id: ContextVar[str | None] = ContextVar("_current_node_id", default=None)


def set_current_node_id(node_id: str | None) -> Token[str | None]:
    """Mark which workflow node the current task is running; reset with the returned token."""
    return _current_node_id.set(node_id)


def reset_current_node_id(token: Token[str | None]) -> None:
    _current_node_id.reset(token)


def get_current_node_id() -> str | None:
    return _current_node_id.get()
```

If the module has an `__all__`, add the three names.

In `src/engine/events_wrapper.py`, import `reset_current_node_id, set_current_node_id` from `src.engine.context`, and change the first line inside the existing `try:` from:

```python
            result = await executor.arun(state)
```

to:

```python
            node_token = set_current_node_id(node.id)
            try:
                result = await executor.arun(state)
            finally:
                reset_current_node_id(node_token)
```

Leave the existing `except GraphBubbleUp` and `except Exception` branches unchanged.

- [ ] **Step 4: Run the wrapper tests**

Run: `$PY -m pytest tests/unit/engine/test_events_wrapper.py -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/engine/context.py src/engine/events_wrapper.py tests/unit/engine/test_events_wrapper.py
git commit -m "feat(engine): expose the running node id to code inside the node

Token accounting needs to attribute each LLM call to its node without
threading the id through every executor.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Record token usage for every workflow LLM call

**Files:**
- Create: `src/insights/__init__.py` (a docstring only: `"""In-app Insights: token capture and aggregate queries."""`)
- Create: `src/db/repos/llm_usage.py`
- Create: `src/insights/usage_callback.py`
- Modify: `src/llm/providers.py` (`build_chat_model`, before the LangSmith `with_config` branch)
- Test: `tests/unit/insights/__init__.py` (empty), `tests/unit/insights/test_usage_callback.py`
- Test: `tests/integration/insights/__init__.py` (empty), `tests/integration/insights/conftest.py`, `tests/integration/insights/test_usage_recording.py`

**Interfaces:**
- Consumes: `get_current_execution_id`, `get_current_sessionmaker`, `get_current_node_id` (Task 2); table `llm_usage` (Task 1).
- Produces:
  - `src.db.repos.llm_usage.record(session, *, execution_id: str, node_id: str | None, provider: str, model: str, input_tokens: int, output_tokens: int) -> bool`;
  - `src.insights.usage_callback.UsageRecorder(provider: str, model: str)`;
  - `usage_from_result(response: LLMResult) -> tuple[int, int] | None`.

- [ ] **Step 1: Write the failing unit tests**

`tests/unit/insights/test_usage_callback.py`:

```python
"""UsageRecorder: records counts inside a run, never fails the model call."""

import logging
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from src.engine.context import (
    reset_current_node_id,
    set_current_execution_id,
    set_current_node_id,
    set_current_sessionmaker,
)
from src.insights import usage_callback
from src.insights.usage_callback import UsageRecorder


def _model(message: AIMessage) -> GenericFakeChatModel:
    model = GenericFakeChatModel(messages=iter([message]))
    model.callbacks = [UsageRecorder("openai", "gpt-test")]
    return model


def _usage(inp: int, out: int) -> dict[str, int]:
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _fake_write(sessionmaker: Any, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(usage_callback, "_write", _fake_write)
    return calls


@pytest.fixture
def in_run() -> Any:
    set_current_execution_id("exec-1")
    set_current_sessionmaker(object())  # type: ignore[arg-type]
    token = set_current_node_id("node-a")
    yield
    reset_current_node_id(token)
    set_current_execution_id(None)
    set_current_sessionmaker(None)


async def test_records_counts_with_node_inside_a_run(
    in_run: None, writes: list[dict[str, Any]]
) -> None:
    await _model(AIMessage(content="hi", usage_metadata=_usage(5, 7))).ainvoke("q")  # type: ignore[arg-type]
    assert writes == [
        {
            "execution_id": "exec-1",
            "node_id": "node-a",
            "provider": "openai",
            "model": "gpt-test",
            "input_tokens": 5,
            "output_tokens": 7,
        }
    ]


async def test_no_usage_metadata_writes_nothing(in_run: None, writes: list[dict[str, Any]]) -> None:
    await _model(AIMessage(content="hi")).ainvoke("q")
    assert writes == []


async def test_outside_a_run_writes_nothing(writes: list[dict[str, Any]]) -> None:
    await _model(AIMessage(content="hi", usage_metadata=_usage(1, 1))).ainvoke("q")  # type: ignore[arg-type]
    assert writes == []


async def test_a_failing_write_never_fails_the_call(
    in_run: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def _boom(sessionmaker: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(usage_callback, "_write", _boom)
    with caplog.at_level(logging.WARNING, logger="src.insights.usage_callback"):
        reply = await _model(AIMessage(content="ok", usage_metadata=_usage(2, 3))).ainvoke("q")  # type: ignore[arg-type]
    assert reply.content == "ok"
    assert any(r.exc_info is not None for r in caplog.records)


def test_build_chat_model_attaches_the_recorder(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import get_settings
    from src.llm.providers import build_chat_model

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    get_settings.cache_clear()
    try:
        model = build_chat_model("openai/gpt-4o-mini")
    finally:
        get_settings.cache_clear()
    recorders = [c for c in (model.callbacks or []) if isinstance(c, UsageRecorder)]  # type: ignore[union-attr]
    assert len(recorders) == 1
    assert (recorders[0].provider, recorders[0].model) == ("openai", "gpt-4o-mini")
```

If `get_settings` isn't an `lru_cache` function, follow how `tests/unit/llm/` sets provider keys instead, and keep the same assertions.

- [ ] **Step 2: Run them to verify they fail**

Run: `$PY -m pytest tests/unit/insights/test_usage_callback.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.insights'`.

- [ ] **Step 3: Implement the repository**

`src/db/repos/llm_usage.py`:

```python
"""Write token counts; workflow_id is copied from the run in the same statement."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.ids import new_id

_INSERT = text(
    "INSERT INTO llm_usage "
    "(id, execution_id, workflow_id, node_id, provider, model, input_tokens, output_tokens) "
    "SELECT :id, e.id, e.workflow_id, :node_id, :provider, :model, :input_tokens, :output_tokens "
    "FROM workflow_executions e WHERE e.id = :execution_id"
)


async def record(
    session: AsyncSession,
    *,
    execution_id: str,
    node_id: str | None,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> bool:
    """Insert one row; False when the run no longer exists (nothing written)."""
    result = await session.execute(
        _INSERT,
        {
            "id": new_id(),
            "execution_id": execution_id,
            "node_id": node_id,
            "provider": provider,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        },
    )
    return result.rowcount == 1  # type: ignore[attr-defined]
```

- [ ] **Step 4: Implement the callback**

`src/insights/usage_callback.py`:

```python
"""Record LLM token counts for workflow runs, without ever failing a run.

Attached to every chat model in src/llm/providers.py::build_chat_model. It writes only
inside a workflow run (a current execution id); AI Builder chats and admin model tests
have none, so they write nothing. Only counts, provider and model are stored.
"""

import logging
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.outputs import LLMResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.repos import llm_usage as llm_usage_repo
from src.engine.context import (
    get_current_execution_id,
    get_current_node_id,
    get_current_sessionmaker,
)

logger = logging.getLogger(__name__)


def usage_from_result(response: LLMResult) -> tuple[int, int] | None:
    """(input, output) summed over the response's generations; None when none report usage."""
    found = False
    input_tokens = 0
    output_tokens = 0
    for generations in response.generations:
        for generation in generations:
            message: Any = getattr(generation, "message", None)
            usage: Any = getattr(message, "usage_metadata", None)
            if not usage:
                continue
            found = True
            input_tokens += int(usage.get("input_tokens", 0) or 0)
            output_tokens += int(usage.get("output_tokens", 0) or 0)
    return (input_tokens, output_tokens) if found else None


async def _write(sessionmaker: async_sessionmaker[AsyncSession], **row: Any) -> None:
    async with sessionmaker() as session:
        await llm_usage_repo.record(session, **row)
        await session.commit()


class UsageRecorder(AsyncCallbackHandler):
    """Writes one llm_usage row per model response made inside a workflow run."""

    raise_error = False

    def __init__(self, provider: str, model: str) -> None:
        super().__init__()
        self.provider = provider
        self.model = model

    async def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        try:
            execution_id = get_current_execution_id()
            sessionmaker = get_current_sessionmaker()
            if execution_id is None or sessionmaker is None:
                return
            counts = usage_from_result(response)
            if counts is None:
                return
            await _write(
                sessionmaker,
                execution_id=execution_id,
                node_id=get_current_node_id(),
                provider=self.provider,
                model=self.model,
                input_tokens=counts[0],
                output_tokens=counts[1],
            )
        except Exception:
            logger.warning("insights: token usage not recorded", exc_info=True)
```

- [ ] **Step 5: Attach it in `build_chat_model`**

In `src/llm/providers.py`, add `from src.insights.usage_callback import UsageRecorder`. Insert the following immediately after `model = _build_raw_chat_model(...)` and before `if langsmith_config is not None ...`:

```python
    provider, _, model_name = model_string.partition("/")
    existing = model.callbacks
    if existing is None or isinstance(existing, list):
        model.callbacks = [*(existing or []), UsageRecorder(provider, model_name)]
```

The recorder goes on the chat model itself, not through `with_config`, so it still fires after executors call `bind_tools` or `with_structured_output`.

- [ ] **Step 6: Run the unit tests**

Run: `$PY -m pytest tests/unit/insights tests/unit/llm tests/unit/executors -q`
Expected: all PASS. If an existing test compares `model.callbacks` to `None`, update it to expect exactly one `UsageRecorder`.

- [ ] **Step 7: Write the integration test**

`tests/integration/insights/conftest.py`:

```python
"""Reuse the real-Postgres execution fixtures for Insights tests."""

from tests.integration.db.conftest import engine, session
from tests.integration.sqla_phase4a.conftest import (
    admin,
    app,
    db,
    exec_api,
    make_user,
    member,
    phase4a_env,
    sessionmaker_,
)

__all__ = [
    "admin",
    "app",
    "db",
    "engine",
    "exec_api",
    "make_user",
    "member",
    "phase4a_env",
    "session",
    "sessionmaker_",
]
```

`tests/integration/insights/test_usage_recording.py`:

```python
"""A model call inside a run writes one llm_usage row with the run's workflow."""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import LlmUsage
from src.engine.context import (
    reset_current_node_id,
    set_current_execution_id,
    set_current_node_id,
    set_current_sessionmaker,
)
from src.insights.usage_callback import UsageRecorder
from tests.integration.sqla_phase4a.conftest import Db, Member

pytestmark = pytest.mark.integration


async def test_call_inside_a_run_writes_a_row(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    workflow_id = await db.seed_workflow(member)
    execution_id = await db.seed_execution(workflow_id, member, status="running")
    model = GenericFakeChatModel(
        messages=iter(
            [AIMessage(content="x", usage_metadata={"input_tokens": 11, "output_tokens": 4, "total_tokens": 15})]
        )
    )
    model.callbacks = [UsageRecorder("anthropic", "claude-test")]
    set_current_execution_id(execution_id)
    set_current_sessionmaker(sessionmaker_)
    token = set_current_node_id("agent-1")
    try:
        await model.ainvoke("q")
    finally:
        reset_current_node_id(token)
        set_current_execution_id(None)
        set_current_sessionmaker(None)
    async with sessionmaker_() as s:
        rows = (await s.execute(select(LlmUsage).where(LlmUsage.execution_id == execution_id))).scalars().all()
    assert [(r.workflow_id, r.node_id, r.provider, r.model, r.input_tokens, r.output_tokens) for r in rows] == [
        (workflow_id, "agent-1", "anthropic", "claude-test", 11, 4)
    ]
```

- [ ] **Step 8: Run it**

Run: `$PY -m pytest tests/integration/insights/test_usage_recording.py -q -m integration`
Expected: PASS.

- [ ] **Step 9: Lint, type-check, commit**

Run: `$PY -m ruff check src tests && $PY -m ruff format --check src tests && $PY -m pyright src/insights src/db/repos/llm_usage.py src/llm/providers.py tests/unit/insights tests/integration/insights`
Expected: clean.

```bash
git add src/insights src/db/repos/llm_usage.py src/llm/providers.py tests/unit/insights tests/integration/insights
git commit -m "feat(insights): record LLM token counts for every workflow model call

One callback on the chat model covers agent, extract, guardrails,
decision, MCP and Jira nodes. It writes counts only, and a failed write
is logged and never fails the run.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Insights scope, response models and run queries (headline, volume, failures)

**Files:**
- Modify: `src/api/execution_observability.py`. Rename `_failure_guidance` to public `failure_guidance`, and update its callers in the same file. Run `grep -rn "_failure_guidance" src tests` to find any others.
- Create: `src/insights/scope.py`, `src/insights/models.py`, `src/insights/queries.py`
- Test: `tests/integration/insights/test_queries_runs.py`

**Interfaces:**
- Consumes: `failure_guidance(code: str | None) -> str | None`.
- Produces:
  - `InsightsScope(owner_id: str | None, viewer_id: str, viewer_is_admin: bool)` and `RANGES: dict[str, timedelta]`;
  - Pydantic models `Headline`, `DayVolume`, `WorkflowRef`, `FailureCodeRow`, `RecentFailure`, `Failures`, plus those Task 5 adds;
  - `async headline(session, scope, since, until) -> Headline`;
  - `async volume_by_day(session, scope, since, until) -> list[DayVolume]`;
  - `async failures(session, scope, since, until) -> Failures`.

- [ ] **Step 1: Write the failing tests**

`tests/integration/insights/test_queries_runs.py`:

```python
"""Run aggregates: counts, success rate, daily buckets, failures and the viewable rule.

Every test scopes to a fresh user's workflows (OwnedBy) and a window in 2001, so rows
other integration tests leave behind can never be counted.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.insights.queries import failures, headline, volume_by_day
from src.insights.scope import InsightsScope
from tests.integration.sqla_phase4a.conftest import Db, MakeUser, Member

pytestmark = pytest.mark.integration

T0 = datetime(2001, 3, 10, 9, 0, tzinfo=UTC)
SINCE, UNTIL = T0 - timedelta(days=2), T0 + timedelta(days=2)


def _mine(user: Member) -> InsightsScope:
    return InsightsScope(owner_id=user.id, viewer_id=user.id, viewer_is_admin=False)


async def test_empty_range_is_zeros_and_null_rate(
    member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
        days = await volume_by_day(s, _mine(member), SINCE, UNTIL)
    assert (h.runs, h.success_rate, h.median_run_seconds, h.input_tokens) == (0, None, None, 0)
    assert len(days) == 5 and all(d.completed == d.failed == 0 for d in days)


async def test_headline_and_volume_count_only_finished_runs_in_rate(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    await db.seed_execution(wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(seconds=10))
    await db.seed_execution(wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(seconds=30))
    await db.seed_execution(wf, member, status="failed", started_at=T0 + timedelta(days=1), completed_at=T0 + timedelta(days=1, seconds=20), failure_code="execution_error")
    await db.seed_execution(wf, member, status="waiting_approval", started_at=T0)
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
        days = await volume_by_day(s, _mine(member), SINCE, UNTIL)
    assert (h.runs, h.completed, h.failed) == (4, 2, 1)
    assert h.success_rate == pytest.approx(2 / 3)
    assert h.median_run_seconds == pytest.approx(20.0)
    by_day = {d.day.isoformat(): d for d in days}
    assert (by_day["2001-03-10"].completed, by_day["2001-03-10"].waiting) == (2, 1)
    assert by_day["2001-03-11"].failed == 1


async def test_designer_sees_others_runs_on_own_workflow_only_as_counts(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    runner = await make_user()
    wf = await db.seed_workflow(member)
    await db.seed_execution(wf, runner, status="failed", started_at=T0, completed_at=T0, failure_code="execution_error", error="secret input text")
    mine = await db.seed_execution(wf, member, status="failed", started_at=T0, completed_at=T0 + timedelta(seconds=1), failure_code="lease_expired", error="my error")
    async with sessionmaker_() as s:
        f = await failures(s, _mine(member), SINCE, UNTIL)
    assert {row.failure_code: row.count for row in f.by_code} == {"execution_error": 1, "lease_expired": 1}
    assert all(row.guidance for row in f.by_code)
    recent = {r.failure_code: r for r in f.recent}
    assert recent["lease_expired"].viewable and recent["lease_expired"].execution_id == mine
    assert recent["lease_expired"].error == "my error"
    other = recent["execution_error"]
    assert (other.viewable, other.execution_id, other.error) == (False, None, None)


async def test_member_never_sees_another_members_workflow(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(other)
    await db.seed_execution(wf, other, status="completed", started_at=T0, completed_at=T0)
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
    assert h.runs == 0


async def test_admin_everything_scope_counts_all_owners(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    other = await make_user()
    for owner in (member, other):
        wf = await db.seed_workflow(owner)
        await db.seed_execution(wf, owner, status="completed", started_at=T0 - timedelta(days=400), completed_at=T0 - timedelta(days=400))
    window = (T0 - timedelta(days=401), T0 - timedelta(days=399))
    scope = InsightsScope(owner_id=None, viewer_id=member.id, viewer_is_admin=True)
    async with sessionmaker_() as s:
        h = await headline(s, scope, *window)
    assert h.runs >= 2
```

`db.seed_execution` passes extra keyword arguments straight to the `WorkflowExecution` constructor, so `started_at`, `completed_at`, `failure_code` and `error` work as written.

- [ ] **Step 2: Run them to verify they fail**

Run: `$PY -m pytest tests/integration/insights/test_queries_runs.py -q -m integration`
Expected: FAIL with `ModuleNotFoundError: src.insights.queries`.

- [ ] **Step 3: Make guidance public**

In `src/api/execution_observability.py`, rename `def _failure_guidance(` to `def failure_guidance(`, and replace every `_failure_guidance(` call with `failure_guidance(`.

- [ ] **Step 4: Scope and models**

`src/insights/scope.py`:

```python
"""Who an Insights query covers, and the supported time ranges."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

RangeKey = Literal["24h", "7d", "30d", "90d"]

RANGES: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}


@dataclass(frozen=True)
class InsightsScope:
    """owner_id None = every workflow (admin); otherwise only workflows that user owns.

    viewer_* decide whether a run's id and error text may be shown (runner or admin).
    """

    owner_id: str | None
    viewer_id: str
    viewer_is_admin: bool
```

`src/insights/models.py`:

```python
"""Insights response models (camelCase on the wire, like the rest of the API)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Camel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class WorkflowRef(_Camel):
    id: str
    name: str


class Headline(_Camel):
    runs: int
    completed: int
    failed: int
    success_rate: float | None
    median_run_seconds: float | None
    input_tokens: int
    output_tokens: int


class DayVolume(_Camel):
    day: date
    completed: int
    failed: int
    waiting: int
    in_progress: int


class FailureCodeRow(_Camel):
    failure_code: str | None
    count: int
    guidance: str
    workflows: list[WorkflowRef]


class RecentFailure(_Camel):
    execution_id: str | None
    workflow: WorkflowRef
    failed_at: datetime
    failure_code: str | None
    viewable: bool
    error: str | None


class Failures(_Camel):
    by_code: list[FailureCodeRow]
    recent: list[RecentFailure]


class WorkflowSpeed(_Camel):
    workflow: WorkflowRef
    runs: int
    median_seconds: float
    max_seconds: float


class StepSpeed(_Camel):
    workflow: WorkflowRef
    node_id: str
    node_label: str
    runs: int
    median_ms: float
    max_ms: float


class ApprovalWait(_Camel):
    decisions: int
    median_seconds: float | None
    max_seconds: float | None


class Speed(_Camel):
    workflows: list[WorkflowSpeed]
    slowest_steps: list[StepSpeed]
    approval_wait: ApprovalWait


class DayTokens(_Camel):
    day: date
    model: str
    input_tokens: int
    output_tokens: int


class WorkflowTokens(_Camel):
    workflow: WorkflowRef
    model: str
    calls: int
    input_tokens: int
    output_tokens: int


class Tokens(_Camel):
    by_day: list[DayTokens]
    by_workflow: list[WorkflowTokens]


class InsightsResponse(_Camel):
    range: Literal["24h", "7d", "30d", "90d"]
    generated_at: datetime
    scope: Literal["all", "mine"]
    headline: Headline
    volume: list[DayVolume]
    failures: Failures
    speed: Speed
    tokens: Tokens
```

- [ ] **Step 5: Run queries**

`src/insights/queries.py` (this task adds the shared helpers and the three run queries; Task 5 appends the rest):

```python
"""Insights aggregates: live SQL over runs, attempts, approvals and llm_usage.

Every query takes the same scope filter (`_SCOPE`) and a [since, until) window on
the row's time column, with datetimes bound as UTCDateTime so naive timestamp columns
compare correctly. Days are UTC.
"""

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import TextClause, bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.execution_observability import failure_guidance
from src.db.types import UTCDateTime, ensure_utc
from src.insights.models import (
    DayVolume,
    FailureCodeRow,
    Failures,
    Headline,
    RecentFailure,
    WorkflowRef,
)
from src.insights.scope import InsightsScope

_SCOPE = "(CAST(:owner AS text) IS NULL OR w.user_id = CAST(:owner AS text))"
_RUN_WINDOW = "e.started_at >= :since AND e.started_at < :until"
_RUN_FROM = "FROM workflow_executions e JOIN workflows w ON w.id = e.workflow_id"
_DURATION = "EXTRACT(EPOCH FROM (e.completed_at - e.started_at))"
_FINISHED = "e.status IN ('completed', 'failed') AND e.completed_at IS NOT NULL"
_GENERIC_GUIDANCE = "This execution failed. Contact an administrator if the problem continues."


def _sql(statement: str) -> TextClause:
    return text(statement).bindparams(
        bindparam("since", type_=UTCDateTime()), bindparam("until", type_=UTCDateTime())
    )


def _params(scope: InsightsScope, since: datetime, until: datetime) -> dict[str, Any]:
    return {"owner": scope.owner_id, "since": since, "until": until}


def _days(since: datetime, until: datetime) -> list[date]:
    first, last = ensure_utc(since).date(), ensure_utc(until).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


async def headline(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Headline:
    runs = (
        await session.execute(
            _sql(
                "SELECT count(*), "
                "count(*) FILTER (WHERE e.status = 'completed'), "
                "count(*) FILTER (WHERE e.status = 'failed'), "
                f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {_DURATION}) FILTER (WHERE {_FINISHED}) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE}"
            ),
            _params(scope, since, until),
        )
    ).one()
    tokens = (
        await session.execute(
            _sql(
                "SELECT COALESCE(sum(u.input_tokens), 0), COALESCE(sum(u.output_tokens), 0) "
                "FROM llm_usage u JOIN workflows w ON w.id = u.workflow_id "
                f"WHERE u.created_at >= :since AND u.created_at < :until AND {_SCOPE}"
            ),
            _params(scope, since, until),
        )
    ).one()
    total, completed, failed, median = int(runs[0]), int(runs[1]), int(runs[2]), runs[3]
    finished = completed + failed
    return Headline(
        runs=total,
        completed=completed,
        failed=failed,
        success_rate=None if finished == 0 else completed / finished,
        median_run_seconds=_float(median),
        input_tokens=int(tokens[0]),
        output_tokens=int(tokens[1]),
    )


async def volume_by_day(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> list[DayVolume]:
    rows = (
        await session.execute(
            _sql(
                "SELECT date_trunc('day', e.started_at)::date AS day, "
                "count(*) FILTER (WHERE e.status = 'completed'), "
                "count(*) FILTER (WHERE e.status = 'failed'), "
                "count(*) FILTER (WHERE e.status = 'waiting_approval'), "
                "count(*) FILTER (WHERE e.status IN ('running', 'queued')) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} GROUP BY 1"
            ),
            _params(scope, since, until),
        )
    ).all()
    found = {r[0]: r for r in rows}
    out: list[DayVolume] = []
    for day in _days(since, until):
        r = found.get(day)
        out.append(
            DayVolume(
                day=day,
                completed=int(r[1]) if r else 0,
                failed=int(r[2]) if r else 0,
                waiting=int(r[3]) if r else 0,
                in_progress=int(r[4]) if r else 0,
            )
        )
    return out


async def failures(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Failures:
    by_code = (
        await session.execute(
            _sql(
                "SELECT e.failure_code, count(*) AS n, "
                "jsonb_agg(DISTINCT jsonb_build_object('id', w.id, 'name', w.name)) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} AND e.status = 'failed' "
                "GROUP BY e.failure_code ORDER BY n DESC"
            ),
            _params(scope, since, until),
        )
    ).all()
    recent = (
        await session.execute(
            _sql(
                "SELECT e.id, e.user_id, e.failure_code, e.error, "
                "COALESCE(e.completed_at, e.started_at) AS failed_at, w.id, w.name "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} AND e.status = 'failed' "
                "ORDER BY failed_at DESC LIMIT 10"
            ),
            _params(scope, since, until),
        )
    ).all()
    recent_rows: list[RecentFailure] = []
    for r in recent:
        viewable = scope.viewer_is_admin or r[1] == scope.viewer_id
        failed_at = r[4] if isinstance(r[4], datetime) else datetime.fromisoformat(str(r[4]))
        recent_rows.append(
            RecentFailure(
                execution_id=r[0] if viewable else None,
                workflow=WorkflowRef(id=r[5], name=r[6]),
                failed_at=ensure_utc(failed_at),
                failure_code=r[2],
                viewable=viewable,
                error=r[3] if viewable else None,
            )
        )
    return Failures(
        by_code=[
            FailureCodeRow(
                failure_code=r[0],
                count=int(r[1]),
                guidance=failure_guidance(r[0]) or _GENERIC_GUIDANCE,
                workflows=[WorkflowRef(**w) for w in sorted(r[2], key=lambda w: w["name"])],
            )
            for r in by_code
        ],
        recent=recent_rows,
    )
```

`failed_at` comes back from a naive `timestamp` column, so `ensure_utc` marks it as UTC.

- [ ] **Step 6: Run the tests**

Run: `$PY -m pytest tests/integration/insights/test_queries_runs.py -q -m integration`
Expected: PASS.

- [ ] **Step 7: Lint, type-check, commit**

Run: `$PY -m ruff check src tests && $PY -m ruff format --check src tests && $PY -m pyright src/insights src/api/execution_observability.py tests/integration/insights`

```bash
git add src/insights src/api/execution_observability.py tests/integration/insights/test_queries_runs.py
git commit -m "feat(insights): run volume, success rate and failure aggregates

Live SQL over workflow_executions with one scope filter: everything for
admins, owned workflows for designers. Another user's run is counted but
never exposes its id or error text, matching the run-access rule.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Speed and token aggregates, and `build_insights`

**Files:**
- Modify: `src/insights/queries.py` (append)
- Test: `tests/integration/insights/test_queries_speed_tokens.py`

**Interfaces:**
- Consumes: the Task 4 helpers (`_sql`, `_params`, `_SCOPE`, `_RUN_FROM`, `_RUN_WINDOW`, `_DURATION`, `_FINISHED`, `_days`, `_float`); `Workflow` model (`nodes` JSON list of `{id, type, data}`).
- Produces:
  - `async speed(session, scope, since, until) -> Speed`;
  - `async tokens(session, scope, since, until) -> Tokens`;
  - `async build_insights(session, scope, *, since, until, range_key: str, generated_at: datetime) -> InsightsResponse`.

- [ ] **Step 1: Write the failing tests**

`tests/integration/insights/test_queries_speed_tokens.py`:

```python
"""Speed (runs, steps, approval wait) and token aggregates."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import (
    Approval,
    ApprovalDecision,
    AttemptResult,
    AttemptTriggerKind,
    ExecutionAttempt,
    LlmUsage,
)
from src.insights.queries import build_insights, speed, tokens
from src.insights.scope import InsightsScope
from tests.integration.sqla_phase4a.conftest import Db, Member

pytestmark = pytest.mark.integration

T0 = datetime(2001, 6, 1, 12, 0, tzinfo=UTC)
SINCE, UNTIL = T0 - timedelta(days=1), T0 + timedelta(days=1)


def _mine(user: Member) -> InsightsScope:
    return InsightsScope(owner_id=user.id, viewer_id=user.id, viewer_is_admin=False)


async def test_step_speed_uses_duration_ms_and_node_labels(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    nodes = [
        {"id": "s", "type": "start", "position": {"x": 0, "y": 0}, "data": {}},
        {"id": "slow", "type": "agent", "position": {"x": 0, "y": 0}, "data": {"nodeName": "Summarise"}},
        {"id": "e", "type": "end", "position": {"x": 0, "y": 0}, "data": {}},
    ]
    wf = await db.seed_workflow(member, nodes=nodes, edges=[])
    for ms in (1000, 3000):
        await db.seed_execution(
            wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(seconds=5),
            node_results={"slow": {"durationMs": ms}, "s": {"durationMs": 1}, "junk": "not-an-object"},
        )
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    top = sp.slowest_steps[0]
    assert (top.node_id, top.node_label, top.runs, top.median_ms, top.max_ms) == ("slow", "Summarise", 2, 2000.0, 3000.0)
    assert sp.workflows[0].runs == 2 and sp.workflows[0].median_seconds == pytest.approx(5.0)


async def test_approval_wait_is_decision_minus_pause(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    ex = await db.seed_execution(wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(hours=1))
    async with sessionmaker_() as s:
        approval = Approval(execution_id=ex, node_id="a", approver_user_id=member.id, decision=ApprovalDecision.APPROVED, created_at=T0 + timedelta(minutes=30))
        s.add(approval)
        await s.flush()
        s.add(ExecutionAttempt(execution_id=ex, ordinal=1, started_at=T0, ended_at=T0 + timedelta(minutes=10), result=AttemptResult.PAUSED, lease_owner="w", lease_expires_at=T0 + timedelta(hours=1), trigger_kind=AttemptTriggerKind.RUN))
        s.add(ExecutionAttempt(execution_id=ex, ordinal=2, started_at=T0 + timedelta(minutes=30), ended_at=T0 + timedelta(minutes=31), result=AttemptResult.COMPLETED, lease_owner="w", lease_expires_at=T0 + timedelta(hours=1), trigger_kind=AttemptTriggerKind.RESUME, approval_id=approval.id))
        await s.commit()
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    assert sp.approval_wait.decisions == 1
    assert sp.approval_wait.median_seconds == pytest.approx(20 * 60)


async def test_tokens_by_day_and_workflow(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    ex = await db.seed_execution(wf, member, status="completed", started_at=T0, completed_at=T0)
    async with sessionmaker_() as s:
        for inp, out in ((10, 2), (5, 1)):
            s.add(LlmUsage(execution_id=ex, workflow_id=wf, node_id="n", provider="openai", model="gpt", input_tokens=inp, output_tokens=out, created_at=T0))
        await s.commit()
    async with sessionmaker_() as s:
        tk = await tokens(s, _mine(member), SINCE, UNTIL)
        whole = await build_insights(s, _mine(member), since=SINCE, until=UNTIL, range_key="7d", generated_at=T0)
    assert [(d.model, d.input_tokens, d.output_tokens) for d in tk.by_day] == [("gpt", 15, 3)]
    assert [(w.model, w.calls, w.input_tokens) for w in tk.by_workflow] == [("gpt", 2, 15)]
    assert whole.scope == "mine" and whole.headline.input_tokens == 15
```

If `Approval` or `ExecutionAttempt` have other required columns, copy the constructor calls from `tests/integration/execution_attempts/test_observability_api.py`.

- [ ] **Step 2: Run them to verify they fail**

Run: `$PY -m pytest tests/integration/insights/test_queries_speed_tokens.py -q -m integration`
Expected: FAIL with `ImportError: cannot import name 'speed'`.

- [ ] **Step 3: Implement** (append to `src/insights/queries.py`)

Add to its imports: `from sqlalchemy import select`, `from src.db.models import Workflow`, and the models `ApprovalWait, DayTokens, InsightsResponse, Speed, StepSpeed, Tokens, WorkflowSpeed, WorkflowTokens`.

```python
def _node_label(nodes: Any, node_id: str) -> str:
    for node in nodes if isinstance(nodes, list) else []:
        if isinstance(node, dict) and node.get("id") == node_id:
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            return str(data.get("nodeName") or data.get("label") or node.get("type") or node_id)
    return node_id


async def speed(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Speed:
    params = _params(scope, since, until)
    per_workflow = (
        await session.execute(
            _sql(
                f"SELECT w.id, w.name, count(*), "
                f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {_DURATION}), max({_DURATION}) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} AND {_FINISHED} "
                "GROUP BY w.id, w.name ORDER BY 4 DESC LIMIT 20"
            ),
            params,
        )
    ).all()
    steps = (
        await session.execute(
            _sql(
                "SELECT e.workflow_id, w.name, r.key, count(*), "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY (r.value->>'durationMs')::float), "
                "max((r.value->>'durationMs')::float) "
                f"{_RUN_FROM} CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(e.node_results) = "
                "'object' THEN e.node_results ELSE '{}'::jsonb END) AS r "
                f"WHERE {_RUN_WINDOW} AND {_SCOPE} AND jsonb_typeof(r.value) = 'object' "
                "AND (r.value->>'durationMs') ~ '^[0-9]+(\\.[0-9]+)?$' "
                "GROUP BY e.workflow_id, w.name, r.key ORDER BY 5 DESC LIMIT 10"
            ),
            params,
        )
    ).all()
    wait = (
        await session.execute(
            _sql(
                "SELECT count(*), "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (a.created_at - p.ended_at))), "
                "max(EXTRACT(EPOCH FROM (a.created_at - p.ended_at))) "
                "FROM execution_attempts r "
                "JOIN execution_attempts p ON p.execution_id = r.execution_id "
                "AND p.ordinal = r.ordinal - 1 AND p.result = 'paused' "
                "JOIN approvals a ON a.id = r.approval_id "
                "JOIN workflow_executions e ON e.id = r.execution_id "
                "JOIN workflows w ON w.id = e.workflow_id "
                "WHERE r.trigger_kind = 'resume' AND a.created_at >= :since AND a.created_at < :until "
                f"AND {_SCOPE}"
            ),
            params,
        )
    ).one()
    workflow_ids = list({str(r[0]) for r in steps})
    nodes_by_workflow: dict[str, Any] = {}
    if workflow_ids:
        found = await session.execute(select(Workflow.id, Workflow.nodes).where(Workflow.id.in_(workflow_ids)))
        nodes_by_workflow = {str(row[0]): row[1] for row in found}
    return Speed(
        workflows=[
            WorkflowSpeed(
                workflow=WorkflowRef(id=r[0], name=r[1]),
                runs=int(r[2]),
                median_seconds=float(r[3]),
                max_seconds=float(r[4]),
            )
            for r in per_workflow
        ],
        slowest_steps=[
            StepSpeed(
                workflow=WorkflowRef(id=r[0], name=r[1]),
                node_id=r[2],
                node_label=_node_label(nodes_by_workflow.get(str(r[0])), r[2]),
                runs=int(r[3]),
                median_ms=float(r[4]),
                max_ms=float(r[5]),
            )
            for r in steps
        ],
        approval_wait=ApprovalWait(
            decisions=int(wait[0]), median_seconds=_float(wait[1]), max_seconds=_float(wait[2])
        ),
    )


async def tokens(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Tokens:
    params = _params(scope, since, until)
    window = f"u.created_at >= :since AND u.created_at < :until AND {_SCOPE}"
    usage_from = "FROM llm_usage u JOIN workflows w ON w.id = u.workflow_id"
    by_day = (
        await session.execute(
            _sql(
                "SELECT date_trunc('day', u.created_at)::date, u.model, "
                f"sum(u.input_tokens), sum(u.output_tokens) {usage_from} WHERE {window} "
                "GROUP BY 1, 2 ORDER BY 1, 2"
            ),
            params,
        )
    ).all()
    by_workflow = (
        await session.execute(
            _sql(
                "SELECT w.id, w.name, u.model, count(*), sum(u.input_tokens), sum(u.output_tokens) "
                f"{usage_from} WHERE {window} GROUP BY w.id, w.name, u.model "
                "ORDER BY sum(u.input_tokens) + sum(u.output_tokens) DESC"
            ),
            params,
        )
    ).all()
    return Tokens(
        by_day=[
            DayTokens(day=r[0], model=r[1], input_tokens=int(r[2]), output_tokens=int(r[3]))
            for r in by_day
        ],
        by_workflow=[
            WorkflowTokens(
                workflow=WorkflowRef(id=r[0], name=r[1]),
                model=r[2],
                calls=int(r[3]),
                input_tokens=int(r[4]),
                output_tokens=int(r[5]),
            )
            for r in by_workflow
        ],
    )


async def build_insights(
    session: AsyncSession,
    scope: InsightsScope,
    *,
    since: datetime,
    until: datetime,
    range_key: str,
    generated_at: datetime,
) -> InsightsResponse:
    return InsightsResponse(
        range=range_key,  # type: ignore[arg-type]
        generated_at=generated_at,
        scope="all" if scope.owner_id is None else "mine",
        headline=await headline(session, scope, since, until),
        volume=await volume_by_day(session, scope, since, until),
        failures=await failures(session, scope, since, until),
        speed=await speed(session, scope, since, until),
        tokens=await tokens(session, scope, since, until),
    )
```

- [ ] **Step 4: Run the tests**

Run: `$PY -m pytest tests/integration/insights -q -m integration`
Expected: all PASS.

- [ ] **Step 5: Lint, type-check, commit**

Run: `$PY -m ruff check src tests && $PY -m ruff format --check src tests && $PY -m pyright src/insights tests/integration/insights`

```bash
git add src/insights/queries.py tests/integration/insights/test_queries_speed_tokens.py
git commit -m "feat(insights): speed, approval wait and token aggregates

Approval wait is measured per pause from execution_attempts, because the
run's pending-since variable keeps only the latest pause.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: `GET /insights` route, setting and rate limit

**Files:**
- Create: `src/api/insights.py`
- Modify: `src/config.py` (add after `rate_limit_builder_per_minute: int = 20`, about line 372)
- Modify: `src/main.py` (import and `app.include_router(insights_router)`, alphabetically next to the others)
- Modify: `docs/operations/configuration-reference.md` (a row in "Rate limits (requests per minute)")
- Test: `tests/integration/insights/test_insights_api.py`

**Interfaces:**
- Consumes: `build_insights`, `InsightsScope`, `RANGES`, `InsightsResponse`; `get_current_role`, `enforce`, `per_minute_config`, `get_rate_limiter`, `require_sessionmaker`, `utcnow`.
- Produces: `GET /insights?range=&mine=` returning `InsightsResponse` by alias.

- [ ] **Step 1: Write the failing tests**

`tests/integration/insights/test_insights_api.py`:

```python
"""GET /insights: scope by role, viewable rule, validation, performance guard."""

import time

import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import User
from src.db.types import utcnow
from tests.integration.sqla_phase4a.conftest import Db, ExecApi, MakeUser, Member

pytestmark = pytest.mark.integration


async def test_member_scope_is_always_own_workflows(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(other)
    await db.seed_execution(wf, other, status="completed", completed_at=utcnow())
    resp = await exec_api.client.get("/insights?range=24h&mine=false", headers=member.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["scope"] == "mine" and body["headline"]["runs"] == 0


async def test_admin_sees_all_and_can_narrow_to_mine(
    db: Db, admin: Member, member: Member, exec_api: ExecApi
) -> None:
    wf = await db.seed_workflow(member)
    await db.seed_execution(wf, member, status="completed", completed_at=utcnow())
    everything = (await exec_api.client.get("/insights?range=24h", headers=admin.headers)).json()
    mine = (await exec_api.client.get("/insights?range=24h&mine=true", headers=admin.headers)).json()
    assert everything["scope"] == "all" and everything["headline"]["runs"] >= 1
    assert mine["scope"] == "mine"


async def test_designer_cannot_open_another_users_failed_run(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    runner = await make_user()
    wf = await db.seed_workflow(member)
    await db.seed_execution(wf, runner, status="failed", completed_at=utcnow(), failure_code="execution_error", error="their input")
    body = (await exec_api.client.get("/insights?range=24h", headers=member.headers)).json()
    recent = body["failures"]["recent"]
    assert recent and recent[0]["viewable"] is False
    assert recent[0]["executionId"] is None and recent[0]["error"] is None


async def test_invalid_range_is_422(member: Member, exec_api: ExecApi) -> None:
    resp = await exec_api.client.get("/insights?range=1y", headers=member.headers)
    assert resp.status_code == 422


async def test_deactivated_user_is_401(
    member: Member, exec_api: ExecApi, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    """Proves the route sits behind the shared auth dependency (same pattern as the
    observability API tests; a header-less request may hit the dev-mode fallback)."""
    async with sessionmaker_() as s:
        await s.execute(update(User).where(User.id == member.id).values(is_active=False))
        await s.commit()
    resp = await exec_api.client.get("/insights", headers=member.headers)
    assert resp.status_code == 401


async def test_ninety_days_with_many_runs_answers_quickly(
    db: Db, member: Member, exec_api: ExecApi, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    async with sessionmaker_() as s:
        await s.execute(
            text(
                "INSERT INTO workflow_executions (id, workflow_id, user_id, status, node_results, "
                "variables, thread_id, started_at, completed_at) "
                "SELECT gen_random_uuid()::text, :wf, :uid, "
                "CASE WHEN g % 10 = 0 THEN 'failed' ELSE 'completed' END, "
                "jsonb_build_object('n1', jsonb_build_object('durationMs', g % 5000)), '{}', "
                "gen_random_uuid()::text, (now() AT TIME ZONE 'UTC') - (g || ' seconds')::interval, "
                "(now() AT TIME ZONE 'UTC') - (g || ' seconds')::interval + interval '3 seconds' "
                "FROM generate_series(1, 100000) AS g"
            ),
            {"wf": wf, "uid": member.id},
        )
        await s.commit()
    try:
        await exec_api.client.get("/insights?range=90d", headers=member.headers)  # warm up
        started = time.perf_counter()
        resp = await exec_api.client.get("/insights?range=90d", headers=member.headers)
        elapsed = time.perf_counter() - started
        assert resp.status_code == 200
        assert resp.json()["headline"]["runs"] == 100000
        assert elapsed < 1.5, f"/insights took {elapsed:.2f}s for 100k runs"
    finally:
        async with sessionmaker_() as s:
            await s.execute(text("DELETE FROM workflow_executions WHERE workflow_id = :wf"), {"wf": wf})
            await s.commit()
```

The guard is 1.5 s rather than the spec's 300 ms target, to keep it stable on shared CI runners. Record the measured local time in the PR description.

- [ ] **Step 2: Run them to verify they fail**

Run: `$PY -m pytest tests/integration/insights/test_insights_api.py -q -m integration`
Expected: FAIL with 404 Not Found on `/insights`.

- [ ] **Step 3: Implement**

In `src/config.py`, after `rate_limit_builder_per_minute: int = 20`, add:

```python
    rate_limit_insights_per_minute: int = 30
```

`src/api/insights.py`:

```python
"""GET /insights: run, failure, speed and LLM-token aggregates for the Insights page.

Scope is decided here, never by the client: admins get every workflow (or only their own
with mine=true); everyone else always gets workflows they own.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from src.config import get_settings
from src.db.runtime import require_sessionmaker
from src.db.types import utcnow
from src.insights.models import InsightsResponse
from src.insights.queries import build_insights
from src.insights.scope import RANGES, InsightsScope
from src.security.auth import get_current_role
from src.security.rate_limit import (
    RateLimiterProtocol,
    enforce,
    get_rate_limiter,
    per_minute_config,
)

router = APIRouter(tags=["insights"])


@router.get("/insights", response_model=InsightsResponse, response_model_by_alias=True)
async def get_insights(
    request: Request,
    range_key: Literal["24h", "7d", "30d", "90d"] = Query(default="7d", alias="range"),
    mine: bool = Query(default=False),
    _role: tuple[str, str] = Depends(get_current_role),
    limiter: RateLimiterProtocol = Depends(get_rate_limiter),
) -> InsightsResponse:
    user_id, role = _role
    await enforce(
        limiter,
        route_key="insights",
        client_key=user_id,
        config=per_minute_config(get_settings().rate_limit_insights_per_minute),
    )
    is_admin = role == "admin"
    scope = InsightsScope(
        owner_id=None if (is_admin and not mine) else user_id,
        viewer_id=user_id,
        viewer_is_admin=is_admin,
    )
    until = utcnow()
    async with require_sessionmaker(request)() as session:
        return await build_insights(
            session,
            scope,
            since=until - RANGES[range_key],
            until=until,
            range_key=range_key,
            generated_at=until,
        )
```

If `RateLimiterProtocol` is imported from elsewhere in `src/api/executions.py`, use the same import. In `src/main.py`, add `from src.api.insights import router as insights_router` with the other router imports, and `app.include_router(insights_router)` with the other `include_router` calls.

In `docs/operations/configuration-reference.md`, add this row to the "Rate limits (requests per minute)" table after `RATE_LIMIT_BUILDER_PER_MINUTE`:

```markdown
| `RATE_LIMIT_INSIGHTS_PER_MINUTE` | `30` | See the rate-limit table in docs/api-reference.md. |
```

- [ ] **Step 4: Run the tests**

Run: `$PY -m pytest tests/integration/insights -q -m integration && $PY -m pytest tests/unit/test_configuration_reference.py tests/unit/test_config.py -q`
Expected: all PASS.

- [ ] **Step 5: Lint, type-check, commit**

Run: `$PY -m ruff check src tests && $PY -m ruff format --check src tests && $PY -m pyright src tests`

```bash
git add src/api/insights.py src/config.py src/main.py docs/operations/configuration-reference.md tests/integration/insights/test_insights_api.py
git commit -m "feat(api): GET /insights with server-decided scope and a rate limit

Admins get every workflow or only their own; others always get the
workflows they own. One response carries the whole page.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Frontend API client and `BarChart`

**Files:**
- Regenerate: `frontend/lib/api/generated/schema.ts`
- Create: `frontend/lib/api/insights.ts`
- Create: `frontend/components/composer/bar-chart.tsx`, `frontend/components/composer/bar-chart.test.tsx`

**Interfaces:**
- Consumes: OpenAPI schema `InsightsResponse`.
- Produces:
  - `getInsights({ range, mine? }): Promise<InsightsResponse>`, plus `InsightsRange`;
  - `<BarChart bars={Bar[]} series={Series[]} height?={number} />`, where `Bar = { label: string; values: Record<string, number> }` and `Series = { key: string; label: string; className: string }`.

- [ ] **Step 1: Regenerate the OpenAPI types**

From the repo root:

```bash
$PY -c "import json, sys; from src.main import app; json.dump(app.openapi(), sys.stdout)" > "$TEMP/composer-openapi.json"
cd frontend && npx openapi-typescript "$TEMP/composer-openapi.json" -o lib/api/generated/schema.ts && npx prettier --write lib/api/generated/schema.ts
```

Expected: `schema.ts` now contains `InsightsResponse`. Review `git diff --stat frontend/lib/api/generated/schema.ts`. If unrelated schemas changed because the file was stale, keep them, since they reflect the real API, and mention it in the PR.

- [ ] **Step 2: Write the client**

`frontend/lib/api/insights.ts`:

```ts
import { apiFetch } from "./client";
import type { components } from "./generated/schema";

export type InsightsResponse = components["schemas"]["InsightsResponse"];
export type InsightsRange = "24h" | "7d" | "30d" | "90d";
export const INSIGHTS_RANGES: InsightsRange[] = ["24h", "7d", "30d", "90d"];

export async function getInsights(params: {
  range: InsightsRange;
  mine?: boolean;
}): Promise<InsightsResponse> {
  const q = new URLSearchParams({ range: params.range });
  if (params.mine) q.set("mine", "true");
  return apiFetch<InsightsResponse>(`/insights?${q.toString()}`);
}
```

- [ ] **Step 3: Write the failing chart test**

`frontend/components/composer/bar-chart.test.tsx`:

```tsx
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { BarChart } from "./bar-chart";

const series = [
  { key: "completed", label: "Completed", className: "fill-emerald-500" },
  { key: "failed", label: "Failed", className: "fill-red-500" },
];

describe("BarChart", () => {
  it("renders one labelled bar per day with its totals", () => {
    render(
      <BarChart
        series={series}
        bars={[
          { label: "Nov 27", values: { completed: 3, failed: 1 } },
          { label: "Nov 28", values: { completed: 0, failed: 2 } },
        ]}
      />
    );
    expect(screen.getByRole("img", { name: /Nov 27: Completed 3, Failed 1/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Nov 28: Completed 0, Failed 2/ })).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });

  it("says so when every value is zero", () => {
    render(<BarChart series={series} bars={[{ label: "Nov 27", values: {} }]} />);
    expect(screen.getByText("No data in this period")).toBeInTheDocument();
  });
});
```

- [ ] **Step 4: Run it to verify it fails**

Run: `cd frontend && npx vitest run components/composer/bar-chart.test.tsx`
Expected: FAIL, because `./bar-chart` can't be resolved.

- [ ] **Step 5: Implement**

`frontend/components/composer/bar-chart.tsx`:

```tsx
export type BarSeries = { key: string; label: string; className: string };
export type Bar = { label: string; values: Record<string, number> };

/** Stacked bars in plain SVG. Each bar is an accessible image whose name lists its values. */
export function BarChart({
  bars,
  series,
  height = 160,
}: {
  bars: Bar[];
  series: BarSeries[];
  height?: number;
}) {
  const totals = bars.map((b) => series.reduce((sum, s) => sum + (b.values[s.key] ?? 0), 0));
  const max = Math.max(0, ...totals);
  if (max === 0) {
    return <p className="text-sm text-muted-foreground">No data in this period</p>;
  }
  const width = 100 / bars.length;
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" className="h-40 w-full">
        {bars.map((bar, i) => {
          let y = height;
          const name = `${bar.label}: ${series.map((s) => `${s.label} ${bar.values[s.key] ?? 0}`).join(", ")}`;
          return (
            <g key={bar.label} role="img" aria-label={name}>
              <title>{name}</title>
              {series.map((s) => {
                const h = ((bar.values[s.key] ?? 0) / max) * (height - 4);
                y -= h;
                return h > 0 ? (
                  <rect key={s.key} x={i * width + width * 0.15} y={y} width={width * 0.7} height={h} className={s.className} />
                ) : null;
              })}
            </g>
          );
        })}
      </svg>
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>{bars[0]?.label}</span>
        <span>{bars[bars.length - 1]?.label}</span>
      </div>
      <ul className="flex flex-wrap gap-3 text-xs">
        {series.map((s) => (
          <li key={s.key} className="flex items-center gap-1">
            <svg viewBox="0 0 10 10" className="h-3 w-3" aria-hidden="true">
              <rect width="10" height="10" className={s.className} />
            </svg>
            {s.label}
          </li>
        ))}
      </ul>
    </div>
  );
}
```

- [ ] **Step 6: Run checks**

Run: `cd frontend && npx vitest run components/composer/bar-chart.test.tsx && npm run type-check && npm run format:check && npm run lint`
Expected: all pass. If the format check fails, run `npx prettier --write` on the new files.

- [ ] **Step 7: Commit**

```bash
git add frontend/lib/api/generated/schema.ts frontend/lib/api/insights.ts frontend/components/composer/bar-chart.tsx frontend/components/composer/bar-chart.test.tsx
git commit -m "feat(frontend): Insights API client and an accessible SVG bar chart

Two simple stacked-bar charts do not justify a charting dependency.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Insights page, routes and navigation

**Files:**
- Create: `frontend/components/composer/insights/insights-page.tsx`
- Create: `frontend/components/composer/insights/insights-page.test.tsx`
- Create: `frontend/app/admin/insights/page.tsx`, `frontend/app/designer/insights/page.tsx`
- Modify: `frontend/components/composer/role-nav.tsx` (the Designer `items`, about line 23, and the Admin `items`, about line 39)

**Interfaces:**
- Consumes: `getInsights`, `INSIGHTS_RANGES`, `InsightsResponse`, `BarChart`.
- Produces: `<InsightsPage audience="admin" | "designer" />`.

- [ ] **Step 1: Write the failing page test**

`frontend/components/composer/insights/insights-page.test.tsx`:

```tsx
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getInsights, type InsightsResponse } from "@/lib/api/insights";
import { InsightsPage } from "./insights-page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/designer/insights",
  useSearchParams: () => new URLSearchParams("range=7d"),
}));
vi.mock("@/lib/api/insights", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/insights")>()),
  getInsights: vi.fn(),
}));

const data: InsightsResponse = {
  range: "7d",
  generatedAt: "2026-11-29T10:00:00Z",
  scope: "mine",
  headline: { runs: 4, completed: 2, failed: 1, successRate: 2 / 3, medianRunSeconds: 20, inputTokens: 1500, outputTokens: 300 },
  volume: [{ day: "2026-11-28", completed: 2, failed: 1, canceled: 0, waiting: 1, inProgress: 0 }],
  failures: {
    byCode: [{ failureCode: "execution_error", count: 1, guidance: "A step failed.", workflows: [{ id: "w1", name: "Invoices" }] }],
    recent: [
      { executionId: "e1", workflow: { id: "w1", name: "Invoices" }, failedAt: "2026-11-28T09:00:00Z", failureCode: "execution_error", viewable: true, error: "boom" },
      { executionId: null, workflow: { id: "w1", name: "Invoices" }, failedAt: "2026-11-28T08:00:00Z", failureCode: "execution_error", viewable: false, error: null },
    ],
  },
  speed: { workflows: [], slowestSteps: [], approvalWait: { decisions: 0, medianSeconds: null, maxSeconds: null } },
  tokens: { byDay: [], byWorkflow: [] },
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <InsightsPage audience="designer" />
    </QueryClientProvider>
  );
}

describe("InsightsPage", () => {
  beforeEach(() => vi.mocked(getInsights).mockResolvedValue(data));
  afterEach(() => cleanup());

  it("shows headline numbers", async () => {
    renderPage();
    expect(await screen.findByText("67%")).toBeInTheDocument();
    expect(screen.getByText("20 s")).toBeInTheDocument();
  });

  it("links runs you can open and hides runs you cannot", async () => {
    renderPage();
    const link = await screen.findByRole("link", { name: /Invoices/ });
    expect(link).toHaveAttribute("href", "/runs/w1/executions/e1");
    expect(screen.getByText("Run by another user")).toBeInTheDocument();
    expect(screen.queryByText("boom")).toBeInTheDocument();
  });

  it("shows an empty message when there are no runs", async () => {
    vi.mocked(getInsights).mockResolvedValue({ ...data, headline: { ...data.headline, runs: 0 } });
    renderPage();
    expect(await screen.findByText("No runs in this period")).toBeInTheDocument();
  });

  it("shows a retry card when the request fails", async () => {
    vi.mocked(getInsights).mockRejectedValue(new Error("down"));
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
```

Before relying on the link format, check the real run-detail route: `frontend/app/runs/[workflowId]/executions/[executionId]/page.tsx` gives `/runs/{workflowId}/executions/{executionId}`.

- [ ] **Step 2: Run it to verify it fails**

Run: `cd frontend && npx vitest run components/composer/insights/insights-page.test.tsx`
Expected: FAIL, because `./insights-page` can't be resolved.

- [ ] **Step 3: Implement the page**

`frontend/components/composer/insights/insights-page.tsx`:

```tsx
"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { getInsights, INSIGHTS_RANGES, type InsightsRange, type InsightsResponse } from "@/lib/api/insights";
import { BarChart } from "@/components/composer/bar-chart";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

const STATUS_SERIES = [
  { key: "completed", label: "Completed", className: "fill-emerald-500" },
  { key: "failed", label: "Failed", className: "fill-red-500" },
  { key: "waiting", label: "Waiting for approval", className: "fill-amber-400" },
  { key: "canceled", label: "Canceled", className: "fill-slate-400" },
  { key: "inProgress", label: "Running or queued", className: "fill-sky-400" },
];
const MODEL_COLOURS = ["fill-violet-500", "fill-sky-500", "fill-emerald-500", "fill-amber-500", "fill-rose-500", "fill-slate-400"];

const fmtInt = (n: number) => n.toLocaleString();
const fmtSeconds = (s: number | null | undefined) =>
  s == null ? "—" : s < 120 ? `${Math.round(s)} s` : s < 7200 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
const fmtPct = (r: number | null | undefined) => (r == null ? "—" : `${Math.round(r * 100)}%`);
const fmtDay = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });

function Stat({ title, value }: { title: string; value: string }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground">{title}</CardTitle>
      </CardHeader>
      <CardContent className="text-2xl font-semibold">{value}</CardContent>
    </Card>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h3 className="text-lg font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Body({ data }: { data: InsightsResponse }) {
  const h = data.headline;
  const models = [...new Set(data.tokens.byDay.map((d) => d.model))];
  const tokenDays = [...new Set(data.tokens.byDay.map((d) => d.day))];
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat title="Runs" value={fmtInt(h.runs)} />
        <Stat title="Success rate" value={fmtPct(h.successRate)} />
        <Stat title="Median run time" value={fmtSeconds(h.medianRunSeconds)} />
        <Stat title="LLM tokens (in / out)" value={`${fmtInt(h.inputTokens)} / ${fmtInt(h.outputTokens)}`} />
      </div>
      {h.runs === 0 ? (
        <p className="text-sm text-muted-foreground">No runs in this period</p>
      ) : (
        <>
          <Section title="Volume">
            <BarChart
              series={STATUS_SERIES}
              bars={data.volume.map((d) => ({ label: fmtDay(d.day), values: { completed: d.completed, failed: d.failed, canceled: d.canceled, waiting: d.waiting, inProgress: d.inProgress } }))}
            />
          </Section>
          <Section title="Failures">
            {data.failures.byCode.length === 0 ? (
              <p className="text-sm text-muted-foreground">No failures in this period</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="text-left text-muted-foreground">
                  <tr><th>Reason</th><th>Count</th><th>Workflows</th></tr>
                </thead>
                <tbody>
                  {data.failures.byCode.map((f) => (
                    <tr key={f.failureCode ?? "none"} className="border-t align-top">
                      <td className="py-2 pr-4"><code>{f.failureCode ?? "unclassified"}</code><div className="text-muted-foreground">{f.guidance}</div></td>
                      <td className="py-2 pr-4">{f.count}</td>
                      <td className="py-2">{f.workflows.map((w) => w.name).join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {data.failures.recent.length > 0 && (
              <ul className="space-y-1 text-sm">
                {data.failures.recent.map((r, i) => (
                  <li key={r.executionId ?? `hidden-${i}`} className="flex flex-wrap gap-2">
                    {r.viewable && r.executionId ? (
                      <Link className="underline" href={`/runs/${r.workflow.id}/executions/${r.executionId}`}>{r.workflow.name}</Link>
                    ) : (
                      <span>{r.workflow.name} · <span className="text-muted-foreground">Run by another user</span></span>
                    )}
                    <span className="text-muted-foreground">{new Date(r.failedAt).toLocaleString()}</span>
                    <code>{r.failureCode ?? "unclassified"}</code>
                    {r.error && <span className="text-muted-foreground">{r.error}</span>}
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Speed">
            <table className="w-full text-sm">
              <thead className="text-left text-muted-foreground"><tr><th>Workflow</th><th>Runs</th><th>Median</th><th>Slowest</th></tr></thead>
              <tbody>
                {data.speed.workflows.map((w) => (
                  <tr key={w.workflow.id} className="border-t"><td className="py-2 pr-4">{w.workflow.name}</td><td>{w.runs}</td><td>{fmtSeconds(w.medianSeconds)}</td><td>{fmtSeconds(w.maxSeconds)}</td></tr>
                ))}
              </tbody>
            </table>
            {data.speed.slowestSteps.length > 0 && (
              <table className="w-full text-sm">
                <thead className="text-left text-muted-foreground"><tr><th>Slowest steps</th><th>Workflow</th><th>Median</th><th>Slowest</th></tr></thead>
                <tbody>
                  {data.speed.slowestSteps.map((s) => (
                    <tr key={`${s.workflow.id}-${s.nodeId}`} className="border-t"><td className="py-2 pr-4">{s.nodeLabel}</td><td>{s.workflow.name}</td><td>{fmtSeconds(s.medianMs / 1000)}</td><td>{fmtSeconds(s.maxMs / 1000)}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="text-sm">
              Approval wait: median {fmtSeconds(data.speed.approvalWait.medianSeconds)}, longest {fmtSeconds(data.speed.approvalWait.maxSeconds)} ({data.speed.approvalWait.decisions} decisions).{" "}
              <span className="text-muted-foreground">Counted from 27 Nov 2026, when attempt history began.</span>
            </p>
          </Section>
          <Section title="LLM tokens">
            <BarChart
              series={models.map((m, i) => ({ key: m, label: m, className: MODEL_COLOURS[i % MODEL_COLOURS.length] }))}
              bars={tokenDays.map((day) => ({
                label: fmtDay(day),
                values: Object.fromEntries(data.tokens.byDay.filter((d) => d.day === day).map((d) => [d.model, d.inputTokens + d.outputTokens])),
              }))}
            />
            <table className="w-full text-sm">
              <thead className="text-left text-muted-foreground"><tr><th>Workflow</th><th>Model</th><th>Calls</th><th>Input</th><th>Output</th></tr></thead>
              <tbody>
                {data.tokens.byWorkflow.map((t) => (
                  <tr key={`${t.workflow.id}-${t.model}`} className="border-t"><td className="py-2 pr-4">{t.workflow.name}</td><td>{t.model}</td><td>{fmtInt(t.calls)}</td><td>{fmtInt(t.inputTokens)}</td><td>{fmtInt(t.outputTokens)}</td></tr>
                ))}
              </tbody>
            </table>
            <p className="text-sm text-muted-foreground">Token counts start when Insights shipped; earlier runs show none.</p>
          </Section>
        </>
      )}
    </>
  );
}

export function InsightsPage({ audience }: { audience: "admin" | "designer" }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const raw = params.get("range");
  const range: InsightsRange = INSIGHTS_RANGES.includes(raw as InsightsRange) ? (raw as InsightsRange) : "7d";
  const mine = audience === "admin" && params.get("mine") === "true";
  const q = useQuery({ queryKey: ["insights", range, mine], queryFn: () => getInsights({ range, mine }) });

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value === null) next.delete(key);
    else next.set(key, value);
    router.replace(`${pathname}?${next.toString()}`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-2xl font-semibold">Insights</h2>
        <div className="flex items-center gap-3">
          {audience === "admin" && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={mine} onChange={(e) => setParam("mine", e.target.checked ? "true" : null)} />
              Only my workflows
            </label>
          )}
          <select aria-label="Time range" className="rounded border bg-background px-2 py-1 text-sm" value={range} onChange={(e) => setParam("range", e.target.value)}>
            {INSIGHTS_RANGES.map((r) => (<option key={r} value={r}>{r}</option>))}
          </select>
        </div>
      </div>
      {q.isLoading && <Skeleton className="h-40 w-full" />}
      {q.isError && (
        <Card>
          <CardContent className="flex items-center justify-between gap-4 py-4">
            <span className="text-sm">Insights could not be loaded.</span>
            <Button variant="outline" onClick={() => void q.refetch()}>Retry</Button>
          </CardContent>
        </Card>
      )}
      {q.data && <Body data={q.data} />}
    </div>
  );
}
```

If `@/components/ui/button` doesn't exist, use the same button component the admin pages use: `grep -rn "components/ui/button" frontend/app/admin | head -1`.

- [ ] **Step 4: Routes and navigation**

`frontend/app/admin/insights/page.tsx`:

```tsx
"use client";

import { InsightsPage } from "@/components/composer/insights/insights-page";

export default function AdminInsightsPage() {
  return <InsightsPage audience="admin" />;
}
```

`frontend/app/designer/insights/page.tsx`:

```tsx
"use client";

import { InsightsPage } from "@/components/composer/insights/insights-page";

export default function DesignerInsightsPage() {
  return <InsightsPage audience="designer" />;
}
```

In `frontend/components/composer/role-nav.tsx`, change the Designer group's items to:

```ts
    items: [
      { href: "/designer", label: "Workflows" },
      { href: "/designer/insights", label: "Insights" },
    ],
```

and add `{ href: "/admin/insights", label: "Insights" },` to the Admin group's items, directly after `{ href: "/admin", label: "Dashboard" },`.

If `useSearchParams` makes `next build` complain about a missing Suspense boundary, wrap `<InsightsPage …/>` in `<Suspense>` from `react` in both route files.

- [ ] **Step 5: Run checks**

Run: `cd frontend && npx vitest run && npm run type-check && npm run format:check && npm run lint && npm run build`
Expected: all pass, and the build lists `/admin/insights` and `/designer/insights`.

- [ ] **Step 6: Commit**

```bash
git add frontend/components/composer/insights frontend/app/admin/insights frontend/app/designer/insights frontend/components/composer/role-nav.tsx
git commit -m "feat(frontend): Insights page for admins and designers

One scrolling page: headline numbers, then volume, failures, speed and
LLM tokens. Runs the viewer cannot open are shown without a link or
error text.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: End-to-end smoke test and documentation

**Files:**
- Create: `frontend/e2e/insights.spec.ts`
- Modify:
  - `docs/decisions.md` (append ADR-0038);
  - `docs/api-reference.md` (`/insights` route and a rate-limit row);
  - `docs/admin-guide.md` and `docs/designer-guide.md` (an Insights section in each);
  - `docs/architecture.md` (`llm_usage` and `src/insights/`, revision list up to `0007`);
  - `docs/product-capabilities.md`;
  - `docs/saas/privacy.md` (an `llm_usage` row: counts only);
  - `docs/operations/postgres-setup.md`, `production-deployment.md`, `disaster-recovery.md`, `gcp-cloud-run-setup.md` and `incident-response.md` (wherever they name the head revision `0006_drop_legacy_tables` as current, add `0007_llm_usage` as the new head; leave the phase 7 rollback text, which is about `0006` specifically);
  - `CHANGELOG.md` (a new `[Unreleased]` entry).

- [ ] **Step 1: E2E spec**

`frontend/e2e/insights.spec.ts`. Copy `promoteToAdmin` and `loginAs` verbatim from `frontend/e2e/admin.spec.ts`, then:

```ts
import { test, expect } from "@playwright/test";
import { createTestUser, cleanupTestUsers } from "./fixtures/test-user";

test.afterEach(async () => {
  await cleanupTestUsers();
});

test("admin opens Insights and sees headline numbers and the range picker", async ({ page }) => {
  const user = await createTestUser();
  promoteToAdmin(user.email);
  await loginAs(page, user.email, user.password);
  await page.goto("/admin/insights");
  await expect(page.getByRole("heading", { name: "Insights" })).toBeVisible();
  await expect(page.getByText("Success rate")).toBeVisible();
  await page.getByLabel("Time range").selectOption("30d");
  await expect(page).toHaveURL(/range=30d/);
  await expect(page.getByText("Only my workflows")).toBeVisible();
});

test("a member opens Insights from the Designer menu", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await page.goto("/designer/insights");
  await expect(page.getByRole("heading", { name: "Insights" })).toBeVisible();
  await expect(page.getByText("Only my workflows")).toHaveCount(0);
});
```

Run it with the backend and frontend dev servers running against the local database: `cd frontend && npx playwright test e2e/insights.spec.ts`. Expected: 2 passed.

- [ ] **Step 2: ADR-0038** (append to `docs/decisions.md`, in the existing ADR format)

```markdown
## ADR-0038: In-app Insights from Postgres, not the telemetry pipeline

**Status:** Accepted (2026-11-29)

**Context.** People wanted to see workflow health inside Composer. OpenTelemetry export goes to Google Cloud, needs a collector sidecar, samples 10% of traces, is off in production, and today emits only provider and WebSocket metrics. Run status, failure codes, timings, attempts and approvals are already in Postgres; LLM token counts were stored nowhere.

**Decision.** An Insights page (`/admin/insights`, `/designer/insights`) backed by one `GET /insights` route that runs live SQL aggregates. A new `llm_usage` table (revision `0007`) gets one row of token counts per model response, written by a LangChain callback attached in `build_chat_model`; it never fails a run. Admins see everything; designers see workflows they own, including other users' runs as counts only, without ids or error text. No prices or cost; no charting dependency; no pre-aggregated rollups.

**Consequences.** Numbers are exact and current. Token counts start when this shipped. Query cost grows with runs in range; indexes on `started_at` and `(workflow_id, started_at)` keep 100k runs fast, and rollups can be added behind the same API if needed. OpenTelemetry remains for infrastructure signals.
```

- [ ] **Step 3: Update the other docs**

For each file listed under **Files**, write the text from what the code now does: route, parameters, scope rule, rate limit (30/min per user), the sections on the page, where token counts come from, and that only counts are stored. Add the CHANGELOG entry under `## [Unreleased]`, in the same shape as the existing entries: "### Added — in-app Insights (2026-11-29)" with why, what, scope and privacy, the new table and revision, and tests.

- [ ] **Step 4: Full verification**

From the repo root:

```bash
$PY -m ruff check src tests && $PY -m ruff format --check src tests && $PY -m pyright src tests
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false $PY -m pytest -q -m "not integration"
TEST_DATABASE_URL=<local> DATABASE_URL=<local> LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false $PY -m pytest -q -m integration
$PY scripts/check_doc_links.py
cd frontend && npm run format:check && npm run type-check && npm run lint && npx vitest run && npm run build
```

Expected: everything passes, except the two known timing flakes (`test_rate_limits` lock-timeout and `test_in_app_resume_vs_email_confirm[3]`). If either fails, re-run it alone and record the result.

- [ ] **Step 5: Commit**

```bash
git add frontend/e2e/insights.spec.ts docs CHANGELOG.md
git commit -m "docs: Insights (ADR-0038, API, guides, privacy, runbook head 0007) + e2e smoke

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
