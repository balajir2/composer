"""GET /insights: scope by role, viewable rule, validation, performance guard."""

import time

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import User
from src.db.types import utcnow
from tests.integration.sqla_phase4a.conftest import Db, ExecApi, MakeUser, Member

pytestmark = pytest.mark.integration


async def test_member_scope_is_always_own_workflows(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(other)
    await db.seed_execution(wf, other, status="completed", completed_at=utcnow())
    resp = await exec_api.client.get("/insights?range=24h&mine=false", headers=member.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["scope"] == "mine" and body["headline"]["runs"] == 0


async def test_admin_sees_all_and_can_narrow_to_mine(
    db: Db, admin: Member, member: Member, exec_api: ExecApi
) -> None:
    wf = await db.seed_workflow(member)
    await db.seed_execution(wf, member, status="completed", completed_at=utcnow())
    everything = (await exec_api.client.get("/insights?range=24h", headers=admin.headers)).json()
    mine = (
        await exec_api.client.get("/insights?range=24h&mine=true", headers=admin.headers)
    ).json()
    assert everything["scope"] == "all" and everything["headline"]["runs"] >= 1
    assert mine["scope"] == "mine"
    # The admin owns no workflows here, so narrowing to their own must drop the member's run.
    assert mine["headline"]["runs"] == 0


async def test_designer_cannot_open_another_users_failed_run(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    runner = await make_user()
    wf = await db.seed_workflow(member)
    await db.seed_execution(
        wf,
        runner,
        status="failed",
        completed_at=utcnow(),
        failure_code="execution_error",
        error="their input",
    )
    body = (await exec_api.client.get("/insights?range=24h", headers=member.headers)).json()
    recent = body["failures"]["recent"]
    assert recent and recent[0]["viewable"] is False
    assert recent[0]["executionId"] is None and recent[0]["error"] is None


async def test_invalid_range_is_422(member: Member, exec_api: ExecApi) -> None:
    resp = await exec_api.client.get("/insights?range=1y", headers=member.headers)
    assert resp.status_code == 422


async def test_deactivated_user_is_401(
    member: Member, exec_api: ExecApi, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    """Proves the route sits behind the shared auth dependency (same pattern as the
    observability API tests; a header-less request may hit the dev-mode fallback)."""
    async with sessionmaker_() as s:
        await s.execute(update(User).where(User.id == member.id).values(is_active=False))
        await s.commit()
    resp = await exec_api.client.get("/insights", headers=member.headers)
    assert resp.status_code == 401


async def test_ninety_days_with_many_runs_answers_quickly(
    db: Db, member: Member, exec_api: ExecApi, sessionmaker_: async_sessionmaker[AsyncSession]
) -> None:
    wf = await db.seed_workflow(member)
    async with sessionmaker_() as s:
        await s.execute(
            text(
                "INSERT INTO workflow_executions (id, workflow_id, user_id, status, node_results, "
                "variables, thread_id, started_at, completed_at) "
                "SELECT gen_random_uuid()::text, :wf, :uid, "
                "CASE WHEN g % 10 = 0 THEN 'failed' ELSE 'completed' END, "
                "jsonb_build_object('n1', jsonb_build_object('durationMs', g % 5000)), '{}', "
                "gen_random_uuid()::text, (now() AT TIME ZONE 'UTC') - (g || ' seconds')::interval, "
                "(now() AT TIME ZONE 'UTC') - (g || ' seconds')::interval + interval '3 seconds' "
                "FROM generate_series(1, 100000) AS g"
            ),
            {"wf": wf, "uid": member.id},
        )
        await s.commit()
    try:
        await exec_api.client.get("/insights?range=90d", headers=member.headers)  # warm up
        started = time.perf_counter()
        resp = await exec_api.client.get("/insights?range=90d", headers=member.headers)
        elapsed = time.perf_counter() - started
        assert resp.status_code == 200
        assert resp.json()["headline"]["runs"] == 100000
        assert elapsed < 1.5, f"/insights took {elapsed:.2f}s for 100k runs"
    finally:
        async with sessionmaker_() as s:
            await s.execute(
                text("DELETE FROM workflow_executions WHERE workflow_id = :wf"), {"wf": wf}
            )
            await s.commit()


async def test_database_error_inside_the_aggregates_is_a_500_and_the_app_recovers(
    member: Member, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A statement timeout (or any DB error) surfaces as the app's generic 500; the next call works."""
    import src.insights.queries as queries

    async def boom(*_args: object, **_kwargs: object) -> None:
        raise OperationalError(
            "SELECT 1", {}, Exception("canceling statement due to statement timeout")
        )

    # The default test transport re-raises app exceptions; a real server answers 500.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        with monkeypatch.context() as patch:
            patch.setattr(queries, "speed", boom)
            resp = await client.get("/insights?range=24h", headers=member.headers)
        assert resp.status_code == 500
        assert "statement timeout" not in resp.text
        again = await client.get("/insights?range=24h", headers=member.headers)
        assert again.status_code == 200, again.text


async def test_rate_limit_returns_429_with_retry_after(
    member: Member, exec_api: ExecApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.config import get_settings

    monkeypatch.setenv("RATE_LIMIT_INSIGHTS_PER_MINUTE", "2")
    get_settings.cache_clear()
    try:
        for _ in range(2):
            assert (
                await exec_api.client.get("/insights", headers=member.headers)
            ).status_code == 200
        denied = await exec_api.client.get("/insights", headers=member.headers)
        assert denied.status_code == 429, denied.text
        assert int(denied.headers["Retry-After"]) > 0
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


async def test_request_past_the_deadline_is_503_not_500(
    member: Member, exec_api: ExecApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    import src.api.insights as route

    async def slow(*_args: object, **_kwargs: object) -> None:
        await asyncio.sleep(5)

    monkeypatch.setattr(route, "build_insights", slow)
    monkeypatch.setattr(route, "_REQUEST_DEADLINE_SECONDS", 0.05)
    resp = await exec_api.client.get("/insights?range=24h", headers=member.headers)
    assert resp.status_code == 503, resp.text
    assert "shorter range" in resp.json()["detail"]
    monkeypatch.undo()
    assert (
        await exec_api.client.get("/insights?range=24h", headers=member.headers)
    ).status_code == 200


async def test_busy_server_answers_503_with_retry_after_and_does_not_queue(
    member: Member, exec_api: ExecApi
) -> None:
    import src.api.insights as route

    held = 0
    try:
        while not route._SLOTS.locked():  # pyright: ignore[reportPrivateUsage]
            await route._SLOTS.acquire()  # pyright: ignore[reportPrivateUsage]
            held += 1
        started = time.monotonic()
        resp = await exec_api.client.get("/insights?range=24h", headers=member.headers)
        assert time.monotonic() - started < 1
        assert resp.status_code == 503, resp.text
        assert resp.headers["Retry-After"] == "5"
        assert "busy" in resp.json()["detail"]
    finally:
        for _ in range(held):
            route._SLOTS.release()  # pyright: ignore[reportPrivateUsage]
    ok = await exec_api.client.get("/insights?range=24h", headers=member.headers)
    assert ok.status_code == 200, ok.text
    assert not route._SLOTS.locked()  # pyright: ignore[reportPrivateUsage]
