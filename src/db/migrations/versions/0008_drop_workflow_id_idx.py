"""Drop workflow_executions_workflow_id_idx, made redundant by 0007's composite index.

0007 added (workflow_id, started_at) on workflow_executions. Its leading column serves every
lookup the single-column (workflow_id) index served: equality on workflow_id, the ON DELETE
CASCADE scan from workflows, and the workflow-scoped run list. EXPLAIN on a seeded table with
the old index dropped showed the planner using the composite index (or the idempotency unique
index, which also leads with workflow_id). Dropping it removes one index of write
amplification from every insert and status update on a hot table.

Locks: DROP INDEX takes ACCESS EXCLUSIVE on workflow_executions until env.py's single
transaction commits (CONCURRENTLY cannot run inside it), but it is instant. A writer holding
a conflicting lock for more than the 5 s lock_timeout fails the deploy; re-running is safe.
The downgrade rebuilds the index with a plain CREATE INDEX (a SHARE lock for the build), so
it is the slower direction; it loses no data.

Revision ID: 0008_drop_workflow_id_idx
Revises: 0007_llm_usage
"""

from alembic import op

revision: str = "0008_drop_workflow_id_idx"
down_revision: str | None = "0007_llm_usage"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TABLE = "workflow_executions"
INDEX = "workflow_executions_workflow_id_idx"


def _bound_locks() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("SET LOCAL statement_timeout = '60s'")


def upgrade() -> None:
    _bound_locks()
    op.drop_index(INDEX, table_name=TABLE, if_exists=True)


def downgrade() -> None:
    _bound_locks()
    op.create_index(INDEX, TABLE, ["workflow_id"], if_not_exists=True)
