from typing import Any

import pytest
from langchain_core.messages import AIMessage

from src.extraction import calls
from src.extraction.calls import (
    Reply,
    ReplyNotJsonError,
    SchemaRejectedError,
    ask_json,
    ask_strict,
    is_schema_rejection,
    parse_json_text,
)


def _returning(model: Any) -> Any:
    def _build(*_a: Any, **_kw: Any) -> Any:
        return model

    return _build


class _Http400(Exception):
    status_code = 400


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('Here:\n{"a": 1}\nDone.', {"a": 1}),
    ],
)
def test_parse_json_text(text: str, expected: Any) -> None:
    assert parse_json_text(text) == expected


def test_parse_json_text_rejects_prose() -> None:
    with pytest.raises(ReplyNotJsonError):
        parse_json_text("no json")


def test_schema_rejection_needs_a_400_that_names_the_schema() -> None:
    assert is_schema_rejection(_Http400("compiled grammar is too large"))
    assert not is_schema_rejection(_Http400("max_tokens too large"))
    assert not is_schema_rejection(RuntimeError("schema"))


class _TextModel:
    def __init__(self, content: Any, stop: str = "end_turn") -> None:
        self._reply = AIMessage(content=content, response_metadata={"stop_reason": stop})

    async def ainvoke(self, *_a: Any, **_kw: Any) -> AIMessage:
        return self._reply


async def test_ask_json_reads_text_blocks_and_reports_cut_off() -> None:
    reply = await ask_json(_TextModel([{"type": "text", "text": '{"a": 1}'}], "max_tokens"), "p")  # pyright: ignore[reportArgumentType]
    assert reply.data is None
    assert reply.truncated is True


async def test_ask_json_cut_off_reply_is_not_parsed() -> None:
    reply = await ask_json(_TextModel([{"type": "text", "text": '{"a": 1'}], "max_tokens"), "p")  # pyright: ignore[reportArgumentType]
    assert reply == Reply(None, True)


async def test_ask_strict_raises_schema_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Rejecting:
        async def ainvoke(self, *_a: Any, **_kw: Any) -> Any:
            raise _Http400("compiled grammar is too large")

    monkeypatch.setattr(calls, "build_structured_model", _returning(_Rejecting()))
    with pytest.raises(SchemaRejectedError):
        await ask_strict(object(), "p", {"type": "object"})  # pyright: ignore[reportArgumentType]


async def test_ask_strict_returns_parsed_and_raw_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Ok:
        async def ainvoke(self, *_a: Any, **_kw: Any) -> Any:
            raw = AIMessage(content="", response_metadata={"stop_reason": "end_turn"})
            return {"raw": raw, "parsed": {"a": 1}, "parsing_error": None}

    monkeypatch.setattr(calls, "build_structured_model", _returning(_Ok()))
    reply = await ask_strict(object(), "p", {"type": "object"})  # pyright: ignore[reportArgumentType]
    assert (reply.data, reply.truncated) == ({"a": 1}, False)


async def test_ask_strict_requests_the_raw_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _Ok:
        async def ainvoke(self, *_a: Any, **_kw: Any) -> Any:
            return {"raw": AIMessage(content=""), "parsed": {"a": 1}, "parsing_error": None}

    def _build(*_a: Any, **kw: Any) -> Any:
        seen.update(kw)
        return _Ok()

    monkeypatch.setattr(calls, "build_structured_model", _build)
    await ask_strict(object(), "p", {"type": "object"})  # pyright: ignore[reportArgumentType]
    assert seen["include_raw"] is True


async def test_ask_strict_falls_back_to_raw_text(monkeypatch: pytest.MonkeyPatch) -> None:
    class _NoParsed:
        async def ainvoke(self, *_a: Any, **_kw: Any) -> Any:
            raw = AIMessage(
                content=[{"type": "text", "text": '{"b": 2}'}],
                response_metadata={"stop_reason": "end_turn"},
            )
            return {"raw": raw, "parsed": None, "parsing_error": ValueError("x")}

    monkeypatch.setattr(calls, "build_structured_model", _returning(_NoParsed()))
    reply = await ask_strict(object(), "p", {"type": "object"})  # pyright: ignore[reportArgumentType]
    assert (reply.data, reply.truncated) == ({"b": 2}, False)
