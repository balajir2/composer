"""Revision 0008 drops the single-column workflow_id index, round-trips, and workflow-scoped
queries keep an index that leads with workflow_id."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
PREV = "0007_llm_usage"
THIS = "0008_drop_workflow_id_idx"
DROPPED = "workflow_executions_workflow_id_idx"
KEPT = "workflow_executions_workflow_id_started_at_idx"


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


def _exists(conn: psycopg.Connection, name: str) -> bool:
    row = conn.execute("SELECT to_regclass(%s)", (f"public.{name}",)).fetchone()
    return row is not None and row[0] is not None


def test_downgrade_then_upgrade_round_trips() -> None:
    try:
        _alembic("downgrade", PREV)
        with _conn() as conn:
            assert _exists(conn, DROPPED)
            assert _exists(conn, KEPT)
        _alembic("upgrade", THIS)
        with _conn() as conn:
            assert not _exists(conn, DROPPED)
            assert _exists(conn, KEPT)
    finally:
        _alembic("upgrade", "head")


def test_upgrade_is_idempotent_when_the_index_is_already_gone() -> None:
    # A re-run of a half-applied deploy must not fail on the missing index.
    try:
        _alembic("downgrade", PREV)
        with _conn() as conn:
            conn.execute("SET lock_timeout = '10s'")
            conn.execute(f"DROP INDEX {DROPPED}")
        _alembic("upgrade", THIS)
        with _conn() as conn:
            assert not _exists(conn, DROPPED)
    finally:
        _alembic("upgrade", "head")


def test_workflow_scoped_lookup_still_uses_an_index() -> None:
    tag = secrets.token_hex(6)
    user_id, wf_id = f"u-{tag}", f"w-{tag}"
    with _conn() as conn:
        conn.execute(
            "INSERT INTO users (id, email, updated_at) VALUES (%s, %s, now())",
            (user_id, f"{tag}@t.local"),
        )
        conn.execute(
            "INSERT INTO workflows (id, user_id, name, nodes, edges, updated_at) "
            "VALUES (%s, %s, 'wf', '[]', '[]', now())",
            (wf_id, user_id),
        )
        try:
            conn.execute(
                "INSERT INTO workflow_executions (id, workflow_id, user_id, status, "
                "node_results, variables, thread_id, started_at) "
                "SELECT %s || i, %s, %s, 'completed', '{}', '{}', %s || i, "
                "now() - (i || ' minutes')::interval FROM generate_series(1, 3000) i",
                (f"e-{tag}-", wf_id, user_id, f"t-{tag}-"),
            )
            conn.execute("ANALYZE workflow_executions")
            plan = "\n".join(
                r[0]
                for r in conn.execute(
                    "EXPLAIN SELECT * FROM workflow_executions WHERE workflow_id = %s "
                    "ORDER BY started_at DESC LIMIT 20",
                    (wf_id,),
                )
            )
            assert KEPT in plan, plan
            assert DROPPED not in plan
        finally:
            conn.execute("DELETE FROM workflows WHERE id = %s", (wf_id,))
            conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
