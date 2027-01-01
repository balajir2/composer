from typing import Any

import pytest

from src.extraction import runner
from src.extraction.calls import Reply, SchemaRejectedError
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
from tests.unit.extraction.conftest import ScriptedModel, factory, no_progress

SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["number"],
    "properties": {"number": {"type": "string", "pattern": "^INV-"}},
}


def _config(**overrides: Any) -> ExtractionConfig:
    base: dict[str, Any] = {
        "instructions": "Find the invoice number.",
        "schema": SCHEMA,
        "example": None,
        "model": "m",
        "assembly_model": "m",
        "mode": "whole",
        "pages_per_batch": 3,
        "max_pages": 500,
        "concurrency": 4,
    }
    return ExtractionConfig(**{**base, **overrides})


@pytest.fixture
def json_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict mode refused, so every call goes through the scripted model's text."""

    async def _refuse(*_a: Any, **_kw: Any) -> Reply:
        raise SchemaRejectedError("compiled grammar is too large")

    monkeypatch.setattr(runner, "ask_strict", _refuse)


async def test_whole_valid(json_only: None) -> None:
    model = ScriptedModel(['{"number": "INV-9"}'])
    result = await run_extraction(
        "Invoice INV-9", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.as_output()["data"] == {"number": "INV-9"}
    assert result.valid is True and result.mode == "whole"
    assert "schema too large for strict mode; checked after generation instead" in result.warnings


async def test_whole_invalid_is_retried_once_then_passed_on(json_only: None) -> None:
    model = ScriptedModel(['{"number": "X"}', '{"number": "Y"}'])
    result = await run_extraction(
        "doc", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.valid is False
    assert result.errors[0]["path"] == "/number"
    assert result.data == {"number": "Y"}
    assert "Problems" in model.prompts[1]


async def test_whole_retry_fixes_it(json_only: None) -> None:
    model = ScriptedModel(['{"number": "X"}', '{"number": "INV-1"}'])
    result = await run_extraction(
        "doc", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.valid is True and result.errors == []


async def test_no_schema_returns_free_json_and_is_valid() -> None:
    model = ScriptedModel(['{"anything": 1}'])
    result = await run_extraction(
        "doc", _config(schema=None), build_model=factory(model), progress=no_progress
    )
    assert result.data == {"anything": 1} and result.valid is True


async def test_strict_mode_used_when_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def _strict(_model: Any, _prompt: str, schema: dict[str, Any]) -> Reply:
        seen.append(schema)
        return Reply({"number": "INV-3"}, False)

    monkeypatch.setattr(runner, "ask_strict", _strict)
    result = await run_extraction(
        "doc", _config(), build_model=factory(object()), progress=no_progress
    )
    assert result.valid is True
    assert "pattern" not in seen[0]["properties"]["number"]  # the model copy, not the original


async def test_strict_not_retried_after_rejection(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def _refuse(*_a: Any, **_kw: Any) -> Reply:
        nonlocal calls
        calls += 1
        raise SchemaRejectedError("grammar")

    monkeypatch.setattr(runner, "ask_strict", _refuse)
    model = ScriptedModel(['{"number": "X"}', '{"number": "INV-1"}'])
    result = await run_extraction(
        "doc", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.valid is True
    assert calls == 1
    assert (
        result.warnings.count("schema too large for strict mode; checked after generation instead")
        == 1
    )


async def test_cut_off_reply_fails(json_only: None) -> None:
    model = ScriptedModel(['{"number": "INV-1"'], stop="max_tokens")
    with pytest.raises(ExtractionFailed, match="too large"):
        await run_extraction("doc", _config(), build_model=factory(model), progress=no_progress)


async def test_auto_picks_whole_below_the_cut_off(json_only: None) -> None:
    model = ScriptedModel(['{"number": "INV-1"}'])
    result = await run_extraction(
        "short", _config(mode="auto"), build_model=factory(model), progress=no_progress
    )
    assert result.mode == "whole"


async def test_unusable_schema_fails_before_any_model_call() -> None:
    model = ScriptedModel([])
    schema = {"type": "object", "properties": {"a": {"$ref": "#/$defs/missing"}}}
    with pytest.raises(ExtractionFailed, match="cannot be used"):
        await run_extraction(
            "text", _config(schema=schema), build_model=factory(model), progress=no_progress
        )
    assert model.prompts == []


async def test_a_reply_without_json_fails_with_a_plain_message(json_only: None) -> None:
    model = ScriptedModel(["I could not find anything."])
    with pytest.raises(ExtractionFailed, match="the model's reply was not JSON"):
        await run_extraction("text", _config(), build_model=factory(model), progress=no_progress)
