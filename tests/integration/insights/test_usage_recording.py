"""A model call inside a run writes one llm_usage row with the run's workflow."""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import LlmUsage
from src.db.repos.llm_usage import record
from src.engine.context import (
    reset_current_node_id,
    set_current_execution_id,
    set_current_node_id,
    set_current_sessionmaker,
)
from src.insights.usage_callback import UsageRecorder
from tests.integration.sqla_phase4a.conftest import Db, Member

pytestmark = pytest.mark.integration


async def test_call_inside_a_run_writes_a_row(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    workflow_id = await db.seed_workflow(member)
    execution_id = await db.seed_execution(workflow_id, member, status="running")
    model = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(
                    content="x",
                    usage_metadata={"input_tokens": 11, "output_tokens": 4, "total_tokens": 15},
                )
            ]
        )
    )
    model.callbacks = [UsageRecorder("anthropic", "claude-test")]
    set_current_execution_id(execution_id)
    set_current_sessionmaker(sessionmaker_)
    token = set_current_node_id("agent-1")
    try:
        await model.ainvoke("q")
    finally:
        reset_current_node_id(token)
        set_current_execution_id(None)
        set_current_sessionmaker(None)
    async with sessionmaker_() as s:
        rows = (
            (await s.execute(select(LlmUsage).where(LlmUsage.execution_id == execution_id)))
            .scalars()
            .all()
        )
    assert [
        (r.workflow_id, r.node_id, r.provider, r.model, r.input_tokens, r.output_tokens)
        for r in rows
    ] == [(workflow_id, "agent-1", "anthropic", "claude-test", 11, 4)]


_inserted_id: list[str] = []


async def test_leftover_usage_row_part_1_inserts(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    """Deliberately leaves a row behind; the autouse fixture must sweep it."""
    workflow_id = await db.seed_workflow(member)
    execution_id = await db.seed_execution(workflow_id, member, status="running")
    async with sessionmaker_() as s:
        await record(
            s,
            execution_id=execution_id,
            node_id="n",
            provider="p",
            model="m",
            input_tokens=1,
            output_tokens=1,
        )
        await s.commit()
        row = (
            await s.execute(select(LlmUsage.id).where(LlmUsage.execution_id == execution_id))
        ).scalar_one()
    _inserted_id.append(row)


async def test_leftover_usage_row_part_2_is_gone(
    sessionmaker_: async_sessionmaker[AsyncSession],
) -> None:
    """Runs after part 1 (file order): its row must not have survived the fixture."""
    assert _inserted_id, "part 1 did not run first"
    async with sessionmaker_() as s:
        remaining = (
            await s.execute(select(LlmUsage.id).where(LlmUsage.id == _inserted_id[0]))
        ).all()
    assert remaining == []
