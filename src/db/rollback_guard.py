"""Refuse a rollback that would cross a contract migration (ADR-0045).

A manual rollback deploys an older commit onto a database that newer code has
already migrated. That is safe only while every revision applied after the
older commit's head is expand-only: older code keeps working on a schema that
only gained tables and columns. A revision that declares ``CONTRACT_STEP``
removed or reshaped something, and older code may still need it, so the
rollback is refused. There is no override: recover by rolling forward, or by
point-in-time restore (docs/operations/disaster-recovery.md).

The history comes from ``main`` as verified, which holds every revision ever
released; the target commit's scripts give only its own head. Anything the
guard cannot prove linear and complete (several heads, merges, branch points,
duplicate or missing revisions, a target that is not an ancestor of the
database revision, an unreadable or malformed marker) refuses.

Every revision after 0008 classifies itself with exactly one of
``EXPAND_ONLY = True`` or ``CONTRACT_STEP = "..."`` (Q12), so "expand-only" is
never inferred from a missing marker: an unclassified revision in between also
refuses. 0001-0008 predate the rule (``GRANDFATHERED_REVISIONS``).
"""

import ast
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from alembic.script import Script, ScriptDirectory

MIN_DESCRIPTION = 20

# Written before every revision had to classify itself (Q12, ADR-0045). They may
# omit both markers; 0006 declares CONTRACT_STEP. Every later revision must
# declare exactly one of EXPAND_ONLY = True or CONTRACT_STEP. Never add to this.
GRANDFATHERED_REVISIONS = frozenset(
    {
        "0001_baseline",
        "0002_idempotency_per_user",
        "0003_assignment_user_fks",
        "0004_langgraph_saver_tables",
        "0005_execution_attempts",
        "0006_drop_legacy_tables",
        "0007_llm_usage",
        "0008_drop_workflow_id_idx",
    }
)
_MAX_REPORTED = 200
_UNSAFE = re.compile(r"[^\x20-\x7e]+")
# Revision ids are echoed in refusals; anything else is refused, not printed.
_REVISION_ID = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class RollbackRefused(Exception):
    """The rollback must not deploy; the message says why (safe to print in CI logs)."""


class MalformedContractStep(ValueError):
    """A revision mentions CONTRACT_STEP in a form the guard cannot trust."""


@dataclass(frozen=True)
class Blocker:
    revision: str
    description: str


def sanitize(text: str) -> str:
    """One printable line, no GitHub workflow-command syntax, bounded length."""
    flat = " ".join(_UNSAFE.sub(" ", text).split()).replace("%", "%25")
    while "::" in flat:
        flat = flat.replace("::", ": :")
    return flat if len(flat) <= _MAX_REPORTED else flat[: _MAX_REPORTED - 3] + "..."


def _parse(source: str) -> ast.Module:
    try:
        return ast.parse(source)
    except SyntaxError as exc:
        raise MalformedContractStep(f"the revision does not parse: {exc.msg}") from exc


def _marker(tree: ast.Module, name: str) -> ast.expr | None:
    """The value bound to ``name`` by its one module-level ``name = <expr>``, or None if unbound.

    Any other way of binding the name, anywhere in the module (a second
    assignment, augmented or annotated assignment, ``del``, import, star import,
    function or class name, match capture, attribute or ``globals()``-style
    string reference) is malformed.
    """
    module_level: list[ast.expr] = [
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == name
    ]
    bindings = sum(
        1
        for node in ast.walk(tree)
        if (isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load))
        or (isinstance(node, ast.alias) and (node.asname or node.name) in (name, "*"))
        or (isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name == name)
        or (isinstance(node, ast.MatchMapping) and node.rest == name)
        or (
            isinstance(node, ast.Attribute)
            and node.attr == name
            and not isinstance(node.ctx, ast.Load)
        )
        or (isinstance(node, ast.Constant) and node.value == name)
        or (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.name == name
        )
    )
    if bindings == 0:
        return None
    if bindings != 1 or len(module_level) != 1:
        raise MalformedContractStep(
            f"{name} must be bound exactly once, at module level, to a literal"
        )
    return module_level[0]


def contract_step(source: str) -> str | None:
    """The revision's CONTRACT_STEP description, or None when it declares none.

    Valid: exactly one module-level ``CONTRACT_STEP = "<at least 20 characters>"``.
    """
    value = _marker(_parse(source), "CONTRACT_STEP")
    if value is None:
        return None
    if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
        raise MalformedContractStep("CONTRACT_STEP must be a string literal")
    description = value.value.strip()
    if len(description) < MIN_DESCRIPTION:
        raise MalformedContractStep(
            f"CONTRACT_STEP must describe what is removed (at least {MIN_DESCRIPTION} characters)"
        )
    return description


def expand_only(source: str) -> bool:
    """True when the revision declares exactly ``EXPAND_ONLY = True`` at module level."""
    value = _marker(_parse(source), "EXPAND_ONLY")
    if value is None:
        return False
    if not (isinstance(value, ast.Constant) and value.value is True):
        raise MalformedContractStep("EXPAND_ONLY must be the literal True")
    return True


@dataclass(frozen=True)
class Classification:
    kind: Literal["expand", "contract", "unclassified"]
    description: str | None = None


def classify(source: str) -> Classification:
    """expand (EXPAND_ONLY = True), contract (CONTRACT_STEP), or unclassified (neither).

    Declaring both is malformed.
    """
    description = contract_step(source)
    expand = expand_only(source)
    if expand and description is not None:
        raise MalformedContractStep("a revision declares EXPAND_ONLY or CONTRACT_STEP, not both")
    if description is not None:
        return Classification("contract", description)
    return Classification("expand") if expand else Classification("unclassified")


def _revisions(script: ScriptDirectory, label: str) -> dict[str, Script]:
    """Every revision, loaded with Alembic's warnings (duplicates, missing parents) as errors."""
    try:
        with warnings.catch_warnings():
            # Alembic reports duplicate revisions and missing parents as UserWarning.
            # Other categories (deprecations from libraries) do not block a rollback.
            warnings.simplefilter("error", UserWarning)
            revisions = {rev.revision: rev for rev in script.walk_revisions()}
            heads = tuple(script.get_heads())
    except Exception as exc:  # any failure to read the history refuses
        raise RollbackRefused(
            f"{label} revision history is malformed: {sanitize(str(exc))}"
        ) from exc
    if len(heads) != 1:
        raise RollbackRefused(f"{label} revision history has {len(heads)} heads; it must be linear")
    odd = sorted(r for r in revisions if not _REVISION_ID.fullmatch(r))
    if odd:
        raise RollbackRefused(
            f"{label} revision history has {len(odd)} revision id(s) that are not [A-Za-z0-9_]"
        )
    return revisions


def _parent(rev: Script, label: str) -> str | None:
    down = rev.down_revision
    if down is None or isinstance(down, str):
        if rev.is_branch_point:
            raise RollbackRefused(f"{label} revision {rev.revision} is a branch point")
        if rev.dependencies:
            raise RollbackRefused(
                f"{label} revision {rev.revision} has depends_on; history is ambiguous"
            )
        return down
    raise RollbackRefused(f"{label} revision {rev.revision} is a merge; history is ambiguous")


def _chain(revisions: dict[str, Script], start: str, label: str) -> list[str]:
    """From start down to the base, newest first, refusing anything non-linear."""
    chain: list[str] = []
    current: str | None = start
    while current is not None:
        if current in chain:
            raise RollbackRefused(f"{label} revision history has a cycle at {current}")
        rev = revisions.get(current)
        if rev is None:
            raise RollbackRefused(f"{label} revision {current} is missing from the history")
        chain.append(current)
        current = _parent(rev, label)
    return chain


def check_rollback(
    history: ScriptDirectory, target: ScriptDirectory, db_heads: tuple[str, ...]
) -> str:
    """The database revision, when rolling back to ``target`` crosses no contract step.

    ``history`` is main's script directory; ``target`` the rollback commit's.
    Raises RollbackRefused otherwise, before anything is deployed.
    """
    if any(not _REVISION_ID.fullmatch(h) for h in db_heads):
        raise RollbackRefused(
            "the database's alembic_version holds a revision id that is not [A-Za-z0-9_]"
        )
    if len(db_heads) != 1:
        raise RollbackRefused(
            f"the database is at {sorted(db_heads) or 'no revision'}; expected one revision"
        )
    db_revision = db_heads[0]
    main_revisions = _revisions(history, "main's")
    target_revisions = _revisions(target, "the target commit's")
    (target_head,) = tuple(target.get_heads())

    if db_revision not in main_revisions:
        raise RollbackRefused(f"the database revision {db_revision} is not in main's history")
    if target_head not in main_revisions:
        raise RollbackRefused(f"the target commit's head {target_head} is not in main's history")

    # The target's history must be exactly main's below the target head.
    target_chain = _chain(target_revisions, target_head, "the target commit's")
    if target_chain != _chain(main_revisions, target_head, "main's"):
        raise RollbackRefused(
            f"the target commit's history below {target_head} differs from main's"
        )

    applied = _chain(main_revisions, db_revision, "main's")
    if target_head not in applied:
        raise RollbackRefused(
            f"the target commit's head {target_head} is not an ancestor of the database revision {db_revision}"
        )
    between = list(reversed(applied[: applied.index(target_head)]))  # oldest first

    blockers: list[Blocker] = []
    for revision in between:
        path = Path(main_revisions[revision].path)
        try:
            found = classify(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, MalformedContractStep) as exc:
            raise RollbackRefused(
                f"revision {revision} cannot be checked: {sanitize(str(exc))}"
            ) from exc
        if found.kind == "contract":
            blockers.append(Blocker(revision, sanitize(found.description or "")))
        elif found.kind == "unclassified" and revision not in GRANDFATHERED_REVISIONS:
            raise RollbackRefused(
                f"revision {revision} declares neither EXPAND_ONLY = True nor CONTRACT_STEP, "
                "so it cannot be shown safe to roll back across"
            )
    if blockers:
        listed = "; ".join(f"{b.revision} (CONTRACT_STEP: {b.description})" for b in blockers)
        raise RollbackRefused(
            f"rolling back to {target_head} would cross contract migration(s) applied after it: {listed}. "
            "Older code may need what they removed. Roll forward instead, or restore from a backup."
        )
    return db_revision
