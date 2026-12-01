"""Any step reached by parallel paths waits for all of them and runs once (ADR-0040).

The rule used to hold for Join steps only: every other step fired once per arriving path, so
it (and everything after it) ran twice. Now every executable step with two or more incoming
edges is planned: alternatives keep plain edges (a merge), parallel paths become a barrier.
Every shape here is compiled AND run on a real LangGraph graph.
"""

from collections import Counter
from typing import Any

import pytest
from langgraph.checkpoint.memory import MemorySaver

from src.engine.graph_builder import (
    AllOf,
    AnyOf,
    Arrival,
    analyze_barriers,
    build_graph,
    collect_workflow_violations,
    find_barrier_problems,
    validate_workflow_runnable,
)
from src.engine.workflow import Workflow
from tests.unit.engine import test_join_barrier as tjb

_ed = tjb._ed  # pyright: ignore[reportPrivateUsage]
_ie = tjb._ie  # pyright: ignore[reportPrivateUsage]
_n = tjb._n  # pyright: ignore[reportPrivateUsage]
_real = tjb._real  # pyright: ignore[reportPrivateUsage]
_run = tjb._run  # pyright: ignore[reportPrivateUsage]
_ss = tjb._ss  # pyright: ignore[reportPrivateUsage]
_ua = tjb._ua  # pyright: ignore[reportPrivateUsage]
_wf = tjb._wf  # pyright: ignore[reportPrivateUsage]
_while = tjb._while  # pyright: ignore[reportPrivateUsage]

S = _n("s", "start")
END = _n("end", "end")


def _plan(wf: Workflow, node_id: str) -> Any:
    nodes = {n.id: n for n in wf.nodes}
    return analyze_barriers(nodes, list(wf.edges)).plans.get(node_id)


def _channels(wf: Workflow) -> dict[str, set[str]]:
    """Barrier channel per target: target -> members."""
    graph = build_graph(wf, MemorySaver())
    out: dict[str, set[str]] = {}
    for name in graph.channels:
        if name.startswith("join:"):
            _, members, target = name.split(":")
            out[target] = set(members.split("+"))
    return out


async def _assert_runs_once(wf: Workflow, once: set[str], thread: str = "t") -> Any:
    assert collect_workflow_violations(wf) == []
    validate_workflow_runnable(wf)
    run = await _run(wf, thread=thread)
    counts = _real(run.counts)
    for node_id in once:
        assert counts.get(node_id) == 1, f"{node_id} ran {counts.get(node_id)}x: {counts}"
    assert run.paused == ()
    return run


# --- A plain step and an End reached by parallel paths -----------------------


def _plain_step_wf() -> Workflow:
    return _wf(
        [S, _ss("p"), _ss("a"), _ss("a2"), _ss("b"), _ss("m"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("a", "a2"),
            _ed("a2", "m"),
            _ed("p", "b"),
            _ed("b", "m"),
            _ed("m", "end"),
        ],
    )


async def test_plain_step_reached_by_parallel_paths_runs_once() -> None:
    wf = _plain_step_wf()
    assert _channels(wf) == {"m": {"a2", "b"}}
    run = await _assert_runs_once(wf, {"m", "end"})
    assert run.ran == {"p", "a", "a2", "b", "m"}


async def test_end_reached_by_parallel_paths_finishes_once() -> None:
    wf = _wf(
        [S, _ss("p"), _ss("a"), _ss("a2"), _ss("b"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("a", "a2"),
            _ed("a2", "end"),
            _ed("p", "b"),
            _ed("b", "end"),
        ],
    )
    assert _channels(wf) == {"end": {"a2", "b"}}
    run = await _assert_runs_once(wf, {"end"})
    assert set(run.values["final_outputs"]) == {"end"}


async def test_step_with_a_direct_and_a_longer_path_from_one_step_runs_once() -> None:
    """a -> b -> e and a -> e: a fans out, so e waits for both."""
    wf = _wf(
        [S, _ss("a"), _ss("b"), END],
        [_ed("s", "a"), _ed("a", "b"), _ed("a", "end"), _ed("b", "end")],
    )
    await _assert_runs_once(wf, {"end", "b"})


async def test_former_collision_before_a_join_now_waits_then_join_runs_once() -> None:
    """Used to be refused as `join_collision`: m now waits for a and b, then the Join for m and c."""
    wf = _wf(
        [S, _ss("p"), _ss("a"), _ss("b"), _ss("m"), _ss("c"), _ss("c2"), _n("j", "join"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("p", "c"),
            _ed("a", "m"),
            _ed("b", "m"),
            _ed("m", "j"),
            _ed("c", "c2"),
            _ed("c2", "j"),
            _ed("j", "end"),
        ],
    )
    assert find_barrier_problems(wf) == []
    assert _channels(wf) == {"m": {"a", "b"}, "j": {"m", "c2"}}
    run = await _assert_runs_once(wf, {"m", "j", "end"})
    assert run.ran == {"p", "a", "b", "m", "c", "c2"}


# --- Nesting ------------------------------------------------------------------


async def test_nested_fan_outs_each_wait_once() -> None:
    """p -> {a, b}; a -> {x, y} -> m (inner); m and b -> n (outer)."""
    wf = _wf(
        [S, _ss("p"), _ss("a"), _ss("x"), _ss("y"), _ss("y2"), _ss("m"), _ss("b"), _ss("n"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "x"),
            _ed("a", "y"),
            _ed("y", "y2"),
            _ed("x", "m"),
            _ed("y2", "m"),
            _ed("m", "n"),
            _ed("b", "n"),
            _ed("n", "end"),
        ],
    )
    assert _channels(wf) == {"m": {"x", "y2"}, "n": {"m", "b"}}
    await _assert_runs_once(wf, {"m", "n", "end"})


async def test_barrier_feeding_another_barrier_through_more_steps() -> None:
    """p -> {a, b, c}; a, b -> B; B -> x -> N; c -> N. The token leaving B still belongs to
    p's lanes a and b, so N must wait for it AND for c."""
    wf = _wf(
        [S, _ss("p"), _ss("a"), _ss("b"), _ss("c"), _ss("B"), _ss("x"), _ss("N"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("p", "c"),
            _ed("a", "B"),
            _ed("b", "B"),
            _ed("B", "x"),
            _ed("x", "N"),
            _ed("c", "N"),
            _ed("N", "end"),
        ],
    )
    assert _channels(wf) == {"B": {"a", "b"}, "N": {"x", "c"}}
    await _assert_runs_once(wf, {"B", "x", "N", "end"})


async def test_join_after_an_inner_join_and_more_steps_waits_for_every_path() -> None:
    """The same as above with Joins: the old analysis stopped at the inner Join and planned the
    outer one as a merge, so it ran twice."""
    wf = _wf(
        [
            S,
            _ss("p"),
            _ss("a"),
            _ss("b"),
            _ss("c"),
            _n("j1", "join"),
            _ss("x"),
            _n("j2", "join"),
            END,
        ],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("p", "c"),
            _ed("a", "j1"),
            _ed("b", "j1"),
            _ed("j1", "x"),
            _ed("x", "j2"),
            _ed("c", "j2"),
            _ed("j2", "end"),
        ],
    )
    await _assert_runs_once(wf, {"j1", "x", "j2", "end"})


@pytest.mark.parametrize("condition", ["True", "False"])
async def test_if_else_inside_a_lane(condition: str) -> None:
    """p -> {a, b}; a -> c (if): true -> x -> m, false -> m; b -> b2 -> m."""
    wf = _wf(
        [S, _ss("p"), _ss("a"), _ie("c", condition), _ss("x"), _ss("b"), _ss("b2"), _ss("m"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "c"),
            _ed("c", "x", "true"),
            _ed("x", "m"),
            _ed("c", "m", "false"),
            _ed("b", "b2"),
            _ed("b2", "m"),
            _ed("m", "end"),
        ],
    )
    run = await _assert_runs_once(wf, {"m", "end"})
    assert ("x" in run.ran) == (condition == "True")


async def test_while_body_with_a_fan_out_runs_the_waiting_step_once_per_iteration() -> None:
    wf = _wf(
        [S, _while("w", 3), _ss("p"), _ss("a"), _ss("a2"), _ss("b"), _ss("m"), END],
        [
            _ed("s", "w"),
            _ed("w", "p", "body"),
            _ed("p", "a"),
            _ed("a", "a2"),
            _ed("a2", "m"),
            _ed("p", "b"),
            _ed("b", "m"),
            _ed("m", "w"),
            _ed("w", "end", "exit"),
        ],
    )
    plan = _plan(wf, "w")
    assert plan is not None and not plan.waits  # loop re-entry stays an alternative
    assert _channels(wf) == {"m": {"a2", "b"}}
    run = await _run(wf)
    counts = _real(run.counts)
    assert counts["p"] >= 2
    assert counts["m"] == counts["p"] == counts["a2"] == counts["b"]
    assert counts["end"] == 1
    assert run.paused == ()


async def test_loop_header_reached_by_parallel_paths_waits_on_entry_only() -> None:
    """s -> {a, b} -> w (while); w body -> x -> w. Entry waits for a and b; re-entry does not."""
    wf = _wf(
        [S, _ss("a"), _ss("a2"), _ss("b"), _while("w", 3), _ss("x"), END],
        [
            _ed("s", "a"),
            _ed("a", "a2"),
            _ed("a2", "w"),
            _ed("s", "b"),
            _ed("b", "w"),
            _ed("w", "x", "body"),
            _ed("x", "w"),
            _ed("w", "end", "exit"),
        ],
    )
    plan = _plan(wf, "w")
    assert isinstance(plan.wait, AnyOf)
    run = await _assert_runs_once(wf, {"a2", "b", "end"})
    counts = _real(run.counts)
    assert counts["x"] >= 2
    assert counts["w"] == counts["x"] + 1


# --- Mixed parallel and alternative inputs: an internal wait is added --------


def _mixed_wf(condition: str) -> Workflow:
    """X (if): true -> A -> {B, C} -> N; false -> D -> N."""
    return _wf(
        [S, _ie("X", condition), _ss("A"), _ss("B"), _ss("B2"), _ss("C"), _ss("D"), _ss("N"), END],
        [
            _ed("s", "X"),
            _ed("X", "A", "true"),
            _ed("A", "B"),
            _ed("B", "B2"),
            _ed("B2", "N"),
            _ed("A", "C"),
            _ed("C", "N"),
            _ed("X", "D", "false"),
            _ed("D", "N"),
            _ed("N", "end"),
        ],
    )


def test_mixed_inputs_plan_waits_for_the_parallel_subset_only() -> None:
    plan = _plan(_mixed_wf("True"), "N")
    assert isinstance(plan.wait, AnyOf)
    parts = plan.wait.parts
    assert any(isinstance(p, AllOf) for p in parts)
    assert any(isinstance(p, Arrival) and p.edge.source == "D" for p in parts)
    assert find_barrier_problems(_mixed_wf("True")) == []


@pytest.mark.parametrize("condition", ["True", "False"])
async def test_mixed_inputs_step_runs_once_either_way(condition: str) -> None:
    wf = _mixed_wf(condition)
    run = await _assert_runs_once(wf, {"N", "end"})
    assert ("D" in run.ran) == (condition == "False")
    assert ("B2" in run.ran) == (condition == "True")


async def test_mixed_join_runs_once_and_hidden_wait_is_invisible() -> None:
    """The old `join_mixed_inputs` example on a Join: accepted now, internal node hidden."""
    from unittest.mock import AsyncMock, patch

    from src.engine.context import set_current_event_bus, set_current_execution_id
    from src.engine.events import ExecutionEvent

    wf = _wf(
        [
            S,
            _ie("c", "True"),
            _ss("f"),
            _ss("a"),
            _ss("a2"),
            _ss("b"),
            _ss("d"),
            _n("j", "join"),
            END,
        ],
        [
            _ed("s", "c"),
            _ed("c", "f", "true"),
            _ed("f", "a"),
            _ed("a", "a2"),
            _ed("f", "b"),
            _ed("a2", "j"),
            _ed("b", "j"),
            _ed("c", "d", "false"),
            _ed("d", "j"),
            _ed("j", "end"),
        ],
    )

    class _Store:
        def __init__(self) -> None:
            self.events: list[ExecutionEvent] = []

        async def append(self, event: ExecutionEvent) -> int:
            self.events.append(event)
            return len(self.events)

    store = _Store()
    set_current_execution_id("e1")
    set_current_event_bus(store)  # pyright: ignore[reportArgumentType]
    try:
        with patch("src.engine.events_wrapper.notify_execution_event", AsyncMock()):
            run = await _assert_runs_once(wf, {"j", "end"})
    finally:
        set_current_execution_id(None)
        set_current_event_bus(None)
    assert any(k.startswith("__join_lane__") for k in run.counts)  # the internal wait ran
    assert not any(str(e.payload.get("nodeId")).startswith("__join_lane__") for e in store.events)
    assert not any(k.startswith("__join_lane__") for k in run.values["node_results"])


@pytest.mark.parametrize("condition", ["True", "False"])
async def test_mixed_inputs_inside_a_parallel_lane(condition: str) -> None:
    """F0 -> {X, Z}; X (if): true -> A -> {B, C} -> N, false -> D -> N; Z -> N.
    N waits for Z and for (B and C) or D."""
    wf = _wf(
        [
            S,
            _ss("F0"),
            _ie("X", condition),
            _ss("A"),
            _ss("B"),
            _ss("C"),
            _ss("D"),
            _ss("Z"),
            _ss("Z2"),
            _ss("N"),
            END,
        ],
        [
            _ed("s", "F0"),
            _ed("F0", "X"),
            _ed("F0", "Z"),
            _ed("Z", "Z2"),
            _ed("Z2", "N"),
            _ed("X", "A", "true"),
            _ed("A", "B"),
            _ed("A", "C"),
            _ed("B", "N"),
            _ed("C", "N"),
            _ed("X", "D", "false"),
            _ed("D", "N"),
            _ed("N", "end"),
        ],
    )
    plan = _plan(wf, "N")
    assert isinstance(plan.wait, AllOf)
    await _assert_runs_once(wf, {"N", "end"}, thread=f"lane-{condition}")


# --- A path that can finish without reaching the waiting step: warn, run ----


def _ticket_wf() -> Workflow:
    return _wf(
        [
            S,
            {
                **_ss("fetch"),
                "data": {"label": "Fetch ticket", "stateKey": "ran_fetch", "stateValue": "yes"},
            },
            {**_ie("urgent", "False"), "data": {"label": "Is it urgent?", "condition": "False"}},
            _ss("page"),
            _ss("summary"),
            {
                **_ss("email"),
                "data": {
                    "label": "Send summary email",
                    "stateKey": "ran_email",
                    "stateValue": "yes",
                },
            },
            {**_n("done", "end"), "data": {"label": "Done"}},
            {**_n("end", "end"), "data": {"label": "End"}},
        ],
        [
            _ed("s", "fetch"),
            _ed("fetch", "urgent"),
            _ed("urgent", "page", "true"),
            _ed("page", "email"),
            _ed("urgent", "end", "false"),
            _ed("fetch", "summary"),
            _ed("summary", "email"),
            _ed("email", "done"),
        ],
    )


def test_lane_escape_is_a_warning_not_a_refusal() -> None:
    wf = _ticket_wf()
    (problem,) = find_barrier_problems(wf)
    assert problem.code == "join_lane_escapes"
    assert problem.node_id == "email"
    assert not problem.blocking
    assert problem.message == (
        'Step "Send summary email" (email) waits for every parallel path, but the path through '
        '"Is it urgent?" (urgent) can finish at "End" (end) without reaching it; when that happens '
        '"Send summary email" (email) will not run.'
    )
    validate_workflow_runnable(wf)  # runs
    build_graph(wf, MemorySaver())


async def test_lane_escape_run_completes_without_the_waiting_step() -> None:
    run = await _run(_ticket_wf())
    assert run.paused == ()
    counts = _real(run.counts)
    assert "email" not in counts and "done" not in counts
    assert counts["end"] == 1
    assert set(run.values["final_outputs"]) == {"end"}


# --- Non-decomposable inputs stay refused ------------------------------------


def test_inputs_that_cannot_be_expressed_as_nested_waits_are_refused() -> None:
    """A co-fire relation shaped like a path a-b-c-d (a/b, b/c, c/d parallel; every other pair
    alternatives) has no nesting of "wait for all" and "any one of" that fits it."""
    from src.engine.graph_builder import decompose_arrivals
    from src.engine.workflow import WorkflowEdge

    edges = [
        WorkflowEdge.model_validate({"id": f"e{i}", "source": f"s{i}", "target": "n"})
        for i in range(4)
    ]
    cofire = {(0, 1), (1, 2), (2, 3)}
    assert decompose_arrivals(edges, lambda i, j: (min(i, j), max(i, j)) in cofire) is None
    tree = decompose_arrivals(edges[:3], lambda i, j: {i, j} == {0, 1})
    assert tree == AnyOf((AllOf((Arrival(edges[0]), Arrival(edges[1]))), Arrival(edges[2])))


def test_counter_helper_ignores_hidden_nodes() -> None:
    assert _real(Counter({"__join_lane__x": 1, "a": 2})) == {"a": 2}


def test_user_approval_lane_still_relays() -> None:
    wf = _wf(
        [S, _ss("p"), _ua("ua"), _ss("ok"), _ss("b"), _ss("m"), END],
        [
            _ed("s", "p"),
            _ed("p", "ua"),
            _ed("ua", "ok", "approved"),
            _ed("ok", "m"),
            _ed("ua", "m", "rejected"),
            _ed("p", "b"),
            _ed("b", "m"),
            _ed("m", "end"),
        ],
    )
    (members,) = _channels(wf).values()
    assert "b" in members and len(members) == 2


def test_a_fan_out_inside_a_lane_with_its_own_end_is_not_an_escape() -> None:
    """a sends a token to m AND to end2: the lane through a always reaches m."""
    wf = _wf(
        [S, _ss("p"), _ss("a"), _ss("b"), _ss("m"), END, _n("end2", "end")],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "m"),
            _ed("a", "end2"),
            _ed("b", "m"),
            _ed("m", "end"),
        ],
    )
    assert find_barrier_problems(wf) == []


def _grid(rows: int, cols: int) -> Workflow:
    """Every step fans out right and down and is reached by two parallel paths."""
    nodes: list[dict[str, Any]] = [S]
    edges = [_ed("s", "g0_0")]
    for i in range(rows):
        for j in range(cols):
            nid = f"g{i}_{j}"
            nodes.append(_n(nid, "end") if (i, j) == (rows - 1, cols - 1) else _ss(nid))
            if i + 1 < rows:
                edges.append(_ed(nid, f"g{i + 1}_{j}"))
            if j + 1 < cols:
                edges.append(_ed(nid, f"g{i}_{j + 1}"))
    return _wf(nodes, edges)


def test_grid_at_the_size_cap_plans_quickly_without_false_warnings() -> None:
    """9x11 grid plus Start: 100 nodes / 179 edges, the size cap, with 80 waiting steps and
    every step a fan-out -- about the worst shape the cap allows. About 0.2 s locally and
    under 2 s with coverage tracing; the 8 s bound is a regression guard against the
    quadratic-in-pairs blow-up (the first version took 1.4 s uninstrumented), not a
    benchmark, so a slow CI runner does not flake."""
    import time

    from src.engine import graph_builder as gb

    rows, cols = 9, 11
    wf = _grid(rows, cols)
    assert (len(wf.nodes), len(wf.edges)) == (100, 179)
    gb._ANALYSIS_CACHE.clear()  # pyright: ignore[reportPrivateUsage]
    started = time.perf_counter()
    assert collect_workflow_violations(wf) == []
    assert find_barrier_problems(wf) == []
    assert time.perf_counter() - started < 8.0
    plans = gb._analyze_workflow(wf).plans  # pyright: ignore[reportPrivateUsage]
    assert len(plans) == (rows - 1) * (cols - 1)
    assert all(isinstance(p.wait, AllOf) for p in plans.values())


async def test_small_grid_of_fan_outs_runs_every_step_once() -> None:
    n = 4
    nodes: list[dict[str, Any]] = [S]
    edges = [_ed("s", "g0_0")]
    for i in range(n):
        for j in range(n):
            nid = f"g{i}_{j}"
            nodes.append(_n(nid, "end") if (i, j) == (n - 1, n - 1) else _ss(nid))
            if i + 1 < n:
                edges.append(_ed(nid, f"g{i + 1}_{j}"))
            if j + 1 < n:
                edges.append(_ed(nid, f"g{i}_{j + 1}"))
    run = await _assert_runs_once(
        _wf(nodes, edges), {f"g{i}_{j}" for i in range(n) for j in range(n)}
    )
    assert len(run.ran) == n * n - 1


def _tangled_wf() -> Workflow:
    """F fans out to two if/else steps c and d; their branches meet at N so that N's inputs
    co-fire like a path A1-A2-A3-B4 (A1/A2, A2/A3, A3/B4 in parallel, the rest alternatives)."""
    return _wf(
        [
            S,
            _ss("F"),
            _ie("c", "True"),
            _ie("d", "True"),
            _ss("A1"),
            _ss("A2"),
            _ss("A3"),
            _ss("B4"),
            _ss("N"),
            END,
        ],
        [
            _ed("s", "F"),
            _ed("F", "c"),
            _ed("F", "d"),
            _ed("c", "A1", "true"),
            _ed("c", "A3", "false"),
            _ed("d", "A2", "true"),
            _ed("d", "B4", "false"),
            _ed("A1", "N"),
            _ed("A2", "N"),
            _ed("A3", "N"),
            _ed("A3", "B4"),
            _ed("B4", "N"),
            _ed("N", "end"),
        ],
    )


def test_tangled_inputs_are_refused_at_run_but_save() -> None:
    from src.engine.graph_builder import WorkflowValidationError

    wf = _tangled_wf()
    assert collect_workflow_violations(wf) == []
    (problem,) = [p for p in find_barrier_problems(wf) if p.blocking]
    assert problem.code == "join_mixed_inputs"
    assert problem.node_id == "N"
    assert problem.message.startswith('Step "N" mixes parallel paths with alternative paths')
    with pytest.raises(WorkflowValidationError, match="mixes parallel paths"):
        validate_workflow_runnable(wf)
    with pytest.raises(WorkflowValidationError, match="mixes parallel paths"):
        build_graph(wf, MemorySaver())


def _escape_to_dead_end_wf() -> Workflow:
    """p -> {a, b}; a -> c (if): true -> m, false -> dead (a step with no successors);
    b -> m; m -> end. When c goes false, m never runs and no End finishes."""
    return _wf(
        [S, _ss("p"), _ss("a"), _ie("c", "False"), _ss("dead"), _ss("b"), _ss("m"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("a", "c"),
            _ed("c", "m", "true"),
            _ed("c", "dead", "false"),
            _ed("p", "b"),
            _ed("b", "m"),
            _ed("m", "end"),
        ],
    )


def test_lane_escape_to_a_dead_end_warns_that_no_end_finishes() -> None:
    (problem,) = find_barrier_problems(_escape_to_dead_end_wf())
    assert problem.code == "join_lane_escapes" and not problem.blocking
    assert problem.message.endswith(
        '"dead" is not an End step, so the run then finishes without an End and its output '
        "is the last step's result."
    )


async def test_lane_escape_to_a_dead_end_completes_with_the_last_steps_output() -> None:
    run = await _run(_escape_to_dead_end_wf())
    assert run.paused == ()
    assert run.values["final_outputs"] == {}  # no End finished
    assert "m" not in _real(run.counts)
    assert run.values["variables"]["lastOutput"] == "yes"  # what the executor stores as output
