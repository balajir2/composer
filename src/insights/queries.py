"""Insights aggregates: live SQL over runs, attempts, approvals and llm_usage.

Every query takes the same scope filter (`_SCOPE`) and a [since, until) window on
the row's time column, with datetimes bound as UTCDateTime so naive timestamp columns
compare correctly. Days are UTC.
"""

from datetime import date, datetime, timedelta
from typing import Any, cast

from sqlalchemy import TextClause, bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.execution_observability import failure_guidance
from src.db.models import Workflow
from src.db.types import UTCDateTime, ensure_utc
from src.insights.models import (
    ApprovalWait,
    DayTokens,
    DayVolume,
    FailureCodeRow,
    Failures,
    Headline,
    InsightsResponse,
    RecentFailure,
    Speed,
    StepSpeed,
    Tokens,
    WorkflowRef,
    WorkflowSpeed,
    WorkflowTokens,
)
from src.insights.scope import InsightsScope

_SCOPE = "(CAST(:owner AS text) IS NULL OR w.user_id = CAST(:owner AS text))"
_RUN_WINDOW = "e.started_at >= :since AND e.started_at < :until"
_RUN_FROM = "FROM workflow_executions e JOIN workflows w ON w.id = e.workflow_id"
_DURATION = "EXTRACT(EPOCH FROM (e.completed_at - e.started_at))"
# Slowest steps read node_results (each node's full input and output), so they are computed
# over a bounded sample of the most recent runs, never the whole window.
_STEP_SAMPLE_RUNS = 2000
_STATEMENT_TIMEOUT = "10s"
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


def _node_label(nodes: Any, node_id: str) -> str:
    if not isinstance(nodes, list):
        return node_id
    for raw in cast("list[Any]", nodes):
        if not isinstance(raw, dict):
            continue
        node = cast("dict[str, Any]", raw)
        if node.get("id") != node_id:
            continue
        raw_data = node.get("data")
        data = cast("dict[str, Any]", raw_data) if isinstance(raw_data, dict) else {}
        return str(data.get("nodeName") or data.get("label") or node.get("type") or node_id)
    return node_id


async def speed(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Speed:
    params = _params(scope, since, until)
    per_workflow = (
        await session.execute(
            _sql(
                "SELECT w.id, w.name, count(*), "
                f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {_DURATION}), max({_DURATION}) "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} AND {_FINISHED} "
                "GROUP BY w.id, w.name ORDER BY 4 DESC, w.id LIMIT 20"
            ),
            params,
        )
    ).all()
    # Sampled (most recent runs only) and includes the completed nodes of unfinished runs.
    steps = (
        await session.execute(
            _sql(
                "WITH recent AS (SELECT e.id, e.workflow_id, w.name, e.node_results "
                f"{_RUN_FROM} WHERE {_RUN_WINDOW} AND {_SCOPE} "
                "ORDER BY e.started_at DESC, e.id DESC LIMIT :step_sample) "
                "SELECT e.workflow_id, e.name, r.key, count(*), "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY (r.value->>'durationMs')::float), "
                "max((r.value->>'durationMs')::float) "
                "FROM recent e CROSS JOIN LATERAL jsonb_each(CASE WHEN "
                "jsonb_typeof(e.node_results) = 'object' THEN e.node_results "
                "ELSE '{}'::jsonb END) AS r "
                "WHERE jsonb_typeof(r.value) = 'object' "
                "AND (r.value->>'durationMs') ~ '^[0-9]{1,15}(\\.[0-9]+)?$' "
                "GROUP BY e.workflow_id, e.name, r.key "
                "ORDER BY 5 DESC, e.workflow_id, r.key LIMIT 10"
            ),
            {**params, "step_sample": _STEP_SAMPLE_RUNS},
        )
    ).all()
    wait = (
        await session.execute(
            _sql(
                "SELECT count(*), "
                "percentile_cont(0.5) WITHIN GROUP "
                "(ORDER BY EXTRACT(EPOCH FROM (a.created_at - p.ended_at))), "
                "max(EXTRACT(EPOCH FROM (a.created_at - p.ended_at))) "
                "FROM execution_attempts r "
                "JOIN execution_attempts p ON p.execution_id = r.execution_id "
                "AND p.ordinal = r.ordinal - 1 AND p.result = 'paused' "
                "JOIN approvals a ON a.id = r.approval_id "
                "JOIN workflow_executions e ON e.id = r.execution_id "
                "JOIN workflows w ON w.id = e.workflow_id "
                # Only resume claims carry an approval today; a future recovery claim that
                # also carried approval_id would need revisiting (see _CLAIMABLE in
                # src/db/repos/executions.py).
                "WHERE r.trigger_kind = 'resume' AND a.created_at >= :since AND a.created_at < :until "
                f"AND {_SCOPE}"
            ),
            params,
        )
    ).one()
    workflow_ids = list({str(r[0]) for r in steps})
    nodes_by_workflow: dict[str, Any] = {}
    if workflow_ids:
        found = await session.execute(
            select(Workflow.id, Workflow.nodes).where(Workflow.id.in_(workflow_ids))
        )
        nodes_by_workflow = {str(row[0]): row[1] for row in found}
    return Speed(
        workflows=[
            WorkflowSpeed(
                workflow=WorkflowRef(id=r[0], name=r[1]),
                runs=int(r[2]),
                median_seconds=float(r[3]),
                max_seconds=float(r[4]),
            )
            for r in per_workflow
        ],
        slowest_steps=[
            StepSpeed(
                workflow=WorkflowRef(id=r[0], name=r[1]),
                node_id=r[2],
                node_label=_node_label(nodes_by_workflow.get(str(r[0])), r[2]),
                runs=int(r[3]),
                median_ms=float(r[4]),
                max_ms=float(r[5]),
            )
            for r in steps
        ],
        approval_wait=ApprovalWait(
            decisions=int(wait[0]), median_seconds=_float(wait[1]), max_seconds=_float(wait[2])
        ),
    )


async def tokens(
    session: AsyncSession, scope: InsightsScope, since: datetime, until: datetime
) -> Tokens:
    params = _params(scope, since, until)
    window = f"u.created_at >= :since AND u.created_at < :until AND {_SCOPE}"
    usage_from = "FROM llm_usage u JOIN workflows w ON w.id = u.workflow_id"
    by_day = (
        await session.execute(
            _sql(
                "SELECT date_trunc('day', u.created_at)::date, u.model, "
                f"sum(u.input_tokens), sum(u.output_tokens) {usage_from} WHERE {window} "
                "GROUP BY 1, 2 ORDER BY 1, 2"
            ),
            params,
        )
    ).all()
    by_workflow = (
        await session.execute(
            _sql(
                "SELECT w.id, w.name, u.model, count(*), sum(u.input_tokens), sum(u.output_tokens) "
                f"{usage_from} WHERE {window} GROUP BY w.id, w.name, u.model "
                "ORDER BY sum(u.input_tokens) + sum(u.output_tokens) DESC, w.id, u.model"
            ),
            params,
        )
    ).all()
    return Tokens(
        by_day=[
            DayTokens(day=r[0], model=r[1], input_tokens=int(r[2]), output_tokens=int(r[3]))
            for r in by_day
        ],
        by_workflow=[
            WorkflowTokens(
                workflow=WorkflowRef(id=r[0], name=r[1]),
                model=r[2],
                calls=int(r[3]),
                input_tokens=int(r[4]),
                output_tokens=int(r[5]),
            )
            for r in by_workflow
        ],
    )


async def build_insights(
    session: AsyncSession,
    scope: InsightsScope,
    *,
    since: datetime,
    until: datetime,
    range_key: str,
    generated_at: datetime,
) -> InsightsResponse:
    # Transaction-local: bounds every aggregate below, which all share this session.
    await session.execute(text(f"SET LOCAL statement_timeout = '{_STATEMENT_TIMEOUT}'"))
    return InsightsResponse(
        range=range_key,  # type: ignore[arg-type]
        generated_at=generated_at,
        scope="all" if scope.owner_id is None else "mine",
        headline=await headline(session, scope, since, until),
        volume=await volume_by_day(session, scope, since, until),
        failures=await failures(session, scope, since, until),
        speed=await speed(session, scope, since, until),
        tokens=await tokens(session, scope, since, until),
    )
