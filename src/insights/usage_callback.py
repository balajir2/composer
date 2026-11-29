"""Record LLM token counts for workflow runs, without ever failing a run.

Attached to every chat model in src/llm/providers.py::build_chat_model. It writes only
inside a workflow run (a current execution id); AI Builder chats and admin model tests
have none, so they write nothing. Only counts, provider and model are stored.
A streaming node must enable stream_usage=True (OpenAI) or no usage is reported.

It never fails a run and adds at most 2 s to a model call when the database is slow. Under
heavy load some usage rows may be dropped (logged once per interval), so token counts can
undercount.
"""

import asyncio
import logging
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.outputs import LLMResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.repos import llm_usage as llm_usage_repo
from src.engine.context import (
    get_current_execution_id,
    get_current_node_id,
    get_current_sessionmaker,
)
from src.warn_throttle import WarnThrottle

logger = logging.getLogger(__name__)

_WRITE_TIMEOUT_SECONDS = 2.0
# Under pool exhaustion every model call fails its write; log the traceback once per interval.
_FAILURE_WARNINGS = WarnThrottle(interval_seconds=60)


def usage_from_result(response: LLMResult) -> tuple[int, int] | None:
    """(input, output) summed over the response's generations; None when none report usage."""
    found = False
    input_tokens = 0
    output_tokens = 0
    for generations in response.generations:
        for generation in generations:
            message: Any = getattr(generation, "message", None)
            usage: Any = getattr(message, "usage_metadata", None)
            if not usage:
                continue
            found = True
            input_tokens += int(usage.get("input_tokens", 0) or 0)
            output_tokens += int(usage.get("output_tokens", 0) or 0)
    return (input_tokens, output_tokens) if found else None


async def _write(sessionmaker: async_sessionmaker[AsyncSession], **row: Any) -> None:
    async with sessionmaker() as session:
        if not await llm_usage_repo.record(session, **row):
            logger.debug("insights: run no longer exists, token usage not recorded")
            return
        await session.commit()


class UsageRecorder(AsyncCallbackHandler):
    """Writes one llm_usage row per model response made inside a workflow run."""

    raise_error = False

    def __init__(self, provider: str, model: str) -> None:
        super().__init__()
        self.provider = provider
        self.model = model

    async def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        try:
            execution_id = get_current_execution_id()
            sessionmaker = get_current_sessionmaker()
            if execution_id is None or sessionmaker is None:
                return
            counts = usage_from_result(response)
            if counts is None:
                return
            async with asyncio.timeout(_WRITE_TIMEOUT_SECONDS):
                await _write(
                    sessionmaker,
                    execution_id=execution_id,
                    node_id=get_current_node_id(),
                    provider=self.provider,
                    model=self.model,
                    input_tokens=counts[0],
                    output_tokens=counts[1],
                )
        except Exception:
            if _FAILURE_WARNINGS.allow("usage_write"):
                logger.warning("insights: token usage not recorded", exc_info=True)
