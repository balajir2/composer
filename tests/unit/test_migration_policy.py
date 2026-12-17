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

Every revision after 0008 must classify itself with exactly one of

    EXPAND_ONLY = True
    CONTRACT_STEP = "<what is removed>; unused since <release / PR / ADR>"

(Q12). A missing marker fails here, so "expand-only" is always a reviewed
claim, never an inference; the detector below still refuses EXPAND_ONLY on a
revision that drops or reshapes something.
The same marker makes the release refuse any rollback to code older than the
revision (src/db/rollback_guard.py), so it is parsed by that module, and a
malformed marker fails here before it can reach a release.
"""

import ast
import re
from pathlib import Path

import pytest

from src.db.rollback_guard import (
    GRANDFATHERED_REVISIONS,
    MalformedContractStep,
    classify,
    contract_step,
)

VERSIONS = Path(__file__).resolve().parents[2] / "src/db/migrations/versions"
REVISIONS = sorted(p for p in VERSIONS.glob("*.py") if not p.name.startswith("_"))

# Revisions exempt from the check. Empty, and new revisions never get an entry:
# they declare CONTRACT_STEP instead. 0006 (written before the policy) declares
# it too, because the rollback guard relies on the marker.
REVIEWED_BEFORE_POLICY: set[str] = set()

_DESTRUCTIVE_OPS = {"drop_table", "drop_column", "drop_constraint", "rename_table"}
_DESTRUCTIVE_SQL = re.compile(
    r"\b(DROP\s+(TABLE|COLUMN|SCHEMA|TYPE|CONSTRAINT|VIEW|MATERIALIZED\s+VIEW|FUNCTION|SEQUENCE)"
    r"|RENAME\s+(TO|COLUMN|CONSTRAINT)|SET\s+NOT\s+NULL|TRUNCATE"
    r"|ALTER\s+COLUMN\s+\S+\s+(SET\s+DATA\s+)?TYPE)\b",
    re.IGNORECASE,
)


def _docstrings(tree: ast.Module) -> set[int]:
    """ids of module, function and class docstring nodes: prose, not SQL."""
    owners: list[ast.AST] = [tree]
    owners += [
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    found: set[int] = set()
    for owner in owners:
        body = getattr(owner, "body", [])
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            found.add(id(body[0].value))
    return found


def _upgrade_side(tree: ast.Module) -> list[ast.AST]:
    """Everything except downgrade(): helpers upgrade() calls and module-level SQL count too."""
    skip: set[int] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "downgrade":
            skip |= {id(n) for n in ast.walk(node)}
    skip |= _docstrings(tree)
    return [n for n in ast.walk(tree) if id(n) not in skip]


def _kw(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_false(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def destructive_operations(source: str) -> list[str]:
    """What on the upgrade side could break the revision that is still serving.

    Index drops are not flagged (0008 dropped a plain index). Dropping a UNIQUE
    index that old code relies on (ON CONFLICT) is a contract step: mark it.
    """
    found: list[str] = []
    for node in _upgrade_side(ast.parse(source)):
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


def _revision_id(path: Path) -> str:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if (
            isinstance(target, ast.Name)
            and target.id == "revision"
            and isinstance(value, ast.Constant)
            and isinstance(value.value, str)
        ):
            return value.value
    raise AssertionError(f"{path.name} has no literal revision id")


@pytest.mark.parametrize("path", REVISIONS, ids=lambda p: p.name)
def test_every_revision_after_0008_classifies_itself(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    found = classify(source)  # malformed, or both markers: raises
    if _revision_id(path) in GRANDFATHERED_REVISIONS:
        return
    assert found.kind != "unclassified", (
        f"{path.name} must declare exactly one of EXPAND_ONLY = True or "
        'CONTRACT_STEP = "<what is removed>; unused since <release>" (ADR-0045, Q12).'
    )
    if found.kind == "expand":
        assert not destructive_operations(source), (
            f"{path.name} declares EXPAND_ONLY but {destructive_operations(source)}; "
            "that is a contract step: declare CONTRACT_STEP instead."
        )


def test_policy_refuses_unclassified_and_contradictory_revisions(tmp_path: Path) -> None:
    def check(body: str) -> None:
        path = tmp_path / "0009_x.py"
        path.write_text(
            f"revision = '0009_x'\n{body}\ndef upgrade():\n    op.drop_column('t', 'c')\n",
            encoding="utf-8",
        )
        test_every_revision_after_0008_classifies_itself(path)

    with pytest.raises(AssertionError, match="must declare exactly one"):
        check("")
    with pytest.raises(AssertionError, match="declares EXPAND_ONLY but"):
        check("EXPAND_ONLY = True")
    with pytest.raises(MalformedContractStep):
        check('EXPAND_ONLY = True\nCONTRACT_STEP = "drops t.c; unused since PR #90"')
    check('CONTRACT_STEP = "drops t.c; unused since PR #90"')


def test_the_revision_template_asks_for_a_classification() -> None:
    template = (VERSIONS.parent / "script.py.mako").read_text(encoding="utf-8")
    assert "EXPAND_ONLY = True" in template
    assert "CONTRACT_STEP" in template
    # It must not pre-fill a marker: an unclassified new revision fails CI until decided.
    assert not [
        line for line in template.splitlines() if line.startswith(("EXPAND_ONLY", "CONTRACT_STEP"))
    ]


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


@pytest.mark.parametrize(
    "sql",
    [
        "ALTER TABLE t DROP CONSTRAINT t_fk",
        "ALTER TABLE t ALTER COLUMN c TYPE bigint",
        "ALTER TABLE t ALTER COLUMN c SET DATA TYPE bigint",
        "DROP VIEW v",
        "DROP MATERIALIZED VIEW v",
        "DROP FUNCTION f()",
        "DROP SEQUENCE s",
        "ALTER TABLE t RENAME CONSTRAINT a TO b",
    ],
)
def test_detector_flags_raw_contract_sql(sql: str) -> None:
    assert destructive_operations(f"def upgrade():\n    op.execute({sql!r})\n")


def test_detector_looks_into_helpers_and_module_constants() -> None:
    helper = "def _drop():\n    op.drop_table('t')\n\ndef upgrade():\n    _drop()\n"
    constant = "SQL = 'DROP TABLE t'\n\ndef upgrade():\n    op.execute(SQL)\n"
    assert "op.drop_table" in destructive_operations(helper)
    assert destructive_operations(constant)


def test_detector_ignores_downgrade_and_docstrings() -> None:
    src = (
        '"""Notes: DROP TABLE happens only in downgrade."""\n'
        "def upgrade():\n"
        '    """Adds t; DROP TABLE is the downgrade."""\n'
        "    op.create_table('t')\n\n"
        "def downgrade():\n    op.drop_table('t')\n"
    )
    assert destructive_operations(src) == []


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
