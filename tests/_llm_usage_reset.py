"""Shared helper that removes the ``llm_usage`` rows a test left behind.

Alembic 0007's downgrade refuses, on purpose, while any ``llm_usage`` row exists (it would drop
token history), and the older migration tests downgrade below 0007 on the shared test database.
Same approach as ``tests/_attempt_reset.py``: snapshot the ids present before a test and delete
every other row afterwards. Rows that existed before the test are never touched.
"""

import os
from typing import Any

import psycopg

from src.db.url import to_libpq_url


async def _connect() -> psycopg.AsyncConnection[Any]:
    return await psycopg.AsyncConnection.connect(
        to_libpq_url(os.environ["TEST_DATABASE_URL"]), autocommit=True, prepare_threshold=None
    )


async def _exists(conn: psycopg.AsyncConnection[Any], table: str) -> bool:
    row = await (await conn.execute("SELECT to_regclass(%s)", (table,))).fetchone()
    return row is not None and row[0] is not None


async def llm_usage_ids() -> set[str] | None:
    """The llm_usage ids present before the test; None when there is no test database or the
    table is absent (an Alembic test may have downgraded it away)."""
    if not os.environ.get("TEST_DATABASE_URL"):
        return None
    async with await _connect() as conn:
        if not await _exists(conn, "llm_usage"):
            return None
        cur = await conn.execute("SELECT id FROM llm_usage")
        return {str(r[0]) for r in await cur.fetchall()}


async def delete_llm_usage_except(keep: set[str] | None) -> None:
    """Delete every llm_usage row not present at snapshot time. With no snapshot (None)
    nothing is swept."""
    if keep is None or not os.environ.get("TEST_DATABASE_URL"):
        return
    async with await _connect() as conn:
        if not await _exists(conn, "llm_usage"):
            return
        await conn.execute("DELETE FROM llm_usage WHERE id <> ALL(%s)", (list(keep),))
