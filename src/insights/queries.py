"""Insights aggregates: live SQL over runs, attempts, approvals and llm_usage.

Every query takes the same scope filter (`_SCOPE`) and a [since, until) window on
the row's time column, with datetimes bound as UTCDateTime so naive timestamp columns
compare correctly. Days are UTC.
"""

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import TextClause, bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.execution_observability import failure_guidance
from src.db.types import UTCDateTime, ensure_utc
from src.insights.models import (
    DayVolume,
    FailureCodeRow,
    Failures,
    Headline,
    RecentFailure,
    WorkflowRef,
)
from src.insights.scope import InsightsScope

_SCOPE = "(CAST(:owner AS text) IS NULL OR w.user_id = CAST(:owner AS text))"
_RUN_WINDOW = "e.started_at >= :since AND e.started_at < :until"
_RUN_FROM = "FROM workflow_executions e JOIN workflows w ON w.id = e.workflow_id"
_DURATION = "EXTRACT(EPOCH FROM (e.completed_at - e.started_at))"
_FINISHED = "e.status IN ('completed', 'failed') AND e.completed_at IS NOT NULL"


def _sql(statement: str) -> TextClause:
    return text(statement).bindparams(
        bindparam("since", type_=UTCDateTime()), bindparam("until", type_=UTCDateTime())
    )


def _params(scope: InsightsScope, since: datetime, until: datetime) -> dict[str, Any]:
    return {"owner": scope.owner_id, "since": since, "until": until}


def _days(since: datetime, until: datetime) -> list[date]:
    first = ensure_utc(since).date()
    last = (ensure_utc(until) - timedelta(microseconds=1)).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


async def headline(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Headline:
    runs = (
        await session.execute(
            _sql(
                "SELECT count(*), "
                "count(*) FILTER (WHERE e.status = 'completed'), "
                "count(*) FILTER (WHERE e.status = 'failed'), "
                f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {_DURATION}) FILTER (WHERE {_FINISHED}) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE}"
            ),
            _params(scope, since, until),
        )
    ).one()
    tokens = (
        await session.execute(
            _sql(
                "SELECT COALESCE(sum(u.input_tokens), 0), COALESCE(sum(u.output_tokens), 0) "
                "FROM llm_usage u JOIN workflows w ON w.id = u.workflow_id "
                f"WHERE u.created_at >= :since AND u.created_at < :until AND {_SCOPE}"
            ),
            _params(scope, since, until),
        )
    ).one()
    total, completed, failed, median = int(runs[0]), int(runs[1]), int(runs[2]), runs[3]
    finished = completed + failed
    return Headline(
        runs=total,
        completed=completed,
        failed=failed,
        success_rate=None if finished == 0 else completed / finished,
        median_run_seconds=_float(median),
        input_tokens=int(tokens[0]),
        output_tokens=int(tokens[1]),
    )


async def volume_by_day(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> list[DayVolume]:
    rows = (
        await session.execute(
            _sql(
                "SELECT date_trunc('day', e.started_at)::date AS day, "
                "count(*) FILTER (WHERE e.status = 'completed'), "
                "count(*) FILTER (WHERE e.status = 'failed'), "
                "count(*) FILTER (WHERE e.status = 'waiting_approval'), "
                "count(*) FILTER (WHERE e.status IN ('running', 'queued')), "
                "count(*) FILTER (WHERE e.status = 'canceled') "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} GROUP BY 1"
            ),
            _params(scope, since, until),
        )
    ).all()
    found = {r[0]: r for r in rows}
    out: list[DayVolume] = []
    for day in _days(since, until):
        r = found.get(day)
        out.append(
            DayVolume(
                day=day,
                completed=int(r[1]) if r else 0,
                failed=int(r[2]) if r else 0,
                waiting=int(r[3]) if r else 0,
                in_progress=int(r[4]) if r else 0,
                canceled=int(r[5]) if r else 0,
            )
        )
    return out


async def failures(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Failures:
    by_code = (
        await session.execute(
            _sql(
                "SELECT e.failure_code, count(*) AS n, "
                "jsonb_agg(DISTINCT jsonb_build_object('id', w.id, 'name', w.name)) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} AND e.status = 'failed' "
                "GROUP BY e.failure_code ORDER BY n DESC, e.failure_code NULLS LAST"
            ),
            _params(scope, since, until),
        )
    ).all()
    recent = (
        await session.execute(
            _sql(
                "SELECT e.id, e.user_id, e.failure_code, e.error, "
                "COALESCE(e.completed_at, e.started_at) AS failed_at, w.id, w.name "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} AND e.status = 'failed' "
                "ORDER BY failed_at DESC, e.id DESC LIMIT 10"
            ),
            _params(scope, since, until),
        )
    ).all()
    recent_rows: list[RecentFailure] = []
    for r in recent:
        viewable = scope.viewer_is_admin or r[1] == scope.viewer_id
        recent_rows.append(
            RecentFailure(
                execution_id=r[0] if viewable else None,
                workflow=WorkflowRef(id=r[5], name=r[6]),
                failed_at=ensure_utc(r[4]),
                failure_code=r[2],
                viewable=viewable,
                error=r[3] if viewable else None,
            )
        )
    return Failures(
        by_code=[
            FailureCodeRow(
                failure_code=r[0],
                count=int(r[1]),
                guidance=failure_guidance(r[0]),
                workflows=[
                    WorkflowRef(**w) for w in sorted(r[2], key=lambda w: (w["name"], w["id"]))
                ],
            )
            for r in by_code
        ],
        recent=recent_rows,
    )
