from typing import Any

import pytest

from src.engine.progress import emit_node_progress
from src.engine.state import initial_state
from src.engine.workflow import ExtractNode
from src.executors import extract as extract_mod
from src.executors.agent import ModelUnavailableError
from src.executors.extract import ExtractExecutor, ExtractNodeError
from src.extraction.runner import ExtractionConfig, ExtractionFailed, ExtractionResult


def _node(**data: Any) -> ExtractNode:
    return ExtractNode.model_validate(
        {
            "id": "extract_1",
            "type": "extract",
            "position": {"x": 0, "y": 0},
            "data": {"label": "E", "outputShape": "v2", **data},
        }
    )


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    async def _run(text: str, config: ExtractionConfig, **kw: Any) -> ExtractionResult:
        seen["text"], seen["config"], seen["kw"] = text, config, kw
        return ExtractionResult({"n": 1}, True, [], [], "whole", 1, 1)

    monkeypatch.setattr(extract_mod, "run_extraction", _run)
    return seen


async def test_v2_output_shape(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["doc"] = "Invoice INV-1"
    delta = await ExtractExecutor(_node(input="{{doc}}")).arun(state)
    out = delta["node_results"]["extract_1"]["output"]
    assert out == {
        "data": {"n": 1},
        "valid": True,
        "errors": [],
        "warnings": [],
        "mode": "whole",
        "pages": {"total": 1, "read": 1},
    }
    assert delta["variables"]["lastOutput"] == out
    assert captured["text"] == "Invoice INV-1"


async def test_v2_config_from_step_and_settings(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    await ExtractExecutor(
        _node(
            instructions="Rules",
            exampleOutput='{"n": 0}',
            documentMode="pages",
            pagesPerBatch=5,
            jsonSchema={"type": "object"},
        )
    ).arun(state)
    config: ExtractionConfig = captured["config"]
    assert config.instructions == "Rules" and config.example == {"n": 0}
    assert config.mode == "pages" and config.pages_per_batch == 5
    assert config.model == "anthropic/claude-sonnet-5-5"
    assert config.assembly_model == config.model
    assert config.max_pages == 500 and config.concurrency == 4


async def test_v2_bad_example_fails_clearly(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    with pytest.raises(ExtractNodeError, match="example output"):
        await ExtractExecutor(_node(exampleOutput="{not json")).arun(state)


async def test_v2_empty_document_fails(captured: dict[str, Any]) -> None:
    with pytest.raises(ExtractNodeError, match="empty input"):
        await ExtractExecutor(_node(input="   ")).arun(initial_state())


async def test_runner_failure_becomes_node_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _run(*_a: Any, **_kw: Any) -> ExtractionResult:
        raise ExtractionFailed("none of the document's pages could be read")

    monkeypatch.setattr(extract_mod, "run_extraction", _run)
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    with pytest.raises(ExtractNodeError, match="none of the document's pages could be read"):
        await ExtractExecutor(_node()).arun(state)


async def test_progress_callable_is_emit_node_progress(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    await ExtractExecutor(_node()).arun(state)
    assert captured["kw"]["progress"] is emit_node_progress


@pytest.fixture
def availability(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record each model checked; models named 'bad/...' are unavailable."""
    checked: list[str] = []

    async def _ensure(model_string: str) -> None:
        checked.append(model_string)
        if model_string.startswith("bad/"):
            raise ModelUnavailableError(f"Model {model_string!r} is marked unavailable")

    monkeypatch.setattr(extract_mod, "ensure_model_available", _ensure)
    return checked


async def test_v2_unavailable_model_is_refused_before_running(
    captured: dict[str, Any], availability: list[str]
) -> None:
    ex = ExtractExecutor(_node(input="doc", model="bad/m"))
    with pytest.raises(ModelUnavailableError):
        await ex.arun(initial_state())
    assert "config" not in captured  # run_extraction never called


async def test_v2_unavailable_assembly_model_is_refused_before_running(
    captured: dict[str, Any], availability: list[str]
) -> None:
    ex = ExtractExecutor(_node(input="doc", model="ok/m", assemblyModel="bad/a"))
    with pytest.raises(ModelUnavailableError):
        await ex.arun(initial_state())
    assert availability == ["ok/m", "bad/a"]
    assert "config" not in captured


async def test_v2_available_models_run(captured: dict[str, Any], availability: list[str]) -> None:
    ex = ExtractExecutor(_node(input="doc", model="ok/m"))
    await ex.arun(initial_state())
    assert availability == ["ok/m"]  # same assembly model: checked once
    assert "config" in captured


async def test_legacy_path_never_checks_availability(
    monkeypatch: pytest.MonkeyPatch, availability: list[str]
) -> None:
    async def _legacy(self: ExtractExecutor, text: str) -> dict[str, Any]:
        return {}

    monkeypatch.setattr(ExtractExecutor, "_legacy", _legacy)
    node = ExtractNode.model_validate(
        {
            "id": "e",
            "type": "extract",
            "position": {"x": 0, "y": 0},
            "data": {"label": "E", "input": "doc", "model": "bad/m"},
        }
    )
    await ExtractExecutor(node).arun(initial_state())
    assert availability == []


async def test_v2_known_values_resolve_from_the_run(captured: dict[str, Any]) -> None:
    """Exact placeholders keep the value's type; mixed text is substituted as text."""
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    state["variables"]["file"] = {"name": "syllabus.pdf", "sha256": "a" * 64, "sizeBytes": 12}
    await ExtractExecutor(
        _node(
            knownValues={
                "document.file_name": "{{file.name}}",
                "document.size": "{{file.sizeBytes}}",
                "document.service": "Composer ({{file.name}})",
            }
        )
    ).arun(state)
    config: ExtractionConfig = captured["config"]
    assert config.known_values == {
        "document.file_name": "syllabus.pdf",
        "document.size": 12,
        "document.service": "Composer (syllabus.pdf)",
    }


async def test_v2_known_value_with_nothing_behind_it_fails(captured: dict[str, Any]) -> None:
    """A run started from the Run form has no `file` input: writing the literal
    "{{file.sha256}}" into the result as if it were the checksum would be worse."""
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    with pytest.raises(ExtractNodeError, match=r"known value 'document\.sha256' has no value"):
        await ExtractExecutor(_node(knownValues={"document.sha256": "{{file.sha256}}"})).arun(state)
    assert "config" not in captured
