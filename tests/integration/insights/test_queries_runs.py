"""Run aggregates: counts, success rate, daily buckets, failures and the viewable rule.

Every test scopes to a fresh user's workflows (OwnedBy) and a window in 2001, so rows
other integration tests leave behind can never be counted.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.api.execution_observability import failure_guidance
from src.db.repos.llm_usage import record
from src.insights.queries import _days, failures, headline, volume_by_day  # pyright: ignore[reportPrivateUsage]
from src.insights.scope import InsightsScope
from tests.integration.sqla_phase4a.conftest import Db, MakeUser, Member

pytestmark = pytest.mark.integration

T0 = datetime(2001, 3, 10, 9, 0, tzinfo=UTC)
SINCE, UNTIL = T0 - timedelta(days=2), T0 + timedelta(days=2)


def _mine(user: Member) -> InsightsScope:
    return InsightsScope(owner_id=user.id, viewer_id=user.id, viewer_is_admin=False)


async def test_empty_range_is_zeros_and_null_rate(
    member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
        days = await volume_by_day(s, _mine(member), SINCE, UNTIL)
    assert (h.runs, h.success_rate, h.median_run_seconds, h.input_tokens) == (0, None, None, 0)
    assert len(days) == 5 and all(d.completed == d.failed == 0 for d in days)


async def test_headline_and_volume_count_only_finished_runs_in_rate(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    await db.seed_execution(
        wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(seconds=10)
    )
    await db.seed_execution(
        wf, member, status="completed", started_at=T0, completed_at=T0 + timedelta(seconds=30)
    )
    await db.seed_execution(
        wf,
        member,
        status="failed",
        started_at=T0 + timedelta(days=1),
        completed_at=T0 + timedelta(days=1, seconds=20),
        failure_code="execution_error",
    )
    await db.seed_execution(wf, member, status="waiting_approval", started_at=T0)
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
        days = await volume_by_day(s, _mine(member), SINCE, UNTIL)
    assert (h.runs, h.completed, h.failed) == (4, 2, 1)
    assert h.success_rate == pytest.approx(2 / 3)
    assert h.median_run_seconds == pytest.approx(20.0)
    by_day = {d.day.isoformat(): d for d in days}
    assert (by_day["2001-03-10"].completed, by_day["2001-03-10"].waiting) == (2, 1)
    assert by_day["2001-03-11"].failed == 1


async def test_designer_sees_others_runs_on_own_workflow_only_as_counts(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    runner = await make_user()
    wf = await db.seed_workflow(member)
    await db.seed_execution(
        wf,
        runner,
        status="failed",
        started_at=T0,
        completed_at=T0,
        failure_code="execution_error",
        error="secret input text",
    )
    mine = await db.seed_execution(
        wf,
        member,
        status="failed",
        started_at=T0,
        completed_at=T0 + timedelta(seconds=1),
        failure_code="lease_expired",
        error="my error",
    )
    async with sessionmaker_() as s:
        f = await failures(s, _mine(member), SINCE, UNTIL)
    assert {row.failure_code: row.count for row in f.by_code} == {
        "execution_error": 1,
        "lease_expired": 1,
    }
    assert all(row.guidance for row in f.by_code)
    recent = {r.failure_code: r for r in f.recent}
    assert recent["lease_expired"].viewable and recent["lease_expired"].execution_id == mine
    assert recent["lease_expired"].error == "my error"
    other = recent["execution_error"]
    assert (other.viewable, other.execution_id, other.error) == (False, None, None)


async def test_member_never_sees_another_members_workflow(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(other)
    await db.seed_execution(wf, other, status="completed", started_at=T0, completed_at=T0)
    failed = await db.seed_execution(
        wf,
        other,
        status="failed",
        started_at=T0,
        completed_at=T0,
        failure_code="execution_error",
        error="other secret",
    )
    await db.seed_execution(wf, other, status="canceled", started_at=T0, completed_at=T0)
    async with sessionmaker_() as s:
        assert await record(
            s,
            execution_id=failed,
            node_id=None,
            provider="anthropic",
            model="m",
            input_tokens=7,
            output_tokens=3,
        )
        await s.commit()
    now = datetime.now(UTC)
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
        tokens = await headline(s, _mine(member), now - timedelta(days=1), now + timedelta(days=1))
        days = await volume_by_day(s, _mine(member), SINCE, UNTIL)
        f = await failures(s, _mine(member), SINCE, UNTIL)
    assert h.runs == 0
    assert (tokens.input_tokens, tokens.output_tokens) == (0, 0)
    assert all(
        d.completed == d.failed == d.waiting == d.in_progress == d.canceled == 0 for d in days
    )
    assert f.by_code == [] and f.recent == []


async def test_admin_everything_scope_counts_all_owners(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    other = await make_user()
    for owner in (member, other):
        wf = await db.seed_workflow(owner)
        await db.seed_execution(
            wf,
            owner,
            status="completed",
            started_at=T0 - timedelta(days=400),
            completed_at=T0 - timedelta(days=400),
        )
    window = (T0 - timedelta(days=401), T0 - timedelta(days=399))
    scope = InsightsScope(owner_id=None, viewer_id=member.id, viewer_is_admin=True)
    async with sessionmaker_() as s:
        h = await headline(s, scope, *window)
        mine = await headline(s, _mine(member), *window)
    assert h.runs == 2
    assert mine.runs == 1


async def test_canceled_runs_count_but_not_in_success_rate(
    db: Db, member: Member, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    await db.seed_execution(wf, member, status="completed", started_at=T0, completed_at=T0)
    await db.seed_execution(wf, member, status="failed", started_at=T0, completed_at=T0)
    await db.seed_execution(wf, member, status="canceled", started_at=T0, completed_at=T0)
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
        days = await volume_by_day(s, _mine(member), SINCE, UNTIL)
    assert (h.runs, h.completed, h.failed) == (3, 1, 1)
    assert h.success_rate == pytest.approx(0.5)
    assert {d.day.isoformat(): d.canceled for d in days}["2001-03-10"] == 1


async def test_null_failure_code_groups_with_generic_guidance_and_hidden_run_keeps_context(
    db: Db, member: Member, make_user: MakeUser, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    runner = await make_user()
    wf = await db.seed_workflow(member, name="Hidden WF")
    await db.seed_execution(wf, runner, status="failed", started_at=T0, completed_at=T0, error="x")
    async with sessionmaker_() as s:
        f = await failures(s, _mine(member), SINCE, UNTIL)
    assert [(r.failure_code, r.count) for r in f.by_code] == [(None, 1)]
    assert f.by_code[0].guidance == failure_guidance(None)
    r = f.recent[0]
    assert (r.viewable, r.execution_id, r.error) == (False, None, None)
    assert r.workflow.name == "Hidden WF" and r.failed_at == T0


async def test_days_excludes_an_until_exactly_at_midnight() -> None:
    since = datetime(2001, 3, 10, 0, 0, tzinfo=UTC)
    until = datetime(2001, 3, 12, 0, 0, tzinfo=UTC)
    assert [d.isoformat() for d in _days(since, until)] == ["2001-03-10", "2001-03-11"]


def test_everything_scope_requires_admin() -> None:
    with pytest.raises(ValueError):
        InsightsScope(owner_id=None, viewer_id="u", viewer_is_admin=False)
