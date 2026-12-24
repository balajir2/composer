"""Run one extraction: whole document, or page by page then assemble (ADR-0046)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel

from src.extraction.calls import ReplyNotJsonError, SchemaRejectedError, ask_json, ask_strict
from src.extraction.known_values import KnownValueError, apply_known_values
from src.extraction.pages import Page, estimate_tokens, page_range_label, split_pages
from src.extraction.prompts import Guide, assemble_prompt, read_prompt, repair_prompt, whole_prompt
from src.extraction.schema import MAX_ERRORS, SchemaUnusableError, check, model_copy, schema_problem

logger = logging.getLogger(__name__)

WHOLE_DOCUMENT_TOKENS = 50_000
RETRY_WAIT_SECONDS = 2
_NON_TRANSIENT_STATUSES = frozenset({400, 401, 403, 404})
_BUSY_STATUSES = frozenset({429, 529})
_MESSAGE_CHARS = 300
STRICT_FALLBACK_WARNING = "schema too large for strict mode; checked after generation instead"

ModelFactory = Callable[[str], BaseChatModel]
Progress = Callable[[str], Awaitable[None]]


class ExtractionFailed(RuntimeError):
    """The step cannot produce a result (the message is shown to the user)."""


@dataclass(frozen=True)
class ExtractionConfig:
    instructions: str
    schema: dict[str, Any] | None
    example: Any | None
    model: str
    assembly_model: str
    mode: Literal["auto", "whole", "pages"]
    pages_per_batch: int
    max_pages: int
    concurrency: int
    # Dotted result path -> value, set after every model reply, before the schema check.
    known_values: dict[str, Any] = field(default_factory=dict[str, Any])


@dataclass
class ExtractionResult:
    data: Any
    valid: bool
    errors: list[dict[str, str]]
    warnings: list[str]
    mode: Literal["whole", "pages"]
    pages_total: int
    pages_read: int

    def as_output(self) -> dict[str, Any]:
        return {
            "data": self.data,
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "mode": self.mode,
            "pages": {"total": self.pages_total, "read": self.pages_read},
        }


@dataclass
class _Run:
    config: ExtractionConfig
    build_model: ModelFactory
    progress: Progress
    warnings: list[str] = field(default_factory=list[str])
    strict_ok: bool = True

    @property
    def guide(self) -> Guide:
        return Guide(self.config.instructions, self.config.schema, self.config.example)

    async def final(self, model_name: str, prompt: str, too_large: str) -> Any:
        """A call whose reply must follow the schema: strict when possible, else JSON."""
        model = self.build_model(model_name)
        schema = self.config.schema
        try:
            if schema is not None and self.strict_ok:
                try:
                    reply = await ask_strict(model, prompt, model_copy(schema))
                except SchemaRejectedError:
                    self.strict_ok = False
                    self.warnings.append(STRICT_FALLBACK_WARNING)
                    reply = await ask_json(model, prompt)
            else:
                reply = await ask_json(model, prompt)
        except ReplyNotJsonError as exc:
            raise ExtractionFailed("the model's reply was not JSON") from exc
        if reply.truncated:
            raise ExtractionFailed(too_large)
        return reply.data

    def with_known(self, data: Any) -> Any:
        try:
            return apply_known_values(data, self.config.known_values)
        except KnownValueError as exc:
            raise ExtractionFailed(str(exc)) from exc

    async def checked(
        self, model_name: str, data: Any, too_large: str
    ) -> tuple[Any, list[dict[str, str]]]:
        schema = self.config.schema
        data = self.with_known(data)
        if schema is None:
            return data, []
        try:
            errors = check(data, schema)
            if not errors:
                return data, []
            retried = await self.final(
                model_name, repair_prompt(self.guide, data, errors), too_large
            )
            retried = self.with_known(retried)
            return retried, check(retried, schema)
        except SchemaUnusableError as exc:
            raise ExtractionFailed(f"the output schema cannot be used: {exc}") from exc


async def run_extraction(
    text: str, config: ExtractionConfig, *, build_model: ModelFactory, progress: Progress
) -> ExtractionResult:
    if config.schema is not None and (problem := schema_problem(config.schema)):
        raise ExtractionFailed(f"the output schema cannot be used: {problem}")
    pages = split_pages(text)
    if len(pages) > config.max_pages:
        raise ExtractionFailed(f"document has {len(pages)} pages; the limit is {config.max_pages}")
    mode = config.mode
    if mode == "auto":
        mode = "whole" if estimate_tokens(text) < WHOLE_DOCUMENT_TOKENS else "pages"
    run = _Run(config, build_model, progress)
    if mode == "whole":
        return await _whole(run, text, len(pages) or 1)
    return await _by_pages(run, pages)


async def _whole(run: _Run, text: str, total: int) -> ExtractionResult:
    too_large = "result too large for one reply"
    data = await run.final(run.config.model, whole_prompt(run.guide, text), too_large)
    data, errors = await run.checked(run.config.model, data, too_large)
    return ExtractionResult(data, not errors, errors, run.warnings, "whole", total, total)


async def _by_pages(run: _Run, pages: list[Page]) -> ExtractionResult:
    if not pages:
        raise ExtractionFailed("the document is empty")
    size = run.config.pages_per_batch
    batches = [pages[i : i + size] for i in range(0, len(pages), size)]
    gate = asyncio.Semaphore(run.config.concurrency)
    total = len(pages)
    reader = run.build_model(run.config.model)

    last_error: list[str] = []

    async def read(index: int, batch: list[Page]) -> tuple[str, Any] | None:
        start = index * size
        context = pages[start - 1] if start > 0 else None
        label = page_range_label(batch)
        async with gate:
            await run.progress(f"Reading {label} of {total}")
            prompt = read_prompt(run.guide, context, batch)
            for attempt in range(2):
                try:
                    reply = await ask_json(reader, prompt)
                except Exception as exc:  # any failure: one retry, then skip the batch
                    logger.warning(
                        "Extract batch %s failed (attempt %d)", label, attempt + 1, exc_info=True
                    )
                    detail = f"{type(exc).__name__}: {str(exc)[:_MESSAGE_CHARS]}"
                    if getattr(exc, "status_code", None) in _NON_TRANSIENT_STATUSES:
                        raise ExtractionFailed(f"the model call failed: {detail}") from exc
                    last_error.append(detail)
                    if attempt == 0 and _is_busy(exc):
                        await asyncio.sleep(RETRY_WAIT_SECONDS)
                    continue
                if reply.truncated:  # the same prompt would be cut off again
                    run.warnings.append(
                        f"{label} could not be read "
                        "(the reply was too long; try fewer pages per batch)"
                    )
                    return None
                return label, reply.data
        run.warnings.append(f"{label} could not be read")
        return None

    results = await asyncio.gather(*(read(i, b) for i, b in enumerate(batches)))
    fragments = [r for r in results if r is not None]
    if not fragments:
        reason = f" (last error: {last_error[-1]})" if last_error else ""
        raise ExtractionFailed(f"none of the document's pages could be read{reason}")
    read_count = sum(len(b) for b, r in zip(batches, results, strict=True) if r is not None)
    skipped = [
        {"path": "/", "message": f"{page_range_label(b)} could not be read"}
        for b, r in zip(batches, results, strict=True)
        if r is None
    ]

    await run.progress("Assembling")
    too_large = "result too large to assemble in one pass"
    model = run.config.assembly_model
    data = await run.final(model, assemble_prompt(run.guide, fragments), too_large)
    data, errors = await run.checked(model, data, too_large)
    errors = [*errors, *skipped][:MAX_ERRORS]  # unread pages mean the data is incomplete
    return ExtractionResult(data, not errors, errors, run.warnings, "pages", total, read_count)


def _is_busy(exc: BaseException) -> bool:
    """A rate limit, an overloaded provider, or a dropped connection: worth a short wait."""
    if getattr(exc, "status_code", None) in _BUSY_STATUSES:
        return True
    return isinstance(exc, ConnectionError | TimeoutError) or "Connection" in type(exc).__name__


__all__ = [
    "WHOLE_DOCUMENT_TOKENS",
    "ExtractionConfig",
    "ExtractionFailed",
    "ExtractionResult",
    "run_extraction",
]
