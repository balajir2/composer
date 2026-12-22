"""Run/publish gate shared by the API routes: a stored workflow must be runnable as drawn.

Saving a half-built canvas must succeed, so graph validation on save stays
lenient (see `collect_missing_branches`, `find_barrier_problems`). Starting an
execution, the external invoke, the file-trigger poller and publishing all call
`refuse_unrunnable` BEFORE they create anything, so a canvas with an
unconnected required branch or a step whose inputs cannot be waited for answers
422 with a user-facing message instead of becoming a failed run. Some warnings
(a parallel path that can finish without reaching a waiting step) only advise:
the canvas runs. An upgraded Extract step with an invalid schema or example
text blocks; an example that does not match its schema only advises.
"""

from typing import Any, Literal, NamedTuple

from fastapi import HTTPException, status

from src.engine.graph_builder import (
    WorkflowValidationError,
    find_barrier_problems,
    find_missing_branches,
    validate_workflow_runnable,
)
from src.engine.workflow import Workflow
from src.extraction.config_check import find_extract_config_problems


def parse_stored_workflow(row: Any) -> Workflow | None:
    """The engine workflow for a stored row, or None if it does not parse."""
    try:
        return Workflow.model_validate({"name": row.name, "nodes": row.nodes, "edges": row.edges})
    except ValueError:
        return None


class RunnableWarning(NamedTuple):
    """One problem with a stored canvas, shown on save."""

    node_id: str
    code: Literal[
        "missing_branch", "join_mixed_inputs", "join_lane_escapes", "loop_repeats", "extract_config"
    ]
    branch: str | None  # the unconnected branch for `missing_branch`, else None
    message: str
    # True: run, publish, promote, invoke and resume refuse the canvas.
    blocking: bool = True


def runnable_warnings(row: Any) -> list[RunnableWarning]:
    """Problems to show on save (empty = nothing to warn about).

    The blocking ones are exactly what `validate_workflow_runnable` adds on top
    of the structural rules, so a blocking warning shown on save is a refusal
    at run; the others only advise.
    """
    workflow = parse_stored_workflow(row)
    if workflow is None:
        return []
    return [
        *(
            RunnableWarning(m.node_id, "missing_branch", m.branch, m.message)
            for m in find_missing_branches(workflow)
        ),
        *(
            RunnableWarning(p.node_id, p.code, None, p.message, p.blocking)
            for p in find_barrier_problems(workflow)
        ),
        *(
            RunnableWarning(p.node_id, "extract_config", None, p.message, p.blocking)
            for p in find_extract_config_problems(workflow)
        ),
    ]


def blocking_warnings(row: Any) -> list[RunnableWarning]:
    """The `runnable_warnings` that stop the canvas running."""
    return [w for w in runnable_warnings(row) if w.blocking]


def refuse_unrunnable(workflow: Workflow) -> None:
    """422 with the user-facing message when the canvas cannot run as drawn."""
    try:
        validate_workflow_runnable(workflow)
    except WorkflowValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


def refuse_unrunnable_row(row: Any) -> None:
    """`refuse_unrunnable` for a stored row; a row that does not parse is left to fail in the run."""
    workflow = parse_stored_workflow(row)
    if workflow is not None:
        refuse_unrunnable(workflow)
