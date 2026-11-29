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
            "INSERT INTO users (id, email, updated_at) "
            "VALUES (gen_random_uuid()::text, gen_random_uuid()::text || '@t.local', now()) "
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
