"""Bad Extract settings: a save warning, a run refusal, and `blocking` on the read model."""

from types import SimpleNamespace
from typing import Any

import pytest

from src.api._runnable import runnable_warnings
from src.api.workflows import (
    WorkflowWarning,
    _runnable_warning_models,  # pyright: ignore[reportPrivateUsage]
    _unknown_variable_warnings,  # pyright: ignore[reportPrivateUsage]
)
from src.engine.graph_builder import WorkflowValidationError, validate_workflow_runnable
from src.engine.workflow import Workflow
from tests.unit.extraction.test_config_check import make_workflow


def _row(wf: Workflow, **extra: Any) -> SimpleNamespace:
    return SimpleNamespace(
        name=wf.name,
        nodes=[n.model_dump(by_alias=True, mode="json") for n in wf.nodes],
        edges=[e.model_dump(by_alias=True, mode="json") for e in wf.edges],
        **extra,
    )


BAD_SCHEMA: dict[str, Any] = {"jsonSchema": {"type": "strnig"}}
MISMATCH: dict[str, Any] = {
    "jsonSchema": {"type": "object", "required": ["n"]},
    "exampleOutput": "{}",
}


def test_bad_schema_is_one_blocking_warning() -> None:
    (w,) = runnable_warnings(_row(make_workflow(**BAD_SCHEMA)))
    assert (w.code, w.blocking) == ("extract_config", True)


def test_bad_schema_refuses_to_run() -> None:
    with pytest.raises(WorkflowValidationError, match="schema"):
        validate_workflow_runnable(make_workflow(**BAD_SCHEMA))


def test_example_mismatch_still_runs() -> None:
    validate_workflow_runnable(make_workflow(**MISMATCH))


def _read_warnings(wf: Workflow) -> list[WorkflowWarning]:
    return _runnable_warning_models(_row(wf, is_production=False))


def test_read_model_carries_blocking() -> None:
    (bad,) = _read_warnings(make_workflow(**BAD_SCHEMA))
    (advice,) = _read_warnings(make_workflow(**MISMATCH))
    assert bad.blocking is True and advice.blocking is False
    assert bad.model_dump(by_alias=True)["blocking"] is True


def test_unknown_variable_warning_does_not_block() -> None:
    wf = make_workflow(instructions="use {{nope}}")
    warnings = _unknown_variable_warnings(_row(wf, is_production=True))
    assert warnings and all(w.blocking is False for w in warnings)


def test_dangling_ref_does_not_break_runnable_warnings() -> None:
    schema = {"type": "object", "properties": {"a": {"$ref": "#/$defs/missing"}}}
    row = _row(make_workflow(jsonSchema=schema, exampleOutput='{"a": 1}'))
    (w,) = runnable_warnings(row)
    assert w.blocking and w.code == "extract_config"
