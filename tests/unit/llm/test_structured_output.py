"""Tests for the structured-output wrapper shared by Agent + Extract."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel

from src.llm.structured_output import structured_invoke


async def test_plain_text_returns_string() -> None:
    """Plain text mode (no schema, no json_mode) returns the content string."""
    fake = MagicMock(spec=BaseChatModel)
    fake.ainvoke = AsyncMock(return_value=AIMessage(content="Hello, world!"))

    result = await structured_invoke(fake, [HumanMessage(content="hi")])
    assert result == "Hello, world!"


async def test_json_mode_parses_openai_shape() -> None:
    """json_mode=True with json_mode support: parse JSON and return dict."""
    fake = MagicMock(spec=BaseChatModel)

    # Mock with_structured_output to return a structured model
    structured_mock = AsyncMock()
    structured_mock.ainvoke = AsyncMock(return_value='{"answer": 42}')
    fake.with_structured_output = MagicMock(return_value=structured_mock)

    result = await structured_invoke(
        fake,
        [HumanMessage(content="give me JSON")],
        json_mode=True,
    )
    assert result == {"answer": 42}
    fake.with_structured_output.assert_called_once_with(
        dict,
        method="json_mode",  # pyright: ignore[reportUnknownArgumentType]
    )


async def test_json_mode_unparseable_returns_raw_string() -> None:
    """json_mode=True but unparseable JSON: return the raw text (OAB fallback)."""
    fake = MagicMock(spec=BaseChatModel)

    # Mock with_structured_output to return unparseable text
    structured_mock = AsyncMock()
    structured_mock.ainvoke = AsyncMock(return_value="not valid json {{{")
    fake.with_structured_output = MagicMock(return_value=structured_mock)

    result = await structured_invoke(
        fake,
        [HumanMessage(content="give me JSON")],
        json_mode=True,
    )
    assert result == "not valid json {{{"


async def test_json_mode_with_provider_fallback() -> None:
    """json_mode=True but provider doesn't support it: fall back to plain invoke."""
    fake = MagicMock(spec=BaseChatModel)

    # with_structured_output raises NotImplementedError
    fake.with_structured_output = MagicMock(side_effect=NotImplementedError("not supported"))

    # Plain ainvoke still works and returns JSON text
    fake.ainvoke = AsyncMock(return_value=AIMessage(content='{"value": 100}'))

    result = await structured_invoke(
        fake,
        [HumanMessage(content="give me JSON")],
        json_mode=True,
    )
    assert result == {"value": 100}


async def test_schema_uses_with_structured_output() -> None:
    """When a schema is passed, route through with_structured_output."""

    class Answer(BaseModel):
        value: int

    fake = MagicMock(spec=BaseChatModel)

    # Mock with_structured_output to return a structured model
    structured_mock = AsyncMock()
    expected_answer = Answer(value=42)
    structured_mock.ainvoke = AsyncMock(return_value=expected_answer)
    fake.with_structured_output = MagicMock(return_value=structured_mock)

    result = await structured_invoke(
        fake,
        [HumanMessage(content="give me JSON")],
        schema=Answer,
    )
    assert result == expected_answer
    fake.with_structured_output.assert_called_once_with(Answer)


# --- Anthropic method selection (ADR-0042) -------------------------------------


class _Verdict(BaseModel):
    result: bool
    confidence: float


def _anthropic(monkeypatch: pytest.MonkeyPatch, model: str) -> BaseChatModel:
    from src.config import get_settings
    from src.llm.providers import build_chat_model

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    get_settings.cache_clear()
    return build_chat_model(f"anthropic/{model}", token_limit=100, temperature=0.0)


def _bound_kwargs(structured: object) -> dict[str, object]:
    """The kwargs bound onto the model inside `model.with_structured_output(...)`."""
    first = structured.first  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    return dict(first.kwargs)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]


def _structured_for(monkeypatch: pytest.MonkeyPatch, model: str) -> object:
    from src.llm.structured_output import build_structured_model

    return build_structured_model(_anthropic(monkeypatch, model), _Verdict)


@pytest.mark.parametrize("model", ["claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"])
def test_claude_5_uses_json_schema(monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    """These models reject forced tool_choice; native structured outputs are used."""
    kwargs = _bound_kwargs(_structured_for(monkeypatch, model))
    assert "output_config" in kwargs
    assert "tool_choice" not in kwargs
    assert "tools" not in kwargs


@pytest.mark.parametrize(
    "model", ["claude-haiku-4-5-20251001", "claude-sonnet-4-5", "claude-opus-4-5"]
)
def test_claude_4_5_keeps_forced_tool_choice(monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    kwargs = _bound_kwargs(_structured_for(monkeypatch, model))
    assert kwargs.get("tool_choice") == {"type": "tool", "name": "_Verdict"}
    assert "output_config" not in kwargs


def test_claude_5_payload_carries_output_format(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.llm.structured_output import build_structured_model

    model = _anthropic(monkeypatch, "claude-sonnet-5-5")
    kwargs = _bound_kwargs(build_structured_model(model, _Verdict))
    payload = model._get_request_payload([HumanMessage("hi")], **kwargs)  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    fmt = payload["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert "result" in fmt["schema"]["properties"]
    assert "tool_choice" not in payload


def test_claude_4_5_payload_carries_tool_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.llm.structured_output import build_structured_model

    model = _anthropic(monkeypatch, "claude-haiku-4-5-20251001")
    kwargs = _bound_kwargs(build_structured_model(model, _Verdict))
    payload = model._get_request_payload([HumanMessage("hi")], **kwargs)  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    assert payload["tool_choice"]["type"] == "tool"
    assert "output_config" not in payload


def test_non_anthropic_models_use_the_default_method() -> None:
    from src.llm.structured_output import build_structured_model

    fake = MagicMock(spec=BaseChatModel)
    fake.with_structured_output = MagicMock(return_value="x")
    assert build_structured_model(fake, _Verdict) == "x"
    fake.with_structured_output.assert_called_once_with(_Verdict)


def test_anthropic_choice_literal_schema_converts_for_json_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Decision choice schema (a Literal) must convert for native structured output."""
    from typing import Literal

    from pydantic import create_model

    from src.llm.structured_output import build_structured_model

    opt: object = Literal["a", "b"]
    schema = create_model("ChoiceDecision", option=(opt, ...), confidence=(float, ...))
    kwargs = _bound_kwargs(
        build_structured_model(_anthropic(monkeypatch, "claude-sonnet-5-5"), schema)
    )
    assert kwargs["output_config"]["format"]["schema"]["properties"]["option"]  # pyright: ignore[reportIndexIssue]


def test_selection_sees_through_with_config_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    """build_chat_model wraps the model in a RunnableBinding when tracing is on."""
    from src.llm.structured_output import anthropic_model_name

    wrapped = _anthropic(monkeypatch, "claude-sonnet-5-5").with_config({"tags": ["composer"]})
    assert anthropic_model_name(wrapped) == "claude-sonnet-5-5"
    assert anthropic_model_name(MagicMock(spec=BaseChatModel)) is None


class _BlocksModel:
    """A Claude 5.x-like model: JSON mode unsupported, reply is thinking + text blocks."""

    def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
        raise NotImplementedError

    async def ainvoke(self, *_a: Any, **_kw: Any) -> AIMessage:
        return AIMessage(
            content=[
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": '{"total": 120}'},
            ]
        )


async def test_json_mode_flattens_thinking_then_text_reply() -> None:
    result = await structured_invoke(_BlocksModel(), [], json_mode=True)  # pyright: ignore[reportArgumentType]
    assert result == {"total": 120}


async def test_json_mode_returns_text_when_reply_is_not_json() -> None:
    class _Prose(_BlocksModel):
        async def ainvoke(self, *_a: Any, **_kw: Any) -> AIMessage:
            return AIMessage(content=[{"type": "text", "text": "no json here"}])

    result = await structured_invoke(_Prose(), [], json_mode=True)  # pyright: ignore[reportArgumentType]
    assert result == "no json here"


# --- Dict schemas without a top-level title -----------------------------------
# langchain-anthropic turns a dict schema into a function and needs its `title`
# as the name; without one it raises "Unsupported function" before any request.
# Designer users write schemas without a title (the Extract placeholder has
# none), and every Agent / Extract call with such a schema failed in production.

_UNTITLED: dict[str, Any] = {
    "type": "object",
    "properties": {"invoice_number": {"type": "string"}, "total": {"type": "number"}},
    "required": ["invoice_number", "total"],
}


@pytest.mark.parametrize("model", ["claude-sonnet-5-5", "claude-haiku-4-5-20251001"])
@pytest.mark.parametrize("include_raw", [False, True])
def test_untitled_dict_schema_builds_for_claude(
    monkeypatch: pytest.MonkeyPatch, model: str, include_raw: bool
) -> None:
    from src.llm.structured_output import build_structured_model

    chat = _anthropic(monkeypatch, model)
    structured = build_structured_model(chat, _UNTITLED, include_raw=include_raw)
    assert structured is not None


def test_untitled_dict_schema_reaches_the_claude_5_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.llm.structured_output import build_structured_model

    model = _anthropic(monkeypatch, "claude-sonnet-5-5")
    kwargs = _bound_kwargs(build_structured_model(model, _UNTITLED))
    payload = model._get_request_payload([HumanMessage("hi")], **kwargs)  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    fmt = payload["output_config"]["format"]
    assert set(fmt["schema"]["properties"]) == {"invoice_number", "total"}


def test_untitled_dict_schema_is_not_mutated(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.llm.structured_output import build_structured_model

    before = json.dumps(_UNTITLED, sort_keys=True)
    build_structured_model(_anthropic(monkeypatch, "claude-sonnet-5-5"), _UNTITLED)
    assert json.dumps(_UNTITLED, sort_keys=True) == before


def test_titled_dict_schema_keeps_its_title(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.llm.structured_output import build_structured_model

    model = _anthropic(monkeypatch, "claude-haiku-4-5-20251001")
    titled = {**_UNTITLED, "title": "Invoice"}
    kwargs = _bound_kwargs(build_structured_model(model, titled))
    assert kwargs.get("tool_choice") == {"type": "tool", "name": "Invoice"}
