"""extract node executor.

LLM structured-output extraction. Reuses Phase 2's `structured_invoke`
so the same JSON-mode / schema logic backs both Agent JSON output and
Extract nodes.

See Phase 4a spec §10.
"""

import json
import logging
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from src.config import get_settings
from src.engine.context import get_current_langsmith
from src.engine.progress import emit_node_progress
from src.engine.state import WorkflowStateDict
from src.engine.workflow import ExtractNode
from src.executors.agent import ensure_model_available
from src.executors.base import register_executor
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
from src.llm import providers as _providers
from src.llm import structured_output as _so
from src.variable_substitution import PLACEHOLDER, resolve_template, substitute

logger = logging.getLogger(__name__)

DEFAULT_EXTRACT_MODEL = "anthropic/claude-haiku-4-5-20251001"
DEFAULT_DOCUMENT_MODEL = "anthropic/claude-sonnet-5-5"


class ExtractNodeError(RuntimeError):
    """Raised when extract receives empty input or the LLM response can't be parsed."""


def _coerce_to_dict(result: Any) -> Any:
    """Pull a dict out of structured_invoke's result (may be AIMessage)."""
    if isinstance(result, AIMessage):
        content = cast("str | list[Any]", result.content)  # pyright: ignore[reportUnknownMemberType]
        if isinstance(content, str):
            try:
                return json.loads(content)
            except (json.JSONDecodeError, ValueError):
                return content
        return content
    return result


@register_executor("extract")
class ExtractExecutor:
    def __init__(self, node: ExtractNode) -> None:
        self.node = node

    async def arun(self, state: WorkflowStateDict) -> dict[str, Any]:
        template = self.node.data.input_text or "{{lastOutput}}"
        input_text = substitute(template, state)
        if not input_text.strip():
            raise ExtractNodeError(f"extract node {self.node.id!r} has empty input")
        if self.node.data.output_shape != "v2":
            return await self._legacy(input_text)
        return await self._document(input_text, state)

    async def _document(self, text: str, state: WorkflowStateDict) -> dict[str, Any]:
        data = self.node.data
        example: Any = None
        if data.example_output and data.example_output.strip():
            try:
                example = json.loads(data.example_output)
            except json.JSONDecodeError as exc:
                raise ExtractNodeError(
                    f"extract node {self.node.id!r}: the example output is not valid JSON"
                ) from exc
        model = data.model or DEFAULT_DOCUMENT_MODEL
        settings = get_settings()
        config = ExtractionConfig(
            instructions=data.instructions or "",
            schema=data.json_schema,
            example=example,
            model=model,
            assembly_model=data.assembly_model or model,
            mode=data.document_mode,
            pages_per_batch=data.pages_per_batch,
            max_pages=settings.extract_max_pages,
            concurrency=settings.extract_read_concurrency,
            known_values=self._known_values(state),
        )
        langsmith = get_current_langsmith()

        # Refuse an admin-disabled model up front, as the Agent step does; otherwise it
        # fails inside every page batch. The legacy path does not check (unchanged).
        await ensure_model_available(config.model)
        if config.assembly_model != config.model:
            await ensure_model_available(config.assembly_model)

        def build_model(name: str) -> BaseChatModel:
            return _providers.build_chat_model(name, langsmith_config=langsmith)

        try:
            result = await run_extraction(
                text, config, build_model=build_model, progress=emit_node_progress
            )
        except ExtractionFailed as exc:
            raise ExtractNodeError(f"extract node {self.node.id!r}: {exc}") from exc
        output = result.as_output()
        return {
            "variables": {"lastOutput": output},
            "current_node_id": self.node.id,
            "node_results": {
                self.node.id: {
                    "node_id": self.node.id,
                    "status": "completed",
                    "input": {"input": text[:200]},
                    "output": output,
                }
            },
        }

    def _known_values(self, state: WorkflowStateDict) -> dict[str, Any]:
        known: dict[str, Any] = {}
        for path, template in (self.node.data.known_values or {}).items():
            value = resolve_template(template, state)
            # A placeholder with nothing behind it would put "{{file.sha256}}" into the
            # result as if it were the value; the point of a known value is that it is right.
            if isinstance(value, str) and PLACEHOLDER.search(value):
                raise ExtractNodeError(
                    f"extract node {self.node.id!r}: known value {path!r} has no value in "
                    f"this run ({template!r} did not resolve)"
                )
            known[path] = value
        return known

    async def _legacy(self, input_text: str) -> dict[str, Any]:
        chat_model = _providers.build_chat_model(
            self.node.data.model or DEFAULT_EXTRACT_MODEL,
            langsmith_config=get_current_langsmith(),
        )
        messages: list[BaseMessage] = [
            HumanMessage(content=f"Extract structured data from:\n\n{input_text}"),
        ]
        result = await _so.structured_invoke(
            chat_model,
            messages,
            schema=self.node.data.json_schema,
            json_mode=self.node.data.json_schema is None,
        )
        parsed = _coerce_to_dict(result)

        return {
            "variables": {"lastOutput": parsed},
            "current_node_id": self.node.id,
            "node_results": {
                self.node.id: {
                    "node_id": self.node.id,
                    "status": "completed",
                    "input": {"input": input_text[:200]},
                    "output": parsed,
                }
            },
        }


__all__ = ["DEFAULT_DOCUMENT_MODEL", "DEFAULT_EXTRACT_MODEL", "ExtractExecutor", "ExtractNodeError"]
