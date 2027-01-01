"""One model call for extraction: strict structured output, or plain JSON text."""

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage

from src.llm.messages import unwrap_message_content
from src.llm.structured_output import build_structured_model

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_SCHEMA_WORDS = ("grammar", "schema", "output_format", "output_config")
_CUT_OFF = {"max_tokens", "length", "MAX_TOKENS"}


class ReplyNotJsonError(ValueError):
    """The model's reply holds no JSON value."""


class SchemaRejectedError(RuntimeError):
    """The provider refused the schema itself (for example, too large for strict mode)."""


@dataclass(frozen=True)
class Reply:
    data: Any
    truncated: bool


def is_schema_rejection(exc: BaseException) -> bool:
    if getattr(exc, "status_code", None) != 400:
        return False
    text = str(exc).lower()
    return any(word in text for word in _SCHEMA_WORDS)


def parse_json_text(text: str) -> Any:
    """The JSON in a reply: the whole text, a fenced block, or the outermost {...}/[...]."""
    candidates = [text.strip()]
    candidates += [m.strip() for m in _FENCE.findall(text)]
    for opener, closer in (("{", "}"), ("[", "]")):
        first, last = text.find(opener), text.rfind(closer)
        if 0 <= first < last:
            candidates.append(text[first : last + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ReplyNotJsonError("the reply holds no JSON")


async def ask_json(model: BaseChatModel, prompt: str) -> Reply:
    message = await model.ainvoke([HumanMessage(content=prompt)])
    if _cut_off(message):
        return Reply(None, True)  # a cut-off reply is never usable, so it is not parsed
    return Reply(parse_json_text(unwrap_message_content(message.content)), False)


async def ask_strict(model: BaseChatModel, prompt: str, schema: dict[str, Any]) -> Reply:
    runnable = build_structured_model(model, schema, include_raw=True)
    try:
        out: Any = await runnable.ainvoke([HumanMessage(content=prompt)])
    except Exception as exc:
        if is_schema_rejection(exc):
            raise SchemaRejectedError(str(exc)) from exc
        raise
    raw = out["raw"]
    truncated = _cut_off(raw)
    parsed = out.get("parsed")
    if parsed is None and not truncated:
        parsed = parse_json_text(unwrap_message_content(raw.content))
    return Reply(parsed, truncated)


def _cut_off(message: Any) -> bool:
    meta: dict[str, Any] = getattr(message, "response_metadata", None) or {}
    return meta.get("stop_reason") in _CUT_OFF or meta.get("finish_reason") in _CUT_OFF


__all__ = [
    "Reply",
    "ReplyNotJsonError",
    "SchemaRejectedError",
    "ask_json",
    "ask_strict",
    "is_schema_rejection",
    "parse_json_text",
]
