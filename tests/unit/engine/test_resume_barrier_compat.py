"""Resume recompiles the LIVE workflow. A paused run's Join barrier progress is stored under a
channel name derived from the lanes, so an edit that changes the lanes while the run is paused
cannot be carried over: the resume must fail closed (never run, never complete), while an
edit that only reorders edges resumes normally. Real graph and saver, no database."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from langgraph.checkpoint.memory import MemorySaver

from src.engine import langgraph_executor as lge_mod
from src.engine.graph_builder import build_graph
from src.engine.langgraph_executor import LangGraphExecutor
from src.engine.state import initial_state
from src.engine.workflow import Workflow
from tests.unit.engine.test_join_barrier import _ed, _n, _ss, _ua  # pyright: ignore[reportPrivateUsage]
from tests.unit.execution_fakes import FakeExecutions, make_row

S = _n("s", "start")
END = _n("end", "end")
J = _n("j", "join")

NODES = [S, _ss("p"), _ss("x1"), _ua("ua"), _ss("ok"), _ss("b"), J, END]
EDGES = [
    _ed("s", "p"),
    _ed("p", "x1"),
    _ed("x1", "ua"),
    _ed("ua", "ok", "approved"),
    _ed("ok", "j"),
    _ed("ua", "j", "rejected"),
    _ed("p", "b"),
    _ed("b", "j"),
    _ed("j", "end"),
]


async def _paused_then_resume(
    monkeypatch: pytest.MonkeyPatch, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> tuple[FakeExecutions, MemorySaver]:
    """Pause the original canvas at its approval, then resume against `nodes`/`edges`."""
    saver = MemorySaver()
    original = Workflow.model_validate({"name": "T", "nodes": NODES, "edges": EDGES})
    graph = build_graph(original, saver)
    config: Any = {"configurable": {"thread_id": "t1"}}
    await graph.ainvoke(initial_state("x"), config)
    assert (await graph.aget_state(config)).next == ("ua",)

    fake = FakeExecutions(monkeypatch, make_row(workflow_id="wf1", user_id="dev", input=None))
    monkeypatch.setattr(
        "src.db.repos.workflows.get",
        AsyncMock(return_value=SimpleNamespace(id="wf1", name="n", nodes=nodes, edges=edges)),
    )
    monkeypatch.setattr(lge_mod, "notify_execution_event", AsyncMock())
    executor = LangGraphExecutor(sessionmaker=fake.sessionmaker, checkpointer=saver)
    await executor.resume("ex1", "approved", attempt_id="attempt-1")
    return fake, saver


async def test_reordered_edges_resume_and_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    fake, _ = await _paused_then_resume(monkeypatch, NODES, EDGES[::-1])
    assert [u["status"] for u in fake.updates] == ["completed"]
    assert fake.updates[0]["output"] is not None or fake.updates[0].get("node_results")


@pytest.mark.parametrize("change", ["edge_added", "edge_removed"])
async def test_lane_change_while_paused_fails_closed(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    if change == "edge_added":
        nodes = [*NODES, _ss("extra")]
        edges = [*EDGES, _ed("p", "extra"), _ed("extra", "j")]
    else:
        # The parallel lane through b is deleted: the Join becomes a plain merge.
        nodes = [n for n in NODES if n["id"] != "b"]
        edges = [e for e in EDGES if "b" not in (e["source"], e["target"])]
    fake, _ = await _paused_then_resume(monkeypatch, nodes, edges)
    assert [u["status"] for u in fake.updates] == ["failed"]
    update = fake.updates[0]
    assert update["failure_code"] == "checkpoint_incompatible"
    assert update["attempt_id"] == "attempt-1"
    assert "start a new run" in update["error"].lower()


# --- Runs paused before ADR-0040 (only Joins waited) --------------------------
#
# Before ADR-0040 a plain step reached by parallel paths had plain edges: every
# arriving path triggered it. Such a run resumes on the new wiring, where that
# step waits for all of its paths. Whatever the old wiring already did cannot be
# replayed into the new barrier, so the resume must either carry on correctly
# (nothing reached the step yet) or fail with a specific message, never run the
# step early, twice, or leave it silently waiting forever.


def _old_build(monkeypatch: pytest.MonkeyPatch) -> Any:
    """`build_graph` as it wired a canvas without Joins before ADR-0040: plain edges only."""
    from src.engine import graph_builder as gb

    def only_joins(nodes: Any, edges: Any) -> gb.BarrierAnalysis:
        full = gb._analyze_barriers_uncached(nodes, edges)  # pyright: ignore[reportPrivateUsage]
        return gb.BarrierAnalysis({k: v for k, v in full.plans.items() if nodes[k].type == "join"})

    monkeypatch.setattr(gb, "analyze_barriers", only_joins)
    return gb


async def _paused_old_then_resume_new(
    monkeypatch: pytest.MonkeyPatch, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> FakeExecutions:
    saver = MemorySaver()
    wf = Workflow.model_validate({"name": "T", "nodes": nodes, "edges": edges})
    with pytest.MonkeyPatch.context() as old:
        graph = _old_build(old).build_graph(wf, saver)
        config: Any = {"configurable": {"thread_id": "t1"}}
        await graph.ainvoke(initial_state("x"), config)
        assert "ua" in (await graph.aget_state(config)).next

    fake = FakeExecutions(monkeypatch, make_row(workflow_id="wf1", user_id="dev", input=None))
    monkeypatch.setattr(
        "src.db.repos.workflows.get",
        AsyncMock(return_value=SimpleNamespace(id="wf1", name="n", nodes=nodes, edges=edges)),
    )
    monkeypatch.setattr(lge_mod, "notify_execution_event", AsyncMock())
    executor = LangGraphExecutor(sessionmaker=fake.sessionmaker, checkpointer=saver)
    await executor.resume("ex1", "approved", attempt_id="attempt-1")
    return fake


def _assert_failed_naming(fake: FakeExecutions, step: str) -> None:
    assert [u["status"] for u in fake.updates] == ["failed"]
    update = fake.updates[0]
    assert update["failure_code"] == "checkpoint_incompatible"
    assert f'"{step}"' in update["error"]
    assert "parallel paths" in update["error"]
    assert "start a new run" in update["error"].lower()


async def test_old_run_whose_step_was_already_reached_fails_with_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """b reached m (and m ran) under the plain wiring before the pause."""
    nodes = [S, _ss("p"), _ss("x1"), _ss("x2"), _ua("ua"), _ss("ok"), _ss("b"), _ss("m"), END]
    edges = [
        _ed("s", "p"),
        _ed("p", "x1"),
        _ed("x1", "x2"),
        _ed("x2", "ua"),
        _ed("ua", "ok", "approved"),
        _ed("ok", "m"),
        _ed("ua", "m", "rejected"),
        _ed("p", "b"),
        _ed("b", "m"),
        _ed("m", "end"),
    ]
    _assert_failed_naming(await _paused_old_then_resume_new(monkeypatch, nodes, edges), "m")


async def test_old_run_whose_path_reached_the_step_in_the_paused_superstep_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """b finished in the very superstep the approval paused in: its trigger is a pending write."""
    nodes = [S, _ss("p"), _ua("ua"), _ss("ok"), _ss("b"), _ss("m"), END]
    edges = [
        _ed("s", "p"),
        _ed("p", "ua"),
        _ed("ua", "ok", "approved"),
        _ed("ok", "m"),
        _ed("ua", "m", "rejected"),
        _ed("p", "b"),
        _ed("b", "m"),
        _ed("m", "end"),
    ]
    _assert_failed_naming(await _paused_old_then_resume_new(monkeypatch, nodes, edges), "m")


async def test_old_run_with_an_internal_wait_already_reached_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """X (if) true -> A -> {B -> B2, slow approval -> C} -> N; false -> D -> N. N now has an
    internal wait for B2 and C; B2 reached N under the plain wiring before the pause."""
    nodes = [
        S,
        _n("X", "if-else", {"condition": "True"}),
        _ss("A"),
        _ss("B"),
        _ss("B2"),
        _ss("u1"),
        _ua("ua"),
        _ss("C"),
        _ss("D"),
        _ss("N"),
        END,
    ]
    edges = [
        _ed("s", "X"),
        _ed("X", "A", "true"),
        _ed("A", "B"),
        _ed("B", "B2"),
        _ed("B2", "N"),
        _ed("A", "u1"),
        _ed("u1", "ua"),
        _ed("ua", "C", "approved"),
        _ed("ua", "C", "rejected"),
        _ed("C", "N"),
        _ed("X", "D", "false"),
        _ed("D", "N"),
        _ed("N", "end"),
    ]
    _assert_failed_naming(await _paused_old_then_resume_new(monkeypatch, nodes, edges), "N")


async def test_old_run_paused_before_any_path_reached_the_step_resumes_and_runs_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nodes = [S, _ua("ua"), _ss("p"), _ss("a"), _ss("a2"), _ss("b"), _ss("m"), END]
    edges = [
        _ed("s", "ua"),
        _ed("ua", "p", "approved"),
        _ed("ua", "p", "rejected"),
        _ed("p", "a"),
        _ed("a", "a2"),
        _ed("a2", "m"),
        _ed("p", "b"),
        _ed("b", "m"),
        _ed("m", "end"),
    ]
    fake = await _paused_old_then_resume_new(monkeypatch, nodes, edges)
    assert [u["status"] for u in fake.updates] == ["completed"]
    results = fake.updates[0]["node_results"]
    assert {"m", "end"} <= set(results)


@pytest.mark.parametrize("uneven", [False, True])
async def test_old_run_paused_after_a_waiting_step_already_ran_resumes(
    monkeypatch: pytest.MonkeyPatch, uneven: bool
) -> None:
    """p -> {a, b} -> m -> approval: "parallel research, then a summary, then a sign-off".
    Under the old wiring m already ran (twice with uneven lanes) and the run paused at the
    approval after it. Nothing about m is pending, so the resume must not be refused."""
    nodes: list[dict[str, Any]] = [S, _ss("p"), _ss("a"), _ss("b"), _ss("m"), _ua("ua"), END]
    nodes.append(_n("end2", "end"))
    edges = [
        _ed("s", "p"),
        _ed("p", "a"),
        _ed("p", "b"),
        _ed("b", "m"),
        _ed("m", "ua"),
        _ed("ua", "end", "approved"),
        _ed("ua", "end2", "rejected"),
    ]
    if uneven:
        nodes.append(_ss("a2"))
        edges += [_ed("a", "a2"), _ed("a2", "m")]
    else:
        edges.append(_ed("a", "m"))
    fake = await _paused_old_then_resume_new(monkeypatch, nodes, edges)
    statuses = [u["status"] for u in fake.updates]
    assert all(u.get("failure_code") is None for u in fake.updates), fake.updates
    if uneven:
        # The old wiring already ran m (and the approval after it) twice; the second approval
        # pauses again. That double run happened before the deploy; nothing is refused.
        assert statuses[-1] in ("completed", "waiting_approval"), statuses
    else:
        assert statuses == ["completed"]


async def test_old_run_with_a_second_arrival_still_to_trigger_the_step_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both of m's paths arrived under the old wiring, but the second arrival's trigger was
    still pending when the run paused (it landed in the paused superstep). Resuming would run m
    a second time: the double run ADR-0040 removes. Refuse it."""
    nodes = [S, _ss("p"), _ss("a"), _ss("a2"), _ss("b"), _ss("x"), _ua("ua"), _ss("m"), END]
    nodes += [_n("end2", "end"), _n("end3", "end")]
    edges = [
        _ed("s", "p"),
        _ed("p", "a"),
        _ed("a", "a2"),
        _ed("a2", "m"),
        _ed("p", "b"),
        _ed("b", "m"),
        _ed("p", "x"),
        _ed("x", "ua"),
        _ed("ua", "end2", "approved"),
        _ed("ua", "end3", "rejected"),
        _ed("m", "end"),
    ]
    _assert_failed_naming(await _paused_old_then_resume_new(monkeypatch, nodes, edges), "m")


async def test_old_run_with_a_relay_lane_token_still_in_transit_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """p -> {a, b, u0}; a -> c (if): true -> x -> x2 -> M, false -> M; b -> M; u0 -> u1 -> ua.
    Under the old wiring M (and end) already ran from b, c took `true` and x ran, and x2 is
    still to run when the run pauses at ua. c finished, so the relay lane looks arrived, but its
    token is still on its way: resuming would run x2 into a barrier that never fires, M having
    run early. Refuse."""
    nodes = [S, _ss("p"), _ss("a"), _n("c", "if-else", {"condition": "True"}), _ss("x")]
    nodes += [_ss("x2"), _ss("b"), _ss("M"), END, _ss("u0"), _ss("u1"), _ua("ua")]
    nodes += [_n("e2", "end"), _n("e3", "end")]
    edges = [
        _ed("s", "p"),
        _ed("p", "a"),
        _ed("p", "b"),
        _ed("p", "u0"),
        _ed("a", "c"),
        _ed("c", "x", "true"),
        _ed("x", "x2"),
        _ed("x2", "M"),
        _ed("c", "M", "false"),
        _ed("b", "M"),
        _ed("M", "end"),
        _ed("u0", "u1"),
        _ed("u1", "ua"),
        _ed("ua", "e2", "approved"),
        _ed("ua", "e3", "rejected"),
    ]
    _assert_failed_naming(await _paused_old_then_resume_new(monkeypatch, nodes, edges), "M")
