"""Known values: fields the run already knows, written over the model's guess."""

from typing import Any

import pytest

from src.extraction import runner
from src.extraction.calls import Reply, SchemaRejectedError
from src.extraction.known_values import KnownValueError, apply_known_values, path_problem
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
from tests.unit.extraction.conftest import ScriptedModel, factory, no_progress

SHA = "a" * 64
SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["document", "rows"],
    "properties": {
        "document": {
            "type": "object",
            "required": ["file_name", "sha256"],
            "properties": {
                "file_name": {"type": "string"},
                "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            },
        },
        "rows": {"type": "array"},
    },
}


def _config(**overrides: Any) -> ExtractionConfig:
    base: dict[str, Any] = {
        "instructions": "Read the rows.",
        "schema": SCHEMA,
        "example": None,
        "model": "m",
        "assembly_model": "m",
        "mode": "whole",
        "pages_per_batch": 3,
        "max_pages": 500,
        "concurrency": 4,
        "known_values": {"document.file_name": "syllabus.pdf", "document.sha256": SHA},
    }
    return ExtractionConfig(**{**base, **overrides})


@pytest.fixture
def json_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _refuse(*_a: Any, **_kw: Any) -> Reply:
        raise SchemaRejectedError("compiled grammar is too large")

    monkeypatch.setattr(runner, "ask_strict", _refuse)


async def test_known_values_replace_the_models_guess_before_the_check(json_only: None) -> None:
    """The real failure: the model wrote "UNKNOWN" and an all-zero checksum. Without
    known values that fails the schema (or, worse, passes with a fake value)."""
    guess = '{"document": {"file_name": "UNKNOWN", "sha256": "' + "0" * 64 + '"}, "rows": [1]}'
    model = ScriptedModel([guess])
    result = await run_extraction(
        "doc", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.data == {"document": {"file_name": "syllabus.pdf", "sha256": SHA}, "rows": [1]}
    assert result.valid is True
    assert len(model.prompts) == 1  # no repair call was needed


async def test_known_values_make_a_result_valid_that_lacked_the_fields(json_only: None) -> None:
    model = ScriptedModel(['{"rows": []}'])
    result = await run_extraction(
        "doc", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.valid is True
    assert result.data["document"] == {"file_name": "syllabus.pdf", "sha256": SHA}


async def test_known_values_also_apply_to_the_repaired_reply(json_only: None) -> None:
    model = ScriptedModel(['{"rows": "oops"}', '{"rows": [2], "document": {"sha256": "x"}}'])
    result = await run_extraction(
        "doc", _config(), build_model=factory(model), progress=no_progress
    )
    assert result.valid is True
    assert result.data["document"]["sha256"] == SHA


async def test_known_values_apply_in_page_by_page_mode(json_only: None) -> None:
    text = "=== PAGE 1 OF 2 ===\nrow a\n\n=== PAGE 2 OF 2 ===\nrow b"
    model = ScriptedModel(['{"rows": ["a"]}', '{"rows": ["b"]}', '{"rows": ["a", "b"]}'])
    result = await run_extraction(
        text,
        _config(mode="pages", pages_per_batch=1, concurrency=1),
        build_model=factory(model),
        progress=no_progress,
    )
    # Two page reads, then the assembly: the known values land on the assembled result.
    assert len(model.prompts) == 3
    assert result.valid is True
    assert result.data == {
        "rows": ["a", "b"],
        "document": {"file_name": "syllabus.pdf", "sha256": SHA},
    }


async def test_without_a_schema_known_values_are_still_applied() -> None:
    model = ScriptedModel(['{"rows": []}'])
    result = await run_extraction(
        "doc", _config(schema=None), build_model=factory(model), progress=no_progress
    )
    assert result.data["document"]["sha256"] == SHA


async def test_a_path_through_a_list_fails_the_extraction(json_only: None) -> None:
    model = ScriptedModel(['{"document": ["not", "an", "object"], "rows": []}'])
    with pytest.raises(ExtractionFailed, match="'document' is list"):
        await run_extraction("doc", _config(), build_model=factory(model), progress=no_progress)


def test_apply_does_not_change_the_models_data() -> None:
    data: dict[str, Any] = {"document": {"file_name": "x"}, "rows": [1]}
    out = apply_known_values(data, {"document.file_name": "y", "meta.at": 3})
    assert out == {"document": {"file_name": "y"}, "rows": [1], "meta": {"at": 3}}
    assert data == {"document": {"file_name": "x"}, "rows": [1]}


def test_apply_needs_an_object_result() -> None:
    with pytest.raises(KnownValueError, match="JSON object"):
        apply_known_values([1, 2], {"a": 1})
    assert apply_known_values([1, 2], {}) == [1, 2]


@pytest.mark.parametrize("path", ["", "  ", "document.", ".sha256", "a..b"])
def test_bad_paths_are_named(path: str) -> None:
    assert path_problem(path) is not None


def test_good_paths_pass() -> None:
    assert path_problem("document.sha256") is None
    assert path_problem("file_name") is None
