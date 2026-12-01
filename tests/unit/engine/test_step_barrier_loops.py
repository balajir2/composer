"""Loops and waiting steps (ADR-0040): paths through a loop's re-entry edge are not parallel.

A token that goes round a loop's re-entry edge starts the next iteration; it is
not a parallel path of the iteration that sent it. So a step fed both from
inside a loop body and from after the loop's exit takes those inputs as
alternatives: it runs once per arrival (once per iteration, plus once after
the exit), exactly as a step inside the loop runs once per iteration. It must
never wait for a body that may not run (zero iterations), which would skip it
silently.

`_while(id, bound)` runs the body `bound - 1` times (and zero times for 0 or 1).
"""

from typing import Any

import pytest

from src.engine.graph_builder import (
    WorkflowValidationError,
    analyze_barriers,
    collect_workflow_violations,
    find_barrier_problems,
    validate_workflow_runnable,
    validate_workflow_shape,
)
from src.engine.workflow import Workflow
from tests.unit.engine import test_join_barrier as tjb

_ed = tjb._ed  # pyright: ignore[reportPrivateUsage]
_n = tjb._n  # pyright: ignore[reportPrivateUsage]
_real = tjb._real  # pyright: ignore[reportPrivateUsage]
_run = tjb._run  # pyright: ignore[reportPrivateUsage]
_ss = tjb._ss  # pyright: ignore[reportPrivateUsage]
_wf = tjb._wf  # pyright: ignore[reportPrivateUsage]
_while = tjb._while  # pyright: ignore[reportPrivateUsage]

S = _n("s", "start")
END = _n("end", "end")

# iterations -> the `_while` bound that gives them
_BOUNDS = {0: 1, 1: 2, 3: 4}


def _plan(wf: Workflow, node_id: str) -> Any:
    return analyze_barriers({n.id: n for n in wf.nodes}, list(wf.edges)).plans.get(node_id)


def _body_side_exit(iterations: int) -> Workflow:
    """Shape A: w body -> u; u -> w (re-entry) and u -> M; w exit -> v -> M -> end."""
    return _wf(
        [S, _while("w", _BOUNDS[iterations]), _ss("u"), _ss("v"), _ss("M"), END],
        [
            _ed("s", "w"),
            _ed("w", "u", "body"),
            _ed("u", "w"),
            _ed("u", "M"),
            _ed("w", "v", "exit"),
            _ed("v", "M"),
            _ed("M", "end"),
        ],
    )


@pytest.mark.parametrize("iterations", list(_BOUNDS))
async def test_step_fed_from_a_loop_body_and_its_exit_runs_once_per_arrival(
    iterations: int,
) -> None:
    wf = _body_side_exit(iterations)
    plan = _plan(wf, "M")
    assert plan is not None and not plan.waits  # body and exit are alternatives
    assert {(p.node_id, p.code, p.blocking) for p in find_barrier_problems(wf)} == {
        ("M", "loop_repeats", False),
        ("end", "loop_repeats", False),
    }
    validate_workflow_runnable(wf)
    run = await _run(wf, thread=f"a{iterations}")
    counts = _real(run.counts)
    assert counts.get("u", 0) == iterations
    assert counts["v"] == 1
    # Never skipped: once per iteration from the body, once after the exit.
    assert counts["M"] == iterations + 1
    assert counts["end"] == iterations + 1
    assert run.paused == ()


def _body_fan_out_to_end(iterations: int) -> Workflow:
    """Shape B: w body -> p; p -> a -> w (re-entry); p -> b -> end; w exit -> end."""
    return _wf(
        [S, _while("w", _BOUNDS[iterations]), _ss("p"), _ss("a"), _ss("b"), END],
        [
            _ed("s", "w"),
            _ed("w", "p", "body"),
            _ed("p", "a"),
            _ed("a", "w"),
            _ed("p", "b"),
            _ed("b", "end"),
            _ed("w", "end", "exit"),
        ],
    )


@pytest.mark.parametrize("iterations", list(_BOUNDS))
def test_end_fed_once_per_iteration_from_a_loop_body_is_refused(iterations: int) -> None:
    """The End would finish once per iteration (and never wait for a body that may not run).
    Before ADR-0040 this shape was refused too (an End reachable by parallel paths)."""
    wf = _body_fan_out_to_end(iterations)
    violations = collect_workflow_violations(wf)
    assert len(violations) == 1
    assert violations[0].startswith("End node 'end' can be reached once per loop iteration")
    assert '"p"' in violations[0]
    with pytest.raises(WorkflowValidationError, match="once per loop iteration"):
        validate_workflow_shape(wf)


def test_end_after_a_loop_with_a_waiting_body_is_accepted() -> None:
    """A fan-out inside the loop body whose paths merge back into the loop: the End is reached
    only through the loop's exit, so it finishes once."""
    wf = _wf(
        [S, _while("w", 3), _ss("p"), _ss("a"), _ss("b"), _ss("m"), _ss("x"), END],
        [
            _ed("s", "w"),
            _ed("w", "p", "body"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "m"),
            _ed("b", "m"),
            _ed("m", "w"),
            _ed("w", "x", "exit"),
            _ed("x", "end"),
            _ed("s", "end"),
        ],
    )
    assert collect_workflow_violations(wf) == []


def _labelled(wf: Workflow, labels: dict[str, str]) -> Workflow:
    nodes = [n.model_dump(by_alias=True, mode="json") for n in wf.nodes]
    for n in nodes:
        if n["id"] in labels:
            n["data"]["label"] = labels[n["id"]]
    edges = [e.model_dump(by_alias=True, mode="json", exclude_none=True) for e in wf.edges]
    return _wf(nodes, edges)


def test_step_fed_from_a_loop_body_and_after_the_loop_warns_on_save() -> None:
    """Shape A runs M once per iteration plus once after the loop: allowed, but said on save,
    for M and for the End after it (which finishes as often)."""
    wf = _labelled(_body_side_exit(3), {"w": "Loop"})
    problems = {p.node_id: p for p in find_barrier_problems(wf)}
    assert set(problems) == {"M", "end"}
    assert all(p.code == "loop_repeats" and not p.blocking for p in problems.values())
    assert problems["M"].message == (
        'Step "M" runs once per loop iteration of "Loop" (w), plus once after the loop ends.'
    )
    assert problems["end"].message.startswith(
        'End "end" finishes once per loop iteration of "Loop" (w)'
    )
    validate_workflow_runnable(wf)  # a warning only


async def test_single_input_end_reached_once_per_iteration_warns_and_still_runs() -> None:
    """w body -> u; u -> w and u -> end2; w exit -> end. end2 finishes once per iteration, as
    before ADR-0040; not refused (live workflows may rely on it), but warned on save."""
    wf = _wf(
        [S, _while("w", 3), _ss("u"), END, _n("end2", "end")],
        [
            _ed("s", "w"),
            _ed("w", "u", "body"),
            _ed("u", "w"),
            _ed("u", "end2"),
            _ed("w", "end", "exit"),
        ],
    )
    assert collect_workflow_violations(wf) == []
    (problem,) = find_barrier_problems(wf)
    assert problem.code == "loop_repeats" and problem.node_id == "end2" and not problem.blocking
    assert problem.message.startswith('End "end2" finishes once per loop iteration of "w"')
    validate_workflow_runnable(wf)
    run = await _run(wf, thread="single-end")
    counts = _real(run.counts)
    assert counts["end2"] == counts["u"] == 2
    assert counts["end"] == 1


def test_a_loop_without_a_side_path_has_no_loop_warning() -> None:
    wf = _wf(
        [S, _while("w", 3), _ss("u"), END],
        [_ed("s", "w"), _ed("w", "u", "body"), _ed("u", "w"), _ed("w", "end", "exit")],
    )
    assert find_barrier_problems(wf) == []
