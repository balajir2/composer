"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""

import sqlalchemy as sa
from alembic import op
${imports if imports else ""}

revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}
branch_labels: str | tuple[str, ...] | None = ${repr(branch_labels)}
depends_on: str | tuple[str, ...] | None = ${repr(depends_on)}

# Classify this revision (ADR-0045; CI fails until you do). Uncomment exactly one:
#
#   EXPAND_ONLY = True
#       Only adds: tables, nullable columns or columns with a server default,
#       indexes. The release still serving keeps working on the new schema.
#
#   CONTRACT_STEP = "<what is removed or reshaped>; unused since <release / PR / ADR>"
#       Drops, renames, retypes or tightens something. Ship it only after no
#       running release uses the old shape. Rollbacks to code older than this
#       revision are then refused.


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
