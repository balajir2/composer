"""Speed (runs, steps, approval wait) and token aggregates."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import (
    Approval,
    ApprovalDecision,
    AttemptResult,
    AttemptTriggerKind,
    ExecutionAttempt,
    LlmUsage,
)
from src.insights import queries
from src.insights.models import Tokens
from src.insights.queries import build_insights, speed, tokens
from src.insights.scope import InsightsScope
from tests.integration.sqla_phase4a.conftest import Db, MakeUser, Member

pytestmark = pytest.mark.integration

T0 = datetime(2001, 6, 1, 12, 0, tzinfo=UTC)
SINCE, UNTIL = T0 - timedelta(days=1), T0 + timedelta(days=1)


def _mine(user: Member) -> InsightsScope:
    return InsightsScope(owner_id=user.id, viewer_id=user.id, viewer_is_admin=False)


async def _seed_approval_wait(
    sessionmaker_: async_sessionmaker[AsyncSession], execution_id: str, approver: Member
) -> None:
    """A run paused when its first attempt ended (10 min), approved at 30 min: a 20 min wait."""
    async with sessionmaker_() as s:
        approval = Approval(
            execution_id=execution_id,
            node_id="a",
            approver_user_id=approver.id,
            decision=ApprovalDecision.APPROVED,
            created_at=T0 + timedelta(minutes=30),
        )
        s.add(approval)
        await s.flush()
        s.add(
            ExecutionAttempt(
                execution_id=execution_id,
                ordinal=1,
                started_at=T0,
                ended_at=T0 + timedelta(minutes=10),
                result=AttemptResult.PAUSED,
                lease_owner="w",
                lease_expires_at=T0 + timedelta(hours=1),
                trigger_kind=AttemptTriggerKind.RUN,
            )
        )
        s.add(
            ExecutionAttempt(
                execution_id=execution_id,
                ordinal=2,
                started_at=T0 + timedelta(minutes=30),
                ended_at=T0 + timedelta(minutes=31),
                result=AttemptResult.COMPLETED,
                lease_owner="w",
                lease_expires_at=T0 + timedelta(hours=1),
                trigger_kind=AttemptTriggerKind.RESUME,
                approval_id=approval.id,
            )
        )
        await s.commit()


async def _seed_usage(
    sessionmaker_: async_sessionmaker[AsyncSession],
    execution_id: str,
    workflow_id: str,
    counts: tuple[tuple[int, int], ...] = ((10, 2), (5, 1)),
) -> None:
    async with sessionmaker_() as s:
        for inp, out in counts:
            s.add(
                LlmUsage(
                    execution_id=execution_id,
                    workflow_id=workflow_id,
                    node_id="n",
                    provider="openai",
                    model="gpt",
                    input_tokens=inp,
                    output_tokens=out,
                    created_at=T0,
                )
            )
        await s.commit()


async def test_step_speed_uses_duration_ms_and_node_labels(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    nodes = [
        {"id": "s", "type": "start", "position": {"x": 0, "y": 0}, "data": {}},
        {
            "id": "slow",
            "type": "agent",
            "position": {"x": 0, "y": 0},
            "data": {"nodeName": "Summarise"},
        },
        {"id": "e", "type": "end", "position": {"x": 0, "y": 0}, "data": {}},
    ]
    wf = await db.seed_workflow(member, nodes=nodes, edges=[])
    for ms in (1000, 3000):
        await db.seed_execution(
            wf,
            member,
            status="completed",
            started_at=T0,
            completed_at=T0 + timedelta(seconds=5),
            node_results={
                "slow": {"durationMs": ms},
                "s": {"durationMs": 1},
                "junk": "not-an-object",
            },
        )
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    top = sp.slowest_steps[0]
    assert (top.node_id, top.node_label, top.runs, top.median_ms, top.max_ms) == (
        "slow",
        "Summarise",
        2,
        2000.0,
        3000.0,
    )
    assert sp.workflows[0].runs == 2
    assert sp.workflows[0].median_seconds == pytest.approx(5.0)


async def test_approval_wait_is_decision_minus_pause(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    ex = await db.seed_execution(
        wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(hours=1)
    )
    await _seed_approval_wait(sessionmaker_, ex, member)
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    assert sp.approval_wait.decisions == 1
    assert sp.approval_wait.median_seconds == pytest.approx(20 * 60)


async def test_tokens_by_day_and_workflow(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    ex = await db.seed_execution(wf, member, status="completed", started_at=T0, completed_at=T0)
    await _seed_usage(sessionmaker_, ex, wf)
    async with sessionmaker_() as s:
        tk = await tokens(s, _mine(member), SINCE, UNTIL)
        whole = await build_insights(
            s, _mine(member), since=SINCE, until=UNTIL, range_key="7d", generated_at=T0
        )
    assert [(d.model, d.input_tokens, d.output_tokens) for d in tk.by_day] == [("gpt", 15, 3)]
    assert [(w.model, w.calls, w.input_tokens) for w in tk.by_workflow] == [("gpt", 2, 15)]
    assert whole.scope == "mine" and whole.headline.input_tokens == 15


async def test_member_never_sees_another_members_speed_or_tokens(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(other)
    ex = await db.seed_execution(
        wf,
        other,
        status="completed",
        started_at=T0,
        completed_at=T0 + timedelta(hours=1),
        node_results={"n": {"durationMs": 500}},
    )
    await _seed_approval_wait(sessionmaker_, ex, other)
    await _seed_usage(sessionmaker_, ex, wf)
    owner_scope = InsightsScope(owner_id=other.id, viewer_id=other.id, viewer_is_admin=False)
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
        tk = await tokens(s, _mine(member), SINCE, UNTIL)
        theirs = await speed(s, owner_scope, SINCE, UNTIL)
    assert sp.workflows == [] and sp.slowest_steps == []
    assert (sp.approval_wait.decisions, sp.approval_wait.median_seconds) == (0, None)
    assert tk.by_day == [] and tk.by_workflow == []
    # Control: the data is real and visible to its owner.
    assert theirs.workflows and theirs.slowest_steps and theirs.approval_wait.decisions == 1


async def test_ties_are_ordered_deterministically(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf_a = await db.seed_workflow(member, name="A")
    wf_b = await db.seed_workflow(member, name="B")
    done = timedelta(seconds=4)
    ex_a = await db.seed_execution(
        wf_a,
        member,
        started_at=T0,
        completed_at=T0 + done,
        node_results={"y": {"durationMs": 7}, "x": {"durationMs": 7}},
    )
    ex_b = await db.seed_execution(
        wf_b,
        member,
        started_at=T0,
        completed_at=T0 + done,
        node_results={"x": {"durationMs": 7}},
    )
    await _seed_usage(sessionmaker_, ex_a, wf_a, ((1, 1),))
    await _seed_usage(sessionmaker_, ex_b, wf_b, ((1, 1),))
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
        tk = await tokens(s, _mine(member), SINCE, UNTIL)
    assert [w.workflow.id for w in sp.workflows] == sorted([wf_a, wf_b])
    assert [(x.workflow.id, x.node_id) for x in sp.slowest_steps] == sorted(
        [(wf_a, "x"), (wf_a, "y"), (wf_b, "x")]
    )
    assert [w.workflow.id for w in tk.by_workflow] == sorted([wf_a, wf_b])


async def test_slowest_steps_sample_only_the_most_recent_runs(
    db: Db,
    member: Member,
    sessionmaker_: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(queries, "_STEP_SAMPLE_RUNS", 2)
    wf = await db.seed_workflow(member)
    for hours, node, ms in ((0, "oldest", 9000), (1, "mid", 20), (2, "newest", 10)):
        await db.seed_execution(
            wf,
            member,
            started_at=T0 + timedelta(hours=hours),
            completed_at=T0 + timedelta(hours=hours, seconds=1),
            node_results={node: {"durationMs": ms}},
        )
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    assert [x.node_id for x in sp.slowest_steps] == ["mid", "newest"]


async def test_non_numeric_or_giant_duration_values_are_ignored(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    await db.seed_execution(
        wf,
        member,
        started_at=T0,
        completed_at=T0 + timedelta(seconds=1),
        node_results={
            "huge": {"durationMs": "9" * 20},
            "text": {"durationMs": "fast"},
            "ok": {"durationMs": 12},
        },
    )
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    assert [x.node_id for x in sp.slowest_steps] == ["ok"]


async def test_two_approvals_in_one_run_are_two_waits(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    ex = await db.seed_execution(
        wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(hours=3)
    )
    m = timedelta(minutes=1)
    async with sessionmaker_() as s:
        a1 = Approval(
            execution_id=ex,
            node_id="a1",
            approver_user_id=member.id,
            decision=ApprovalDecision.APPROVED,
            created_at=T0 + 30 * m,
        )
        a2 = Approval(
            execution_id=ex,
            node_id="a2",
            approver_user_id=member.id,
            decision=ApprovalDecision.APPROVED,
            created_at=T0 + 100 * m,
        )
        s.add_all([a1, a2])
        await s.flush()
        plan = (
            (1, 0, 10, AttemptResult.PAUSED, AttemptTriggerKind.RUN, None),
            (2, 30, 50, AttemptResult.PAUSED, AttemptTriggerKind.RESUME, a1.id),
            (3, 100, 101, AttemptResult.COMPLETED, AttemptTriggerKind.RESUME, a2.id),
        )
        for ordinal, start, end, result, kind, approval_id in plan:
            s.add(
                ExecutionAttempt(
                    execution_id=ex,
                    ordinal=ordinal,
                    started_at=T0 + start * m,
                    ended_at=T0 + end * m,
                    result=result,
                    lease_owner="w",
                    lease_expires_at=T0 + timedelta(hours=5),
                    trigger_kind=kind,
                    approval_id=approval_id,
                )
            )
        await s.commit()
    async with sessionmaker_() as s:
        sp = await speed(s, _mine(member), SINCE, UNTIL)
    assert sp.approval_wait.decisions == 2
    assert sp.approval_wait.median_seconds == pytest.approx(2100)
    assert sp.approval_wait.max_seconds == pytest.approx(3000)


async def test_build_insights_runs_every_query_under_a_statement_timeout(
    member: Member,
    sessionmaker_: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    real_tokens = queries.tokens

    async def spy(
        session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
    ) -> Tokens:
        seen.append(str(await session.scalar(text("SHOW statement_timeout"))))
        return await real_tokens(session, scope, since, until)

    monkeypatch.setattr(queries, "tokens", spy)
    async with sessionmaker_() as s:
        await build_insights(
            s, _mine(member), since=SINCE, until=UNTIL, range_key="7d", generated_at=T0
        )
    assert seen == ["10s"]


async def test_admin_everything_scope_reports_all(
    member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    scope = InsightsScope(owner_id=None, viewer_id=member.id, viewer_is_admin=True)
    async with sessionmaker_() as s:
        whole = await build_insights(
            s, scope, since=SINCE, until=UNTIL, range_key="30d", generated_at=T0
        )
    assert whole.scope == "all" and whole.range == "30d"
