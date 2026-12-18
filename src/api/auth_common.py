"""Auth endpoints common to both standalone and embedded deployment modes.

Currently /auth/me.  Registered in both modes.

See Phase 7a spec §8.2. The Azure AD `/auth/sso-exchange` route was removed on
2026-12-18 (legacy, never enabled in production; see CHANGELOG).
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from src.config import Settings, get_settings
from src.db.repos import users as users_repo
from src.db.runtime import require_sessionmaker
from src.security.auth import get_current_user_id
from src.security.jwt import decode_hmac_jwt

router = APIRouter(tags=["auth"])


class StandaloneMeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    email: str
    display_name: str | None = Field(default=None, alias="displayName")
    role: str


class EmbeddedMeResponse(BaseModel):
    id: str
    claims: dict[str, Any]


@router.get("/auth/me")
async def me(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    settings: Settings = Depends(get_settings),  # pyright: ignore[reportCallIssue]
) -> StandaloneMeResponse | EmbeddedMeResponse:  # pyright: ignore[reportUnusedFunction]
    if settings.deployment_mode == "standalone":
        # A short session of our own, opened only here: embedded mode never
        # touches the database, so it must not depend on one being attached.
        sessionmaker = require_sessionmaker(request)
        async with sessionmaker() as session:
            user = await users_repo.get_by_id(session, user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user not found")
        return StandaloneMeResponse(
            id=user.id,
            email=user.email,
            displayName=user.display_name,
            role=user.role.value,
        )

    # embedded: return JWT claims directly
    header = request.headers.get("authorization", "")
    token = header[len("bearer ") :].strip() if header.lower().startswith("bearer ") else ""
    claims: dict[str, Any] = {}
    if token and settings.iep_shared_secret:
        try:
            claims = decode_hmac_jwt(token, settings.iep_shared_secret, ["HS256"])
        except Exception:
            # get_current_user_id already validated — if we're here with a
            # bad token, something is inconsistent; return empty claims
            claims = {}
    return EmbeddedMeResponse(id=user_id, claims=claims)


__all__ = ["EmbeddedMeResponse", "StandaloneMeResponse", "router"]
