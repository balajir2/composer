"""GET /documents/*: the in-app documentation, behind sign-in for every role.

Pages and assets come from the immutable store built from ``docs/manifest.json``; nothing here
builds a file path from request input. Workflow pages reuse the workflow visibility rule.
"""

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.workflows import (
    can_edit_workflow,
    list_viewable_workflow_records,
    load_viewable_workflow,
)
from src.config import get_settings
from src.db.session import get_session
from src.documents.content import DocumentStore, get_store
from src.documents.models import (
    DocumentPageResponse,
    DocumentsNav,
    HeadingOut,
    NavPage,
    NavSection,
    PageLink,
    SearchEntry,
    WorkflowDocItem,
    WorkflowDocList,
)
from src.documents.steps import StepReference, StepSummary, get_step, list_steps
from src.documents.workflow_doc import WorkflowDoc, build_workflow_doc, workflow_status
from src.security.auth import get_current_role
from src.security.rate_limit import (
    RateLimiterProtocol,
    enforce,
    get_rate_limiter,
    per_minute_config,
)

STEPS_SECTION = "Flow definitions"
_SVG_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'"

router = APIRouter(prefix="/documents", tags=["documents"])


async def _guard(
    _role: tuple[str, str] = Depends(get_current_role),
    limiter: RateLimiterProtocol = Depends(get_rate_limiter),
) -> tuple[str, str]:
    """Sign-in (any role) plus the per-user rate limit, shared by every route."""
    user_id, _ = _role
    await enforce(
        limiter,
        route_key="documents",
        client_key=user_id,
        config=per_minute_config(get_settings().rate_limit_documents_per_minute),
    )
    return _role


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Document not found.")


@router.get("", response_model=DocumentsNav, response_model_by_alias=True)
async def get_nav(_role: tuple[str, str] = Depends(_guard)) -> DocumentsNav:
    store = get_store()
    return DocumentsNav(
        sections=[
            NavSection(
                id=s.id,
                title=s.title,
                pages=[
                    NavPage(
                        slug=slug,
                        title=store.pages[slug].title,
                        updated=store.pages[slug].updated,
                    )
                    for slug in s.slugs
                ],
            )
            for s in store.sections
        ]
    )


@router.get("/page/{slug:path}", response_model=DocumentPageResponse, response_model_by_alias=True)
async def get_page(slug: str, _role: tuple[str, str] = Depends(_guard)) -> DocumentPageResponse:
    page = get_store().pages.get(slug)
    if page is None:
        raise _not_found()
    return DocumentPageResponse(
        slug=page.slug,
        title=page.title,
        section_id=page.section_id,
        section_title=page.section_title,
        markdown=page.markdown,
        headings=[HeadingOut(level=h.level, text=h.text, id=h.id) for h in page.headings],
        prev=PageLink(slug=page.prev.slug, title=page.prev.title) if page.prev else None,
        next=PageLink(slug=page.next.slug, title=page.next.title) if page.next else None,
        updated=page.updated,
    )


def _step_entry(summary: StepSummary) -> SearchEntry | None:
    ref = get_step(summary.type)
    if ref is None:
        return None
    parts = [ref.purpose, *ref.notes, *ref.credentials]
    parts += [f"{f.name} {f.description or ''}".strip() for f in ref.fields]
    return SearchEntry(
        slug=f"flows/steps/{ref.type}",
        title=ref.label,
        section=STEPS_SECTION,
        headings=["Settings"],
        text=" ".join(parts),
    )


def _build_index(store: DocumentStore) -> list[SearchEntry]:
    entries = [
        SearchEntry(
            slug=p.slug,
            title=p.title,
            section=p.section_title,
            headings=[h.text for h in p.headings],
            text=p.text,
        )
        for p in store.pages.values()
    ]
    entries += [e for s in list_steps() if (e := _step_entry(s)) is not None]
    return entries


def _etag_matches(header: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison of an ``If-None-Match`` list (``*`` matches anything)."""
    if not header:
        return False
    for candidate in (part.strip() for part in header.split(",")):
        if candidate == "*":
            return True
        if candidate.startswith(("W/", "w/")):
            candidate = candidate[2:]
        if candidate == etag:
            return True
    return False


@router.get("/search-index", response_model=list[SearchEntry], response_model_by_alias=True)
async def get_search_index(request: Request, _role: tuple[str, str] = Depends(_guard)) -> Response:
    entries = _build_index(get_store())
    payload: list[dict[str, Any]] = [e.model_dump(by_alias=True) for e in entries]
    # Sorted keys and compact separators keep the bytes, and so the ETag, stable across calls.
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    etag = f'"{hashlib.sha256(body.encode("utf-8")).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=300"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


@router.get("/assets/{path:path}")
async def get_asset(path: str, _role: tuple[str, str] = Depends(_guard)) -> FileResponse:
    # Only keys the store collected from manifest pages resolve; no path is built from input.
    file = get_store().assets.get(path)
    if file is None:
        raise _not_found()
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600",
    }
    if file.suffix.lower() == ".svg":
        headers["Content-Security-Policy"] = _SVG_CSP
    return FileResponse(file, headers=headers)


@router.get("/steps", response_model=list[StepSummary], response_model_by_alias=True)
async def get_steps(_role: tuple[str, str] = Depends(_guard)) -> list[StepSummary]:
    return list_steps()


@router.get("/steps/{node_type}", response_model=StepReference, response_model_by_alias=True)
async def get_step_reference(
    node_type: str, _role: tuple[str, str] = Depends(_guard)
) -> StepReference:
    ref = get_step(node_type)
    if ref is None:
        raise _not_found()
    return ref


@router.get("/workflows", response_model=WorkflowDocList, response_model_by_alias=True)
async def list_workflow_docs(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _role: tuple[str, str] = Depends(_guard),
) -> WorkflowDocList:
    user_id, role = _role
    rows, total = await list_viewable_workflow_records(session, user_id, role, limit, offset)
    return WorkflowDocList(
        total=total,
        items=[
            WorkflowDocItem(
                id=r.id,
                name=r.name,
                description=r.description,
                status=workflow_status(r),
                updated_at=r.updated_at.isoformat(),
            )
            for r in rows
        ],
    )


@router.get("/workflows/{workflow_id}", response_model=WorkflowDoc, response_model_by_alias=True)
async def get_workflow_doc(
    workflow_id: str,
    session: AsyncSession = Depends(get_session),
    _role: tuple[str, str] = Depends(_guard),
) -> WorkflowDoc:
    user_id, role = _role
    read = await load_viewable_workflow(session, workflow_id, user_id, role)
    can_edit = await can_edit_workflow(session, read, user_id, role)
    return build_workflow_doc(read, can_edit=can_edit)
