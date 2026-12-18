"""Concurrent `alembic upgrade` runs serialize on the advisory lock (ADR-0045).

Two releases, or a release and an operator, must never run DDL at the same
time. env.py takes a transaction-scoped advisory lock with a bounded wait and
sets lock_timeout/statement_timeout before running any revision.
"""

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from src.db.migration_status import code_heads

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
# Mirrors MIGRATION_LOCK_KEY in src/db/migrations/env.py (not importable: that
# module runs migrations at import time).
MIGRATION_LOCK_KEY = 7_311_190_457


def _env_key() -> int:
    text = (ROOT / "src/db/migrations/env.py").read_text(encoding="utf-8")
    return int(text.split("MIGRATION_LOCK_KEY = ", 1)[1].split("\n", 1)[0].replace("_", ""))


def _alembic_cmd(*args: str) -> list[str]:
    return [sys.executable, "-m", "alembic", *args]


def _env() -> dict[str, str]:
    return {**os.environ, "DATABASE_URL": os.environ["TEST_DATABASE_URL"]}


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _alembic_cmd(*args), cwd=ROOT, env=_env(), capture_output=True, text=True, timeout=300
    )


def _db_revision() -> str:
    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as conn:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    assert row is not None
    return str(row[0])


def _previous_revision() -> str:
    names = sorted(p.stem for p in (ROOT / "src/db/migrations/versions").glob("0*.py"))
    return names[-2]


def test_lock_key_matches_env() -> None:
    assert _env_key() == MIGRATION_LOCK_KEY


def test_a_migrator_blocked_by_another_gives_up_cleanly() -> None:
    holder = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)
    try:
        holder.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK_KEY,))
        blocked = _alembic("-x", "advisory_lock_wait=2s", "upgrade", "head")
        assert blocked.returncode != 0
        assert "lock timeout" in (blocked.stdout + blocked.stderr).lower()
    finally:
        holder.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK_KEY,))
        holder.close()
    # Once the other migrator is done, the same command succeeds.
    done = _alembic("upgrade", "head")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (_db_revision(),) == code_heads()


def test_two_concurrent_upgrades_both_succeed_and_apply_once() -> None:
    try:
        down = _alembic("downgrade", _previous_revision())
        assert down.returncode == 0, down.stdout + down.stderr
        procs = [
            subprocess.Popen(
                _alembic_cmd("upgrade", "head"),
                cwd=ROOT,
                env=_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            for _ in range(2)
        ]
        outputs = [p.communicate(timeout=300)[0] for p in procs]
        assert [p.returncode for p in procs] == [0, 0], outputs
        assert (_db_revision(),) == code_heads()
    finally:
        _alembic("upgrade", "head")


def test_invalid_timeout_override_is_refused() -> None:
    bad = _alembic("-x", "statement_timeout=0; DROP TABLE users", "upgrade", "head")
    assert bad.returncode != 0
    assert "is not a duration" in bad.stdout + bad.stderr


def test_unknown_timeout_override_is_refused_not_ignored() -> None:
    # A typo must not silently keep the default.
    bad = _alembic("-x", "statement-timeout=30min", "upgrade", "head")
    assert bad.returncode != 0
    assert "unknown -x" in bad.stdout + bad.stderr
