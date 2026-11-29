"""GET /insights: run, failure, speed and LLM-token aggregates for the Insights page.

Scope is decided here, never by the client: admins get every workflow (or only their own
with mine=true); everyone else always gets workflows they own.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from src.config import get_settings
from src.db.runtime import require_sessionmaker
from src.db.types import utcnow
from src.insights.models import InsightsResponse
from src.insights.queries import build_insights
from src.insights.scope import RANGES, InsightsScope, RangeKey
from src.security.auth import get_current_role
from src.security.rate_limit import (
    RateLimiterProtocol,
    enforce,
    get_rate_limiter,
    per_minute_config,
)

router = APIRouter(tags=["insights"])

# One request runs ~12 statements in sequence on a pooled connection; a statement timeout only
# bounds each one. These two guards keep heavy or overlapping requests from starving live runs.
_REQUEST_DEADLINE_SECONDS = 15
_MAX_CONCURRENT = 2
_SLOTS = asyncio.Semaphore(_MAX_CONCURRENT)
_BUSY_RETRY_AFTER_SECONDS = 5


@router.get("/insights", response_model=InsightsResponse, response_model_by_alias=True)
async def get_insights(
    request: Request,
    range_key: RangeKey = Query(default="7d", alias="range"),
    mine: bool = Query(default=False),
    _role: tuple[str, str] = Depends(get_current_role),
    limiter: RateLimiterProtocol = Depends(get_rate_limiter),
) -> InsightsResponse:
    user_id, role = _role
    await enforce(
        limiter,
        route_key="insights",
        client_key=user_id,
        config=per_minute_config(get_settings().rate_limit_insights_per_minute),
    )
    is_admin = role == "admin"
    scope = InsightsScope(
        owner_id=None if (is_admin and not mine) else user_id,
        viewer_id=user_id,
        viewer_is_admin=is_admin,
    )
    # Never queue: a sync check-then-acquire cannot interleave with another task (no await
    # between them), so this is race-free.
    if _SLOTS.locked():
        raise HTTPException(
            status_code=503,
            detail="Insights is busy; try again in a moment",
            headers={"Retry-After": str(_BUSY_RETRY_AFTER_SECONDS)},
        )
    await _SLOTS.acquire()
    try:
        until = utcnow()
        try:
            async with asyncio.timeout(_REQUEST_DEADLINE_SECONDS):
                async with require_sessionmaker(request)() as session:
                    return await build_insights(
                        session,
                        scope,
                        since=until - RANGES[range_key],
                        until=until,
                        range_key=range_key,
                        generated_at=until,
                    )
        except TimeoutError:
            raise HTTPException(
                status_code=503, detail="Insights took too long; try a shorter range"
            ) from None
    finally:
        _SLOTS.release()
