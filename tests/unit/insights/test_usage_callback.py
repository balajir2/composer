"""UsageRecorder: records counts inside a run, never fails the model call."""

import logging
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from src.engine.context import (
    reset_current_node_id,
    set_current_execution_id,
    set_current_node_id,
    set_current_sessionmaker,
)
from src.insights import usage_callback
from src.insights.usage_callback import UsageRecorder


def _model(message: AIMessage) -> GenericFakeChatModel:
    model = GenericFakeChatModel(messages=iter([message]))
    model.callbacks = [UsageRecorder("openai", "gpt-test")]
    return model


def _usage(inp: int, out: int) -> dict[str, int]:
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _fake_write(sessionmaker: Any, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(usage_callback, "_write", _fake_write)
    return calls


@pytest.fixture
def in_run() -> Any:
    set_current_execution_id("exec-1")
    set_current_sessionmaker(object())  # type: ignore[arg-type]
    token = set_current_node_id("node-a")
    yield
    reset_current_node_id(token)
    set_current_execution_id(None)
    set_current_sessionmaker(None)


async def test_records_counts_with_node_inside_a_run(
    in_run: None, writes: list[dict[str, Any]]
) -> None:
    await _model(AIMessage(content="hi", usage_metadata=_usage(5, 7))).ainvoke("q")  # type: ignore[arg-type]
    assert writes == [
        {
            "execution_id": "exec-1",
            "node_id": "node-a",
            "provider": "openai",
            "model": "gpt-test",
            "input_tokens": 5,
            "output_tokens": 7,
        }
    ]


async def test_no_usage_metadata_writes_nothing(in_run: None, writes: list[dict[str, Any]]) -> None:
    await _model(AIMessage(content="hi")).ainvoke("q")
    assert writes == []


async def test_outside_a_run_writes_nothing(writes: list[dict[str, Any]]) -> None:
    await _model(AIMessage(content="hi", usage_metadata=_usage(1, 1))).ainvoke("q")  # type: ignore[arg-type]
    assert writes == []


async def test_a_failing_write_never_fails_the_call(
    in_run: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def _boom(sessionmaker: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(usage_callback, "_write", _boom)
    with caplog.at_level(logging.WARNING, logger="src.insights.usage_callback"):
        reply = await _model(AIMessage(content="ok", usage_metadata=_usage(2, 3))).ainvoke("q")  # type: ignore[arg-type]
    assert reply.content == "ok"
    assert any(r.exc_info is not None for r in caplog.records)


def test_build_chat_model_attaches_the_recorder(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import get_settings
    from src.llm.providers import build_chat_model

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    get_settings.cache_clear()
    try:
        model = build_chat_model("openai/gpt-4o-mini")
    finally:
        get_settings.cache_clear()
    recorders = [c for c in (model.callbacks or []) if isinstance(c, UsageRecorder)]  # type: ignore[union-attr]
    assert len(recorders) == 1
    assert (recorders[0].provider, recorders[0].model) == ("openai", "gpt-4o-mini")


def test_recorder_does_not_raise_errors_into_the_call() -> None:
    assert UsageRecorder("openai", "m").raise_error is False


async def test_malformed_usage_metadata_is_swallowed_and_logged(
    in_run: None, writes: list[dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    bad = AIMessage(content="ok")
    bad.usage_metadata = {"input_tokens": "not-a-number", "output_tokens": 1}  # type: ignore[typeddict-item]
    with caplog.at_level(logging.WARNING, logger="src.insights.usage_callback"):
        reply = await _model(bad).ainvoke("q")
    assert reply.content == "ok"
    assert writes == []
    assert any(r.exc_info is not None for r in caplog.records)


def test_sync_invoke_still_runs_the_async_handler(
    in_run: None, writes: list[dict[str, Any]]
) -> None:
    reply = _model(AIMessage(content="hi", usage_metadata=_usage(3, 4))).invoke("q")  # type: ignore[arg-type]
    assert reply.content == "hi"
    assert [(w["input_tokens"], w["output_tokens"]) for w in writes] == [(3, 4)]
