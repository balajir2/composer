"""Request-scoped correlation identifiers."""

import asyncio
import weakref
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import cast

from starlette.types import ASGIApp, Message, Receive, Scope, Send


@dataclass(frozen=True)
class CorrelationContext:
    request_id: str | None = None
    execution_id: str | None = None
    attempt_id: str | None = None
    node_id: str | None = None


_context: ContextVar[CorrelationContext | None] = ContextVar("correlation", default=None)
_exception_marker = object()
_request_generation: ContextVar[object | None] = ContextVar(
    "telemetry_request_generation", default=None
)
_request_depth: ContextVar[int] = ContextVar("telemetry_request_depth", default=0)


def exception_correlation(exc: BaseException) -> CorrelationContext | None:
    """Recover a snapshot written at the request boundary for server error logging."""
    try:
        value = getattr(exc, "_composer_correlation", None)
        task = asyncio.current_task()
        if not isinstance(value, tuple):
            return None
        value = cast("tuple[object, ...]", value)
        if (
            task is not None
            and len(value) == 4
            and value[0] is _exception_marker
            and isinstance(value[1], weakref.ReferenceType)
            and value[1]() is task
            and value[2] is not None
            and value[2] is _request_generation.get()
            and isinstance(value[3], CorrelationContext)
        ):
            return value[3]
    except Exception:
        pass
    return None


@contextmanager
def bind_context(**ids: str | None) -> Generator[None, None, None]:
    allowed = {"request_id", "execution_id", "attempt_id", "node_id"}
    if not ids.keys() <= allowed or any(
        v is not None and not isinstance(v, str)  # pyright: ignore[reportUnnecessaryIsInstance]
        for v in ids.values()
    ):
        raise ValueError("Invalid correlation identifier")
    token = _context.set(replace(_context.get() or CorrelationContext(), **ids))
    try:
        yield
    finally:
        _context.reset(token)


def current_correlation() -> CorrelationContext:
    return _context.get() or CorrelationContext()


class CorrelationMiddleware:
    """Bind a locally generated request ID and echo it as `x-request-id`."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        from contextlib import suppress
        from uuid import uuid4

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Invalidate earlier exception snapshots even if a server reuses this task.
        enclosing_depth = _request_depth.get()
        depth_token = _request_depth.set(enclosing_depth + 1)
        generation = object()
        generation_token = _request_generation.set(generation)
        request_id = uuid4().hex
        scope.setdefault("state", {})["telemetry_request_id"] = request_id

        async def send_response(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"
                ] + [(b"x-request-id", request_id.encode("ascii"))]
            await send(message)

        with bind_context(request_id=request_id):
            try:
                await self.app(scope, receive, send_response)
            except BaseException as exc:
                with suppress(Exception):
                    snapshot = CorrelationContext(request_id=current_correlation().request_id)
                    task = asyncio.current_task()
                    if task is not None:
                        BaseException.__setattr__(
                            exc,
                            "_composer_correlation",
                            (_exception_marker, weakref.ref(task), generation, snapshot),
                        )
                raise
            finally:
                if enclosing_depth > 0:
                    _request_generation.reset(generation_token)
                _request_depth.reset(depth_token)
