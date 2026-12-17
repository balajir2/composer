"""Confirm the database is at exactly the code's Alembic head (ADR-0045).

The deploy runs this after `alembic upgrade head` and before any traffic moves:

    python -m src.db.migration_status

It prints the database revision (recorded in the release summary) and exits 1
when the database is behind, ahead of, or branched away from the code's single
head, or when the code itself has more than one head.
"""

import asyncio
import sys
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

from src.config import get_settings
from src.db.engine import build_engine, connect_with_retry

ROOT = Path(__file__).resolve().parents[2]


def code_heads(ini: Path = ROOT / "alembic.ini") -> tuple[str, ...]:
    return tuple(ScriptDirectory.from_config(Config(str(ini))).get_heads())


def compare(db_heads: tuple[str, ...], heads: tuple[str, ...]) -> str | None:
    """None when the database matches the code; otherwise why not."""
    if len(heads) != 1:
        return f"the code has {len(heads)} Alembic heads {sorted(heads)}; merge them first"
    if len(db_heads) != 1:
        return f"the database is at {sorted(db_heads) or 'no revision'}, expected {heads[0]}"
    if db_heads[0] != heads[0]:
        return f"the database is at {db_heads[0]}, expected {heads[0]}"
    return None


def _current(connection: Connection) -> tuple[str, ...]:
    return tuple(MigrationContext.configure(connection).get_current_heads())


async def database_heads() -> tuple[str, ...]:
    settings = get_settings()
    engine = build_engine(settings, for_migrations=True)
    try:
        await connect_with_retry(engine, settings)
        async with engine.connect() as conn:
            return await conn.run_sync(_current)
    finally:
        await engine.dispose()


def main() -> int:
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            db = runner.run(database_heads())
    else:
        db = asyncio.run(database_heads())
    problem = compare(db, code_heads())
    if problem:
        print(f"::error::{problem}", file=sys.stderr)
        return 1
    print(db[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
