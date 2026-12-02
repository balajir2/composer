"""Tests for the guardrails executor."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.engine.state import initial_state
from src.engine.workflow import GuardrailsNode
from src.executors.guardrails import (
    GuardrailsExecutor,
    GuardrailsNodeError,
    GuardrailViolationError,
)


def _node(**data_overrides: Any) -> GuardrailsNode:
    data: dict[str, Any] = {"label": "GR"}
    data.update(data_overrides)
    return GuardrailsNode.model_validate(
        {
            "id": "gr",
            "type": "guardrails",
            "position": {"x": 0, "y": 0},
            "data": data,
        }
    )


class _FakeResponse:
    def __init__(self, content: str) -> None:
        self.content = content


def _stub_llm(responses: list[str]) -> MagicMock:
    """Stub LLM whose ainvoke returns the next response in `responses`."""
    responses_iter = iter(responses)
    llm = MagicMock()

    async def _ainvoke(messages: Any) -> _FakeResponse:
        return _FakeResponse(next(responses_iter))

    llm.ainvoke = AsyncMock(side_effect=_ainvoke)
    return llm


async def test_no_checks_enabled_returns_passed_true(monkeypatch: pytest.MonkeyPatch) -> None:
    """When nothing is enabled, executor returns passed=True without calling LLM."""
    from src.executors import guardrails as gr_mod

    called = {"n": 0}

    def _fake_build(*a: Any, **kw: Any) -> Any:
        called["n"] += 1
        return MagicMock()

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build)

    delta = await GuardrailsExecutor(_node()).arun(initial_state())
    assert delta["variables"]["_guardrails_result"]["passed"] is True
    assert delta["variables"]["_guardrails_result"]["checks_run"] == []
    assert delta["variables"]["_guardrails_result"]["message"] == "no checks configured"
    assert called["n"] == 0


async def test_single_check_no_violation(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    def _fake_build_chat_model(*a: Any, **kw: Any) -> MagicMock:
        return _stub_llm(["NO"])

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = "Hello world"
    delta = await GuardrailsExecutor(_node(piiEnabled=True)).arun(state)
    assert delta["variables"]["_guardrails_result"]["passed"] is True
    assert delta["variables"]["_guardrails_result"]["checks_run"] == ["pii"]
    # Pass-through guarantee: when checks pass, the executor must NOT
    # touch lastOutput — the upstream node's content flows through to
    # whatever comes next.  Without this, every guardrail in a chain
    # would clobber the actual content with its summary message.
    assert "lastOutput" not in delta["variables"]
    assert delta["variables"]["_guardrails_result"]["violations"] == []


async def test_single_check_violation_warn(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    def _fake_build_chat_model(*a: Any, **kw: Any) -> MagicMock:
        return _stub_llm(["YES"])

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = "Hello world"
    delta = await GuardrailsExecutor(_node(piiEnabled=True, actionOnViolation="warn")).arun(state)
    result = delta["variables"]["_guardrails_result"]
    assert result["passed"] is False
    assert result["violations"] == ["PII detected"]
    # Pass-through: lastOutput must NOT be overwritten — the upstream
    # node's content keeps flowing.  Branching on violations is via
    # `{{<node>.violations}}` (auto-aliased by events_wrapper) or
    # `{{_guardrails_result.violations}}`.
    assert "lastOutput" not in delta["variables"]


async def test_violation_block_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    def _fake_build_chat_model(*a: Any, **kw: Any) -> MagicMock:
        return _stub_llm(["YES"])

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = "Hello world"
    with pytest.raises(GuardrailViolationError):
        await GuardrailsExecutor(_node(piiEnabled=True, actionOnViolation="block")).arun(state)


async def test_multiple_checks_some_violate(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    # Order is (pii, moderation, jailbreak, hallucination) per _enabled_checks()
    def _fake_build_chat_model(*a: Any, **kw: Any) -> MagicMock:
        return _stub_llm(["NO", "YES", "NO"])

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = "Hello world"
    node = _node(piiEnabled=True, moderationEnabled=True, jailbreakEnabled=True)
    delta = await GuardrailsExecutor(node).arun(state)
    result = delta["variables"]["_guardrails_result"]
    assert result["passed"] is False
    assert result["checks_run"] == ["pii", "moderation", "jailbreak"]
    assert result["violations"] == ["harmful content detected"]


def _run(monkeypatch: pytest.MonkeyPatch, content: Any, **node_data: Any) -> Any:
    from src.executors import guardrails as gr_mod

    llm = MagicMock()
    llm.ainvoke = AsyncMock(return_value=_FakeResponse(content))

    def _build(*a: Any, **kw: Any) -> MagicMock:
        return llm

    monkeypatch.setattr(gr_mod, "build_chat_model", _build)
    state = initial_state()
    state["variables"]["lastOutput"] = "Hello"
    return GuardrailsExecutor(_node(piiEnabled=True, **node_data)).arun(state)


@pytest.mark.parametrize("action", ["warn", "block"])
@pytest.mark.parametrize(
    "content",
    [
        "Well, it depends...",
        "",
        "   ",
        [],
        [{"type": "thinking", "thinking": "YES it has an email"}],
        [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": ""}],
    ],
)
async def test_no_verdict_fails_the_node_instead_of_passing(
    monkeypatch: pytest.MonkeyPatch, content: Any, action: str
) -> None:
    """An unparseable or empty reply must never count as a pass (ADR-0042)."""
    with pytest.raises(GuardrailsNodeError, match="Guardrail check returned no verdict"):
        await _run(monkeypatch, content, actionOnViolation=action)


async def test_thinking_block_plus_text_yes_is_a_violation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = [
        {"type": "thinking", "thinking": "The text has no names... NO", "signature": "s"},
        {"type": "text", "text": "YES"},
    ]
    delta = await _run(monkeypatch, content)
    result = delta["variables"]["_guardrails_result"]
    assert result["passed"] is False
    assert result["violations"] == ["PII detected"]


async def test_text_block_no_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    content = [{"type": "thinking", "thinking": "YES?"}, {"type": "text", "text": "NO"}]
    delta = await _run(monkeypatch, content)
    assert delta["variables"]["_guardrails_result"]["passed"] is True


@pytest.mark.parametrize(
    ("content", "violated"),
    [
        ("NO", False),
        ("No.", False),
        ("yes", True),
        ("YES - it has an email", True),
        ("Checking the text for PII.\nYES", True),
        ("Checking the text for PII.\nNO", False),
    ],
)
async def test_verdict_parsing(
    monkeypatch: pytest.MonkeyPatch, content: str, violated: bool
) -> None:
    delta = await _run(monkeypatch, content)
    assert delta["variables"]["_guardrails_result"]["passed"] is (not violated)


async def test_token_limit_leaves_room_for_a_preamble(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    seen: dict[str, Any] = {}

    def _build(*a: Any, **kw: Any) -> MagicMock:
        seen.update(kw)
        return _stub_llm(["NO"])

    monkeypatch.setattr(gr_mod, "build_chat_model", _build)
    state = initial_state()
    state["variables"]["lastOutput"] = "Hello"
    await GuardrailsExecutor(_node(piiEnabled=True)).arun(state)
    assert seen["token_limit"] >= 64


async def test_llm_raises_wrapped_as_guardrails_node_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.executors import guardrails as gr_mod

    llm = MagicMock()
    llm.ainvoke = AsyncMock(side_effect=RuntimeError("llm boom"))

    def _fake_build_chat_model(*a: Any, **kw: Any) -> MagicMock:
        return llm

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = "Hello"
    with pytest.raises(GuardrailsNodeError, match="pii"):
        await GuardrailsExecutor(_node(piiEnabled=True)).arun(state)


async def test_last_output_precedence_over_input(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    captured_prompts: list[str] = []

    class _CapturingLLM:
        async def ainvoke(self, messages: list[Any]) -> _FakeResponse:
            human = messages[1]
            captured_prompts.append(human.content)
            return _FakeResponse("NO")

    def _fake_build_chat_model(*a: Any, **kw: Any) -> _CapturingLLM:
        return _CapturingLLM()

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["input"] = "INPUT_VAL"
    state["variables"]["lastOutput"] = "LAST_OUTPUT_VAL"
    await GuardrailsExecutor(_node(piiEnabled=True)).arun(state)

    assert "LAST_OUTPUT_VAL" in captured_prompts[0]
    assert "INPUT_VAL" not in captured_prompts[0]


async def test_falsy_last_output_not_replaced_by_input(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0-7 regression guard: `variables.get("lastOutput") or variables.get("input")`
    treats a deliberately falsy lastOutput (0, False, "", [], {}) the same
    as absent and silently falls back to `input` instead. lastOutput=0 is
    a legitimate value (e.g. a counter reaching zero) and must still win."""
    from src.executors import guardrails as gr_mod

    captured_prompts: list[str] = []

    class _CapturingLLM:
        async def ainvoke(self, messages: list[Any]) -> _FakeResponse:
            captured_prompts.append(messages[1].content)
            return _FakeResponse("NO")

    def _fake_build_chat_model(*a: Any, **kw: Any) -> _CapturingLLM:
        return _CapturingLLM()

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["input"] = "INPUT_FALLBACK"
    state["variables"]["lastOutput"] = 0
    await GuardrailsExecutor(_node(piiEnabled=True)).arun(state)

    assert "INPUT_FALLBACK" not in captured_prompts[0]
    assert "0" in captured_prompts[0]


async def test_non_string_input_coerced(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    captured_prompts: list[str] = []

    class _CapturingLLM:
        async def ainvoke(self, messages: list[Any]) -> _FakeResponse:
            captured_prompts.append(messages[1].content)
            return _FakeResponse("NO")

    def _fake_build_chat_model(*a: Any, **kw: Any) -> _CapturingLLM:
        return _CapturingLLM()

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = {"nested": "dict"}
    await GuardrailsExecutor(_node(piiEnabled=True)).arun(state)

    assert "nested" in captured_prompts[0]


async def test_executor_is_registered() -> None:
    import src.executors.guardrails  # noqa: F401  # pyright: ignore[reportUnusedImport]
    from src.executors.base import build_executor

    node = _node(piiEnabled=True)
    executor = build_executor(node)
    assert isinstance(executor, GuardrailsExecutor)


async def test_node_result_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.executors import guardrails as gr_mod

    def _fake_build_chat_model(*a: Any, **kw: Any) -> MagicMock:
        return _stub_llm(["NO"])

    monkeypatch.setattr(gr_mod, "build_chat_model", _fake_build_chat_model)

    state = initial_state()
    state["variables"]["lastOutput"] = "Hello"
    delta = await GuardrailsExecutor(_node(piiEnabled=True, actionOnViolation="warn")).arun(state)
    result = delta["node_results"]["gr"]
    assert result["status"] == "completed"
    assert result["input"]["checks_run"] == ["pii"]
    assert result["input"]["action_on_violation"] == "warn"
    assert result["output"]["passed"] is True
