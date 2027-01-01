"""Flatten LangChain message content into plain text (shared by executors and LLM helpers)."""

from typing import Any, cast


def unwrap_message_content(content: Any) -> str:
    """Flatten LangChain `BaseMessage.content` into a clean string.

    Anthropic and other providers return content blocks
    (`[{type: "text", text: ...}, {type: "thinking", ...}, ...]`) when
    extended thinking, signed-tool-use, or vision is in play.  The
    pre-fix code stringified the whole list, leaking
    ``[{'type': 'text', 'text': '...', 'extras': {...}}]`` into the
    workflow output and forcing every external caller to parse a
    Python repr.

    Walk the list, keep only `text`-type blocks, join their text
    (preserving order), and return.  Non-text blocks (thinking,
    tool_use, image) are dropped because callers asked for the
    assistant's textual answer; the metadata isn't part of that.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in cast("list[Any]", content):
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                block = cast("dict[str, Any]", block)
                if block.get("type") == "text":
                    # Both LangChain (`type` field) and OpenAI vision
                    # (`type: "text"`) wrap text the same way.
                    text_value = block.get("text", "")
                    if isinstance(text_value, str):
                        parts.append(text_value)
        return "\n".join(p for p in parts if p)
    # Anything else (None, dict, etc.) — fall back to str() so we
    # never propagate a non-string to a downstream node that's
    # expecting text.
    return str(content) if content is not None else ""


__all__ = ["unwrap_message_content"]
