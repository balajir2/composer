"""Token counts per LLM call made during a workflow run (counts only, never text)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.db.models.base import Base, created_at_column, id_column


class LlmUsage(Base):
    """One model response's token counts, attributed to a run, workflow and node."""

    __tablename__ = "llm_usage"
    __table_args__ = (
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0",
            name="llm_usage_tokens_nonnegative_check",
        ),
        Index("llm_usage_execution_id_idx", "execution_id"),
        Index("llm_usage_created_at_idx", "created_at"),
        Index("llm_usage_workflow_id_created_at_idx", "workflow_id", "created_at"),
    )

    id: Mapped[str] = id_column()
    execution_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "workflow_executions.id",
            name="llm_usage_execution_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    workflow_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "workflows.id",
            name="llm_usage_workflow_id_fkey",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    node_id: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = created_at_column()
