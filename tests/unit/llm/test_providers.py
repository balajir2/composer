"""Tests for LLM provider dispatch."""

import pytest

from src.llm.providers import (
    MissingApiKeyError,
    UnsupportedProviderError,
    build_chat_model,
)


def test_anthropic_returns_chat_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_anthropic import ChatAnthropic  # pyright: ignore[reportMissingImports]

    model = build_chat_model("anthropic/claude-3-5-haiku-latest")
    assert isinstance(model, ChatAnthropic)


def test_openai_returns_chat_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_openai import ChatOpenAI  # pyright: ignore[reportMissingImports]

    model = build_chat_model("openai/gpt-5-nano")
    assert isinstance(model, ChatOpenAI)


def test_google_returns_chat_google(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_google_genai import (  # pyright: ignore[reportMissingImports]
        ChatGoogleGenerativeAI,
    )

    model = build_chat_model("google/gemini-2.0-flash")
    assert isinstance(model, ChatGoogleGenerativeAI)


def test_groq_returns_chat_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_groq import ChatGroq  # pyright: ignore[reportMissingImports]

    model = build_chat_model("groq/openai/gpt-oss-120b")
    assert isinstance(model, ChatGroq)


def test_deepseek_returns_openai_compatible_chat_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_openai import ChatOpenAI  # pyright: ignore[reportMissingImports]

    model = build_chat_model("deepseek/deepseek-chat")
    assert isinstance(model, ChatOpenAI)
    assert (
        str(model.openai_api_base).rstrip("/")  # pyright: ignore[reportAttributeAccessIssue]
        == "https://api.deepseek.com"
    )


def test_qwen_returns_openai_compatible_chat_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QWEN_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_openai import ChatOpenAI  # pyright: ignore[reportMissingImports]

    model = build_chat_model("qwen/qwen-plus")
    assert isinstance(model, ChatOpenAI)
    assert (
        str(model.openai_api_base).rstrip("/")  # pyright: ignore[reportAttributeAccessIssue]
        == "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    )


def test_unknown_provider_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    with pytest.raises(UnsupportedProviderError, match="cohere"):
        build_chat_model("cohere/command-r")


def test_missing_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    from src.config import get_settings

    get_settings.cache_clear()
    with pytest.raises(MissingApiKeyError, match="ANTHROPIC_API_KEY"):
        build_chat_model("anthropic/claude-3-5-haiku-latest")


def test_no_slash_defaults_to_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    """Matches OAB agent.ts:184-196: no '/' in model string defaults to openai."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    from langchain_openai import ChatOpenAI  # pyright: ignore[reportMissingImports]

    model = build_chat_model("gpt-5-nano")
    assert isinstance(model, ChatOpenAI)


def test_token_limit_passed_through(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()
    model = build_chat_model("anthropic/claude-3-5-haiku-latest", token_limit=500)
    assert model.max_tokens == 500  # type: ignore[attr-defined]


def _key(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "test-key")
    from src.config import get_settings

    get_settings.cache_clear()


_ANTHROPIC_MODELS = [
    "anthropic/claude-3-5-haiku-latest",
    "anthropic/claude-haiku-4-5-20251001",  # DEFAULT_MODEL (guardrails, agent, jira, mcp, decision)
    "anthropic/claude-sonnet-4-5",  # DEFAULT_BUILDER_MODEL
    "anthropic/claude-sonnet-5-5",
    "anthropic/claude-opus-4-5",
    "anthropic/claude-opus-5-5",
    "anthropic/claude-haiku-5-5",
    "anthropic/claude-fable-5-2",
]


def _assert_no_sampling(payload: dict[str, object]) -> None:
    extra_body = payload.get("extra_body")
    for name in ("temperature", "top_p", "top_k"):
        assert payload.get(name) is None, name
        if isinstance(extra_body, dict):
            assert name not in extra_body, f"extra_body.{name}"


@pytest.mark.parametrize("model_string", _ANTHROPIC_MODELS)
@pytest.mark.parametrize(
    "kwargs", [{}, {"temperature": 0.0, "token_limit": 10}], ids=["defaults", "guardrails"]
)
def test_anthropic_never_sends_sampling_params(
    monkeypatch: pytest.MonkeyPatch, model_string: str, kwargs: dict[str, object]
) -> None:
    """API 2026-10-21 rejects temperature/top_p/top_k (ADR-0042)."""
    from langchain_core.messages import HumanMessage

    _key(monkeypatch, "ANTHROPIC_API_KEY")
    model = build_chat_model(model_string, **kwargs)  # pyright: ignore[reportArgumentType]
    payload = model._get_request_payload([HumanMessage("hi")])  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    _assert_no_sampling(payload)  # pyright: ignore[reportUnknownArgumentType]


@pytest.mark.parametrize("model_string", _ANTHROPIC_MODELS)
def test_anthropic_strips_sampling_params_passed_as_extra(
    monkeypatch: pytest.MonkeyPatch, model_string: str
) -> None:
    from langchain_core.messages import HumanMessage

    _key(monkeypatch, "ANTHROPIC_API_KEY")
    model = build_chat_model(
        model_string,
        temperature=0.0,
        extra={"top_p": 0.5, "top_k": 3, "temperature": 0.2, "model_kwargs": {"top_k": 1}},
    )
    payload = model._get_request_payload([HumanMessage("hi")])  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    _assert_no_sampling(payload)  # pyright: ignore[reportUnknownArgumentType]


def test_openai_still_gets_temperature(monkeypatch: pytest.MonkeyPatch) -> None:
    _key(monkeypatch, "OPENAI_API_KEY")
    model = build_chat_model("openai/gpt-4o-mini", temperature=0.3)
    assert model.temperature == 0.3  # pyright: ignore[reportAttributeAccessIssue]


def test_google_still_gets_temperature(monkeypatch: pytest.MonkeyPatch) -> None:
    _key(monkeypatch, "GOOGLE_API_KEY")
    model = build_chat_model("google/gemini-2.5-flash", temperature=0.3)
    assert model.temperature == 0.3  # pyright: ignore[reportAttributeAccessIssue]
