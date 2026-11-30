"""Add llm_usage (token counts per LLM call) and two run indexes for Insights.

llm_usage holds counts, provider and model only, never prompt or response text. Its rows
are NOT reconstructible (nothing else stores token counts), so downgrade refuses while any
row exists rather than destroy them: export the rows, `TRUNCATE llm_usage`, then downgrade.
workflow_executions gains (started_at) and (workflow_id, started_at) so Insights'
time-ranged aggregates use an index; llm_usage(execution_id) is indexed so ON DELETE CASCADE
from a run does not scan the table.

Locks: CREATE TABLE with its two foreign keys takes SHARE ROW EXCLUSIVE on workflows and
workflow_executions, and the index builds take SHARE on workflow_executions. All are held
until env.py's single transaction commits (CONCURRENTLY cannot run inside it), so writes to
both tables wait for the whole migration. A writer holding locks for more than the 5 s
lock_timeout fails the deploy; re-running the migration is safe.

Revision ID: 0007_llm_usage
Revises: 0006_drop_legacy_tables
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP

revision: str = "0007_llm_usage"
down_revision: str | None = "0006_drop_legacy_tables"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TABLE = "llm_usage"
EXECUTIONS = "workflow_executions"


def _bound_locks() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("SET LOCAL statement_timeout = '60s'")


def upgrade() -> None:
    _bound_locks()
    op.create_table(
        TABLE,
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("execution_id", sa.Text(), nullable=False),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("node_id", sa.Text()),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            TIMESTAMP(precision=3, timezone=False),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["workflow_executions.id"],
            name="llm_usage_execution_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name="llm_usage_workflow_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0",
            name="llm_usage_tokens_nonnegative_check",
        ),
    )
    op.create_index("llm_usage_execution_id_idx", TABLE, ["execution_id"])
    op.create_index("llm_usage_created_at_idx", TABLE, ["created_at"])
    op.create_index("llm_usage_workflow_id_created_at_idx", TABLE, ["workflow_id", "created_at"])
    op.create_index("workflow_executions_started_at_idx", EXECUTIONS, ["started_at"])
    op.create_index(
        "workflow_executions_workflow_id_started_at_idx", EXECUTIONS, ["workflow_id", "started_at"]
    )


def downgrade() -> None:
    _bound_locks()
    rows = op.get_bind().scalar(sa.text(f"SELECT count(*) FROM {TABLE}")) or 0
    if rows:
        raise RuntimeError(
            f"refusing to downgrade: {rows} llm_usage rows would be destroyed and cannot be "
            "rebuilt, since nothing else records token counts. To proceed deliberately, export "
            "llm_usage first, then run `TRUNCATE llm_usage`, and downgrade again."
        )
    op.drop_index("workflow_executions_workflow_id_started_at_idx", table_name=EXECUTIONS)
    op.drop_index("workflow_executions_started_at_idx", table_name=EXECUTIONS)
    op.drop_table(TABLE)
