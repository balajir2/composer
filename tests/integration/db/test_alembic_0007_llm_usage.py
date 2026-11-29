"""Revision 0007 round-trips, and llm_usage rows go away with their run."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg
import psycopg.errors
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
PREV = "0006_drop_legacy_tables"
THIS = "0007_llm_usage"


def _alembic(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": os.environ["TEST_DATABASE_URL"]},
        capture_output=True,
        text=True,
        timeout=300,
    )
    if check:
        assert done.returncode == 0, done.stdout + done.stderr
    return done


def _conn() -> psycopg.Connection:
    return psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)


def _relation_exists(conn: psycopg.Connection, name: str) -> bool:
    row = conn.execute("SELECT to_regclass(%s)", (f"public.{name}",)).fetchone()
    return row is not None and row[0] is not None


INDEXES = (
    "llm_usage_created_at_idx",
    "llm_usage_workflow_id_created_at_idx",
    "llm_usage_execution_id_idx",
    "workflow_executions_started_at_idx",
    "workflow_executions_workflow_id_started_at_idx",
)


def _seed(conn: psycopg.Connection, tag: str) -> tuple[str, str, str]:
    """Insert a user, a workflow and a run; return their ids."""
    user_id, wf_id, ex_id = f"u-{tag}", f"w-{tag}", f"e-{tag}"
    conn.execute(
        "INSERT INTO users (id, email, updated_at) VALUES (%s, %s, now())",
        (user_id, f"{tag}@t.local"),
    )
    conn.execute(
        "INSERT INTO workflows (id, user_id, name, nodes, edges, updated_at) "
        "VALUES (%s, %s, 'wf', '[]', '[]', now())",
        (wf_id, user_id),
    )
    conn.execute(
        "INSERT INTO workflow_executions (id, workflow_id, user_id, status, node_results, "
        "variables, thread_id) VALUES (%s, %s, %s, 'completed', '{}', '{}', %s)",
        (ex_id, wf_id, user_id, f"t-{tag}"),
    )
    return user_id, wf_id, ex_id


def _add_usage(conn: psycopg.Connection, tag: str, ex_id: str, wf_id: str, tokens: int = 3) -> None:
    conn.execute(
        "INSERT INTO llm_usage (id, execution_id, workflow_id, provider, model, "
        "input_tokens, output_tokens) VALUES (%s, %s, %s, 'openai', 'gpt', %s, 4)",
        (f"l-{tag}", ex_id, wf_id, tokens),
    )


def _cleanup(conn: psycopg.Connection, user_id: str, wf_id: str) -> None:
    # workflows.user_id has no FK to users: delete the workflow (cascades), then the user.
    conn.execute("DELETE FROM workflows WHERE id = %s", (wf_id,))
    conn.execute("DELETE FROM users WHERE id = %s", (user_id,))


def _usage_count(conn: psycopg.Connection, ex_id: str) -> int:
    row = conn.execute(
        "SELECT count(*) FROM llm_usage WHERE execution_id = %s", (ex_id,)
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_downgrade_then_upgrade_round_trips() -> None:
    try:
        _alembic("downgrade", PREV)
        with _conn() as conn:
            assert not _relation_exists(conn, "llm_usage")
            for name in INDEXES:
                assert not _relation_exists(conn, name), name
        _alembic("upgrade", THIS)
        with _conn() as conn:
            assert _relation_exists(conn, "llm_usage")
            for name in INDEXES:
                assert _relation_exists(conn, name), name
    finally:
        _alembic("upgrade", "head")


def test_downgrade_refuses_while_usage_rows_exist() -> None:
    tag = secrets.token_hex(6)
    with _conn() as conn:
        user_id, wf_id, ex_id = _seed(conn, tag)
        try:
            _add_usage(conn, tag, ex_id, wf_id)
            done = _alembic("downgrade", PREV, check=False)
            assert done.returncode != 0
            assert "refusing to downgrade" in done.stdout + done.stderr
            assert _relation_exists(conn, "llm_usage")
            assert _usage_count(conn, ex_id) == 1
        finally:
            _cleanup(conn, user_id, wf_id)
            # If the guard ever regresses and the downgrade succeeds, put the schema back.
            _alembic("upgrade", "head")


def test_usage_rows_are_deleted_with_their_run() -> None:
    tag = secrets.token_hex(6)
    with _conn() as conn:
        user_id, wf_id, ex_id = _seed(conn, tag)
        try:
            _add_usage(conn, tag, ex_id, wf_id)
            conn.execute("DELETE FROM workflow_executions WHERE id = %s", (ex_id,))
            assert _usage_count(conn, ex_id) == 0
        finally:
            _cleanup(conn, user_id, wf_id)


def test_usage_rows_are_deleted_with_their_workflow() -> None:
    tag = secrets.token_hex(6)
    with _conn() as conn:
        user_id, wf_id, ex_id = _seed(conn, tag)
        try:
            _add_usage(conn, tag, ex_id, wf_id)
            conn.execute("DELETE FROM workflows WHERE id = %s", (wf_id,))
            assert _usage_count(conn, ex_id) == 0
        finally:
            _cleanup(conn, user_id, wf_id)


def test_negative_token_counts_are_rejected() -> None:
    tag = secrets.token_hex(6)
    with _conn() as conn:
        user_id, wf_id, ex_id = _seed(conn, tag)
        try:
            with pytest.raises(psycopg.errors.CheckViolation):
                _add_usage(conn, tag, ex_id, wf_id, tokens=-1)
        finally:
            _cleanup(conn, user_id, wf_id)
