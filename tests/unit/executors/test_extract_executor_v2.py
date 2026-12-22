from typing import Any

import pytest

from src.engine.progress import emit_node_progress
from src.engine.state import initial_state
from src.engine.workflow import ExtractNode
from src.executors import extract as extract_mod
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
