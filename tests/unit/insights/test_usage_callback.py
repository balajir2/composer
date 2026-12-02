"""UsageRecorder: records counts inside a run, never fails the model call."""

import asyncio
import logging
import time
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
from src.warn_throttle import WarnThrottle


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
    # Only proves the counting path runs on a sync .invoke. With a real engine the pooled psycopg
    # connections belong to the main loop, so a sync-path write would fail and be logged; nothing
    # in src calls a chat model synchronously.
    reply = _model(AIMessage(content="hi", usage_metadata=_usage(3, 4))).invoke("q")  # type: ignore[arg-type]
    assert reply.content == "hi"
    assert [(w["input_tokens"], w["output_tokens"]) for w in writes] == [(3, 4)]


async def test_a_hung_write_is_bounded_and_never_stalls_the_call(
    in_run: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def _hang(sessionmaker: Any, **kwargs: Any) -> None:
        await asyncio.sleep(10)

    monkeypatch.setattr(usage_callback, "_write", _hang)
    monkeypatch.setattr(usage_callback, "_WRITE_TIMEOUT_SECONDS", 0.05)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="src.insights.usage_callback"):
        reply = await _model(AIMessage(content="ok", usage_metadata=_usage(2, 3))).ainvoke("q")  # type: ignore[arg-type]
    assert time.monotonic() - started < 1
    assert reply.content == "ok"
    assert len([r for r in caplog.records if r.exc_info is not None]) == 1


def test_build_chat_model_adds_the_recorder_to_a_callback_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.callbacks import BaseCallbackManager

    from src.config import get_settings
    from src.llm import providers

    raw = GenericFakeChatModel(messages=iter([]))
    raw.callbacks = BaseCallbackManager(handlers=[])

    def _fake_build(*args: Any, **kwargs: Any) -> GenericFakeChatModel:
        return raw

    monkeypatch.setattr(providers, "_build_raw_chat_model", _fake_build)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    get_settings.cache_clear()
    try:
        model = providers.build_chat_model("openai/gpt-4o-mini")
    finally:
        get_settings.cache_clear()
    assert isinstance(model.callbacks, BaseCallbackManager)
    assert [h for h in model.callbacks.handlers if isinstance(h, UsageRecorder)]


def test_llm_usage_ids_is_none_without_a_test_database(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests._llm_usage_reset import llm_usage_ids

    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    assert asyncio.run(llm_usage_ids()) is None


async def test_consecutive_failures_log_one_warning_with_traceback(
    in_run: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def _boom(sessionmaker: Any, **kwargs: Any) -> None:
        raise RuntimeError("pool exhausted")

    monkeypatch.setattr(usage_callback, "_write", _boom)
    monkeypatch.setattr(usage_callback, "_FAILURE_WARNINGS", WarnThrottle(interval_seconds=900))
    with caplog.at_level(logging.WARNING, logger="src.insights.usage_callback"):
        for _ in range(2):
            await _model(AIMessage(content="ok", usage_metadata=_usage(1, 1))).ainvoke("q")  # type: ignore[arg-type]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and warnings[0].exc_info is not None


@pytest.fixture(autouse=True)
def _fresh_failure_throttle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usage_callback, "_FAILURE_WARNINGS", WarnThrottle(interval_seconds=900))


def test_usage_from_result_reads_anthropic_sdk2_usage_shape() -> None:
    """langchain-anthropic 1.7 + SDK 2.x still yields input/output via usage_metadata."""
    from anthropic.types import Usage
    from langchain_anthropic.chat_models import (  # pyright: ignore[reportMissingImports]
        _create_usage_metadata,  # pyright: ignore[reportPrivateUsage]
    )
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    from src.insights.usage_callback import usage_from_result

    meta = _create_usage_metadata(Usage(input_tokens=11, output_tokens=7))
    result = LLMResult(
        generations=[[ChatGeneration(message=AIMessage(content="x", usage_metadata=meta))]]
    )
    assert usage_from_result(result) == (11, 7)
