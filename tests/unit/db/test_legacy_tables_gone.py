"""Nothing outside the frozen revisions and their tests refers to the dropped tables or the bridge
code that existed for them (phase 7, revision 0006).

The allow-list is per line, not per file: each entry is the exact stripped text of a line that
names a dropped object on purpose, with how many times that line may appear. A new mention in an
allowed file therefore fails, as does a second copy of an allowed line."""

from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SELF = Path(__file__).resolve()

FORBIDDEN = (
    "langgraph_checkpoint",
    "LangGraphCheckpoint",
    "LegacyCheckpointSaver",
    "bring_forward",
    "_prisma_migrations",
    "composer checkpoints",
    "src.checkpoints.sync",
)

# Lines that name the dropped objects on purpose: the 0006 tests, the adoption tests that build
# the ledger by hand, and tests/comments asserting that the tables and the bridge are gone.
# This file is exempt as a whole, because it has to spell out the forbidden words.
ALLOWED: dict[str, dict[str, int]] = {
    "src/db/schema_filters.py": {
        "# Alembic's own bookkeeping table. (``_prisma_migrations`` was ignored until revision 0006": 1,
    },
    "tests/integration/db/repos/test_checkpoints.py": {
        'for table in ("langgraph_checkpoints", "langgraph_checkpoint_writes"):': 1,
    },
    "tests/integration/sqla_phase5/test_deliberate_changes.py": {
        "\"SELECT to_regclass('langgraph_checkpoints'),\"": 1,
        "\" to_regclass('langgraph_checkpoint_writes')\"": 1,
    },
    "tests/unit/engine/test_resume_checkpoint_probe.py": {
        'assert not hasattr(lge_mod, "bring_forward")': 1,
    },
    "tests/integration/db/test_baseline_schema.py": {
        'CREATE TABLE "_prisma_migrations" (': 1,
        '"INSERT INTO _prisma_migrations (id, checksum, finished_at, rolled_back_at,"': 2,
        "def test_unknown_prisma_migrations_are_refused(scratch_db: str) -> None:": 1,
        'conn.execute("DROP TABLE _prisma_migrations")  # 0001 must not look at it again': 1,
        'LEGACY = {"langgraph_checkpoints", "langgraph_checkpoint_writes", "_prisma_migrations"}': 1,
        'assert "_prisma_migrations" not in _tables(scratch_db)': 1,
    },
    "tests/integration/db/schema_catalog.py": {
        "# _prisma_migrations stays ignored: the adoption tests build it by hand and compare with the": 1,
        'IGNORED = frozenset({"alembic_version", "_prisma_migrations"})': 1,
    },
    "tests/integration/db/test_alembic_0006_drop_legacy_tables.py": {
        'OLD = ("langgraph_checkpoint_writes", "langgraph_checkpoints")': 1,
        '"INSERT INTO langgraph_checkpoints (thread_id, checkpoint_id, checkpoint, metadata) "': 2,
        '"INSERT INTO langgraph_checkpoint_writes "': 1,
        'conn.execute("DELETE FROM langgraph_checkpoint_writes WHERE thread_id = %s", (thread,))': 1,
        'conn.execute("DELETE FROM langgraph_checkpoints WHERE thread_id = %s", (thread,))': 1,
        'assert _present(*OLD, "_prisma_migrations") == set()': 1,
        'assert _present("_prisma_migrations") == set()  # D3: not recreated': 1,
        'assert "composer checkpoints copy --to postgres" in out and "6ce5495" in out': 1,
        'blocker.execute("LOCK TABLE langgraph_checkpoints IN ROW EXCLUSIVE MODE")': 1,
    },
    "tests/unit/db/test_schema_filters.py": {
        'assert include_name("_prisma_migrations", "table", {}) is True  # dropped by 0006; not special': 1,
    },
    "tests/unit/db/test_baseline_frozen.py": {
        "def test_twenty_prisma_migrations_in_order() -> None:": 1,
    },
    "tests/unit/test_deploy_workflow.py": {
        'assert not any("composer checkpoints" in ln for ln in lines)': 1,
    },
}


def _files() -> list[Path]:
    found: list[Path] = []
    for path in (ROOT / "src").rglob("*.py"):
        if "migrations/versions" in path.as_posix() or "__pycache__" in path.parts:
            continue
        found.append(path)
    for path in (ROOT / "tests").rglob("*.py"):
        if "__pycache__" in path.parts or path.resolve() == SELF:
            continue
        found.append(path)
    found.extend((ROOT / ".github" / "workflows").glob("*.yml"))
    return found


def _unallowed_hits(path: Path) -> list[str]:
    rel = path.relative_to(ROOT).as_posix()
    budget = Counter(ALLOWED.get(rel, {}))
    hits: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not any(word in line for word in FORBIDDEN):
            continue
        text = line.strip()
        if budget[text] > 0:
            budget[text] -= 1
        else:
            hits.append(f"{rel}:{number}: {text}")
    return hits


def test_no_reference_to_the_dropped_tables_or_the_bridge_remains() -> None:
    hits = [hit for path in _files() for hit in _unallowed_hits(path)]
    assert hits == []


def test_allowed_entries_name_files_that_exist() -> None:
    assert [rel for rel in ALLOWED if not (ROOT / rel).is_file()] == []
