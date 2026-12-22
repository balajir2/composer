"""Run one extraction: whole document, or page by page then assemble (ADR-0046)."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel

from src.extraction.calls import SchemaRejectedError, ask_json, ask_strict
from src.extraction.pages import Page, estimate_tokens, split_pages
from src.extraction.prompts import Guide, repair_prompt, whole_prompt
from src.extraction.schema import check, model_copy

WHOLE_DOCUMENT_TOKENS = 50_000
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
        if schema is not None and self.strict_ok:
            try:
                reply = await ask_strict(model, prompt, model_copy(schema))
            except SchemaRejectedError:
                self.strict_ok = False
                self.warnings.append(STRICT_FALLBACK_WARNING)
                reply = await ask_json(model, prompt)
        else:
            reply = await ask_json(model, prompt)
        if reply.truncated:
            raise ExtractionFailed(too_large)
        return reply.data

    async def checked(
        self, model_name: str, data: Any, too_large: str
    ) -> tuple[Any, list[dict[str, str]]]:
        schema = self.config.schema
        if schema is None:
            return data, []
        errors = check(data, schema)
        if not errors:
            return data, []
        retried = await self.final(model_name, repair_prompt(self.guide, data, errors), too_large)
        return retried, check(retried, schema)


async def run_extraction(
    text: str, config: ExtractionConfig, *, build_model: ModelFactory, progress: Progress
) -> ExtractionResult:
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
    raise NotImplementedError  # Task 8


__all__ = [
    "WHOLE_DOCUMENT_TOKENS",
    "ExtractionConfig",
    "ExtractionFailed",
    "ExtractionResult",
    "run_extraction",
]
