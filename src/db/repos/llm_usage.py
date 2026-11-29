"""Write token counts; workflow_id is copied from the run in the same statement."""

from typing import Any, cast

from sqlalchemy import CursorResult, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.ids import new_id

_INSERT = text(
    "INSERT INTO llm_usage "
    "(id, execution_id, workflow_id, node_id, provider, model, input_tokens, output_tokens) "
    "SELECT :id, e.id, e.workflow_id, :node_id, :provider, :model, :input_tokens, :output_tokens "
    "FROM workflow_executions e WHERE e.id = :execution_id"
)


async def record(
    session: AsyncSession,
    *,
    execution_id: str,
    node_id: str | None,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> bool:
    """Insert one row; False when the run no longer exists (nothing written)."""
    result = await session.execute(
        _INSERT,
        {
            "id": new_id(),
            "execution_id": execution_id,
            "node_id": node_id,
            "provider": provider,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        },
    )
    return cast("CursorResult[Any]", result).rowcount == 1
