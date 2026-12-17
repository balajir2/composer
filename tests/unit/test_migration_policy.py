"""Expand/contract policy for Alembic revisions (ADR-0045).

The release runs `alembic upgrade head` before the new revision takes traffic,
and the previous revision keeps serving on the new schema until the release
finishes, or for good if it rolls back (production is never downgraded). So an
`upgrade()` must not break code that is already deployed:

    release A  expand:   add tables/columns (nullable or with a default)
    release B  migrate:  new code writes and reads the new shape; backfill
    release C  contract: drop or rename what no deployed code uses any more

A revision that drops or renames tables or columns, or makes a column
NOT NULL, is a contract step. It must say so with a module-level constant

    CONTRACT_STEP = "<what is removed>; unused since <release / PR / ADR>"

so the reviewer checks that the release which stopped using it is already in
production. Never ship a contract step in the same release as the code change.
The same marker makes the release refuse any rollback to code older than the
revision (src/db/rollback_guard.py), so it is parsed by that module, and a
malformed marker fails here before it can reach a release.
"""

import ast
import re
from pathlib import Path

import pytest

from src.db.rollback_guard import MalformedContractStep, contract_step

VERSIONS = Path(__file__).resolve().parents[2] / "src/db/migrations/versions"
REVISIONS = sorted(p for p in VERSIONS.glob("*.py") if not p.name.startswith("_"))

# Revisions exempt from the check. Empty, and new revisions never get an entry:
# they declare CONTRACT_STEP instead. 0006 (written before the policy) declares
# it too, because the rollback guard relies on the marker.
REVIEWED_BEFORE_POLICY: set[str] = set()

_DESTRUCTIVE_OPS = {"drop_table", "drop_column", "drop_constraint", "rename_table"}
_DESTRUCTIVE_SQL = re.compile(
    r"\b(DROP\s+(TABLE|COLUMN|SCHEMA|TYPE)|RENAME\s+(TO|COLUMN)|SET\s+NOT\s+NULL|TRUNCATE)\b",
    re.IGNORECASE,
)


def _upgrade(tree: ast.Module) -> ast.FunctionDef | None:
    return next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upgrade"), None
    )


def _kw(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_false(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def destructive_operations(source: str) -> list[str]:
    """What in upgrade() could break the revision that is still serving."""
    tree = ast.parse(source)
    func = _upgrade(tree)
    if func is None:
        return []
    found: list[str] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr in _DESTRUCTIVE_OPS:
                found.append(f"op.{attr}")
            elif attr == "alter_column":
                if _kw(node, "new_column_name") is not None:
                    found.append("op.alter_column(new_column_name=...)")
                if _is_false(_kw(node, "nullable")):
                    found.append("op.alter_column(nullable=False)")
                if _kw(node, "type_") is not None:
                    found.append("op.alter_column(type_=...)")
            elif attr == "add_column":
                # A NOT NULL column with no default breaks inserts from the old code.
                for col in (a for a in node.args if isinstance(a, ast.Call)):
                    if _is_false(_kw(col, "nullable")) and _kw(col, "server_default") is None:
                        found.append("op.add_column(NOT NULL without server_default)")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            match = _DESTRUCTIVE_SQL.search(node.value)
            if match:
                found.append(f"SQL {match.group(0)!r}")
    return found


def declares_contract_step(source: str) -> bool:
    try:
        return contract_step(source) is not None
    except MalformedContractStep:
        return False


@pytest.mark.parametrize("path", REVISIONS, ids=lambda p: p.name)
def test_contract_markers_are_well_formed(path: Path) -> None:
    # A malformed marker would make every rollback across this revision fail closed.
    contract_step(path.read_text(encoding="utf-8"))


def test_0006_is_a_declared_contract_step() -> None:
    source = (VERSIONS / "0006_drop_legacy_tables.py").read_text(encoding="utf-8")
    assert destructive_operations(source)
    assert declares_contract_step(source)


@pytest.mark.parametrize("path", REVISIONS, ids=lambda p: p.name)
def test_destructive_revisions_are_declared_contract_steps(path: Path) -> None:
    if path.name in REVIEWED_BEFORE_POLICY:
        return
    source = path.read_text(encoding="utf-8")
    ops = destructive_operations(source)
    if ops:
        assert declares_contract_step(source), (
            f"{path.name} {ops} would break the revision still serving. Split it: expand now, "
            "contract in a later release, and declare CONTRACT_STEP (see this module's docstring)."
        )


def test_grandfathered_list_only_names_real_revisions() -> None:
    assert {p.name for p in REVISIONS} >= REVIEWED_BEFORE_POLICY


def test_detector_flags_contract_operations() -> None:
    src = """
def upgrade():
    op.drop_column("users", "legacy")
    op.alter_column("users", "name", new_column_name="full_name")
    op.alter_column("users", "email", nullable=False)
    op.alter_column("users", "age", type_=sa.Text())
    op.add_column("users", sa.Column("tier", sa.Text(), nullable=False))
    op.execute("ALTER TABLE users RENAME TO people")
"""
    found = destructive_operations(src)
    assert "op.drop_column" in found
    assert "op.alter_column(new_column_name=...)" in found
    assert "op.alter_column(nullable=False)" in found
    assert "op.alter_column(type_=...)" in found
    assert "op.add_column(NOT NULL without server_default)" in found
    assert any(f.startswith("SQL") for f in found)


def test_detector_allows_expand_operations() -> None:
    src = """
def upgrade():
    op.create_table("t", sa.Column("id", sa.Text(), nullable=False))
    op.add_column("users", sa.Column("tier", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("n", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix", "users", ["tier"])
    op.drop_index("old_ix")

def downgrade():
    op.drop_table("t")
"""
    assert destructive_operations(src) == []


def test_contract_marker_needs_a_reason() -> None:
    assert not declares_contract_step('CONTRACT_STEP = "yes"\n')
    assert declares_contract_step('CONTRACT_STEP = "drops users.legacy; unused since PR #90"\n')
