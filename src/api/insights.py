"""GET /insights: run, failure, speed and LLM-token aggregates for the Insights page.

Scope is decided here, never by the client: admins get every workflow (or only their own
with mine=true); everyone else always gets workflows they own.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from src.config import get_settings
from src.db.runtime import require_sessionmaker
from src.db.types import utcnow
from src.insights.models import InsightsResponse
from src.insights.queries import build_insights
from src.insights.scope import RANGES, InsightsScope
from src.security.auth import get_current_role
from src.security.rate_limit import (
    RateLimiterProtocol,
    enforce,
    get_rate_limiter,
    per_minute_config,
)

router = APIRouter(tags=["insights"])


@router.get("/insights", response_model=InsightsResponse, response_model_by_alias=True)
async def get_insights(
    request: Request,
    range_key: Literal["24h", "7d", "30d", "90d"] = Query(default="7d", alias="range"),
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
    until = utcnow()
    async with require_sessionmaker(request)() as session:
        return await build_insights(
            session,
            scope,
            since=until - RANGES[range_key],
            until=until,
            range_key=range_key,
            generated_at=until,
        )
