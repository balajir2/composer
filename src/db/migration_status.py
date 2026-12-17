"""Where the database stands against the code's Alembic head (ADR-0045).

    python -m src.db.migration_status            # exit 1 unless at the head
    python -m src.db.migration_status --state    # print behind | at-head | newer
    ... --ini target/alembic.ini                 # classify against another checkout's scripts

A forward release upgrades, then requires `at-head` before any traffic moves.
A manual rollback deploys an older commit whose code does not know the newest
revision: `newer`. The release workflow allows that for manual dispatches
alone, never upgrading or downgrading the database, and `--allow-newer` always
runs the contract guard (src/db/rollback_guard.py) against main's history
(this checkout's alembic.ini): a rollback across a CONTRACT_STEP revision, or
over a history the guard cannot prove linear, is refused. There is no flag to
skip it.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

from src.config import get_settings
from src.db.engine import build_engine, connect_with_retry
from src.db.rollback_guard import RollbackRefused, check_rollback, sanitize

ROOT = Path(__file__).resolve().parents[2]
# Main's scripts, as verified: the only history that knows every released revision.
HISTORY_INI = ROOT / "alembic.ini"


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


def state(db_heads: tuple[str, ...], script: ScriptDirectory) -> str:
    """behind | at-head | newer | invalid:<why>."""
    try:
        heads = tuple(script.get_heads())
        known = {rev.revision for rev in script.walk_revisions()}
    except Exception:  # a history Alembic cannot load is not a state to act on
        return "invalid:the code's Alembic revision history cannot be loaded"
    if len(heads) != 1:
        return f"invalid:the code has {len(heads)} Alembic heads"
    if len(db_heads) != 1:
        return f"invalid:the database is at {sorted(db_heads) or 'no revision'}"
    current = db_heads[0]
    if current == heads[0]:
        return "at-head"
    # Not in this code's history: written by newer code (a rollback target is older).
    return "behind" if current in known else "newer"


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


def _script(ini: Path) -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ini)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.db.migration_status")
    parser.add_argument(
        "--ini",
        type=Path,
        default=ROOT / "alembic.ini",
        help="alembic.ini of the code being released (its scripts define the head)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--state", action="store_true", help="print behind | at-head | newer")
    mode.add_argument(
        "--allow-newer",
        action="store_true",
        help="also accept a database newer than the code, unless that crosses a contract step",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    script = _script(args.ini)
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            db = runner.run(database_heads())
    else:
        db = asyncio.run(database_heads())
    current = state(db, script)
    if args.state:
        # The workflow echoes this into an ::error:: line: one safe line only.
        print(sanitize(current))
        return 1 if current.startswith("invalid:") else 0
    if current.startswith("invalid:"):
        print(f"::error::{sanitize(current.removeprefix('invalid:'))}", file=sys.stderr)
        return 1
    if args.allow_newer and current == "newer":
        try:
            # Fresh script directories: state() already built the target's revision
            # map outside the guard's warning handling.
            revision = check_rollback(_script(HISTORY_INI), _script(args.ini), db)
        except RollbackRefused as refused:
            print(f"::error::Rollback refused: {sanitize(str(refused))}", file=sys.stderr)
            return 1
        print(revision)
        return 0
    problem = compare(db, tuple(script.get_heads()))
    if problem:
        print(f"::error::{problem}", file=sys.stderr)
        return 1
    print(db[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
