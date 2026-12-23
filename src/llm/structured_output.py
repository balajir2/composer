"""Shared structured-output primitive for Agent (Phase 2) and Extract (Phase 4).

See ADR-0008; spec §6.
"""

import json
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from src.llm.messages import unwrap_message_content


def anthropic_model_name(chat_model: Any) -> str | None:
    """Model name when `chat_model` is (or wraps) a ChatAnthropic, else None."""
    from langchain_anthropic import ChatAnthropic

    candidate = chat_model
    for _ in range(5):  # unwrap RunnableBinding layers (with_config etc.)
        if isinstance(candidate, ChatAnthropic):
            return candidate.model
        candidate = getattr(candidate, "bound", None)
        if candidate is None:
            return None
    return None


DEFAULT_SCHEMA_TITLE = "structured_output"


def _with_title(schema: Any) -> Any:
    """A dict schema with a top-level title; other schemas unchanged.

    LangChain turns a dict schema into a function named after its `title` and
    refuses one without ("Unsupported function"), before any request is sent.
    Users write schemas without a title, so the model gets a titled copy; the
    caller's schema is not modified.
    """
    if not isinstance(schema, dict):
        return schema
    as_dict = cast("dict[str, Any]", schema)
    if as_dict.get("title"):
        return as_dict
    return {**as_dict, "title": DEFAULT_SCHEMA_TITLE}


def build_structured_model(
    chat_model: BaseChatModel, schema: Any, *, include_raw: bool = False
) -> Any:
    """Build the schema-bound runnable, choosing the method per model.

    Claude models that reject forced `tool_choice` (Sonnet 5.5, Opus 5.5,
    Fable 5.x in langchain-anthropic 1.7) would get an unforced tool call and
    can intermittently answer in prose, so they use Anthropic's native
    structured outputs (`json_schema`). Everything else keeps the default
    method (forced tool call for Claude 4.x, the provider default elsewhere).
    See ADR-0042.
    """
    extra: dict[str, Any] = {"include_raw": True} if include_raw else {}
    schema = _with_title(schema)
    name = anthropic_model_name(chat_model)
    if name is not None:
        # Private, but it is the library's own source of truth for this list.
        from langchain_anthropic.chat_models import (
            _supports_forced_tool_choice,  # pyright: ignore[reportPrivateUsage]
        )

        if not _supports_forced_tool_choice(name):
            return chat_model.with_structured_output(schema, method="json_schema", **extra)
    return chat_model.with_structured_output(schema, **extra)


async def structured_invoke(
    chat_model: BaseChatModel,
    messages: list[BaseMessage],
    *,
    schema: Any = None,
    json_mode: bool = False,
) -> Any:
    """Invoke `chat_model` and return a structured (or plain-text) result.

    Modes:
      - schema=None, json_mode=False  → plain text (str).
      - schema=None, json_mode=True   → with_structured_output(method="json_mode")
                                         then json.loads; fallback to raw text
                                         on parse failure (matches OAB).
      - schema=<pydantic|dict>        → with_structured_output(schema); Claude
                                         models without forced tool_choice use
                                         method="json_schema" (ADR-0042).
    """
    if schema is not None:
        structured = build_structured_model(chat_model, schema)
        return await structured.ainvoke(messages)  # pyright: ignore[reportAttributeAccessIssue]

    if json_mode:
        try:
            # OpenAI and similar providers support method="json_mode" via kwargs
            structured = chat_model.with_structured_output(dict, method="json_mode")  # pyright: ignore[reportUnknownArgumentType]
            result = await structured.ainvoke(messages)  # pyright: ignore[reportAttributeAccessIssue]
            if isinstance(result, str):
                try:
                    return json.loads(result)
                except json.JSONDecodeError:
                    return result
            return result
        except (NotImplementedError, ValueError, TypeError):
            # Provider doesn't support json_mode (e.g. Google schema-less):
            # fall back to plain invoke + best-effort json.loads.
            pass

    response = await chat_model.ainvoke(messages)
    raw_content: Any = getattr(response, "content", None)
    text = unwrap_message_content(raw_content) if raw_content is not None else str(response)
    if json_mode:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return text


__all__ = ["anthropic_model_name", "build_structured_model", "structured_invoke"]
