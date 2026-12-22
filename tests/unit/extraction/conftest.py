"""A scripted chat model for extraction tests: replies are queued per call."""

from typing import Any

from langchain_core.messages import AIMessage

from src.extraction.runner import ModelFactory


class ScriptedModel:
    """Answers `ainvoke` from a queue of texts; records every prompt it saw."""

    def __init__(self, replies: list[str], *, stop: str = "end_turn") -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.stop = stop

    async def ainvoke(self, messages: Any, *_a: Any, **_kw: Any) -> AIMessage:
        self.prompts.append(messages[0].content)
        if not self.replies:
            raise AssertionError("ScriptedModel ran out of replies")
        text = self.replies.pop(0)
        if text == "RAISE":
            raise RuntimeError("provider error")
        return AIMessage(
            content=[{"type": "text", "text": text}],
            response_metadata={"stop_reason": self.stop},
        )


async def no_progress(_message: str) -> None:
    return None


def factory(model: Any) -> ModelFactory:
    """A model factory that always hands back `model`."""

    def _build(_name: str) -> Any:
        return model

    return _build
