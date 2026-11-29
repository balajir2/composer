"""Run aggregates: counts, success rate, daily buckets, failures and the viewable rule.

Every test scopes to a fresh user's workflows (OwnedBy) and a window in 2001, so rows
other integration tests leave behind can never be counted.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.insights.queries import failures, headline, volume_by_day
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
    async with sessionmaker_() as s:
        h = await headline(s, _mine(member), SINCE, UNTIL)
    assert h.runs == 0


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
    assert h.runs >= 2
