"""Barrier channel names and relay ids must not change across deploys.

A run paused inside a Join barrier stores its progress under the channel name
`join:<sorted members>:<target>`, and relay members are named after a hash of
their lane's edges. Resume recompiles the workflow with the code that is live
then, so if a deploy renamed them every such paused run would fail with
`checkpoint_incompatible`. The literals below were produced by `main` before
ADR-0040 (commit f5b5821); they must never change.
"""

from typing import Any

import pytest
from langgraph.checkpoint.memory import MemorySaver

from src.engine.graph_builder import build_graph
from src.engine.workflow import Workflow
from tests.unit.engine import test_join_barrier as tjb
from tests.unit.engine import test_resume_barrier_compat as rbc


def _shapes() -> dict[str, tuple[Workflow, list[str]]]:
    cases = tjb._cases()  # pyright: ignore[reportPrivateUsage]
    return {
        "approval_lane_relay": (
            Workflow.model_validate({"name": "T", "nodes": rbc.NODES, "edges": rbc.EDGES}),
            ["join:__join_lane__j__2a172834+b:j"],
        ),
        "if_else_lane_relay": (
            cases["fanout_lane_with_if[True]"][0],
            ["join:__join_lane__j__0eb19e00+b3:j"],
        ),
        "approval_lane_relay_longer_lane": (
            tjb._approval_wf(),  # pyright: ignore[reportPrivateUsage]
            ["join:__join_lane__j__2a172834+b2:j"],
        ),
        "decision_choice_relay": (
            tjb._decision_lane_wf("choice"),  # pyright: ignore[reportPrivateUsage]
            ["join:__join_lane__j__5d1952a0+b:j"],
        ),
        "decision_binary_relay": (
            tjb._decision_lane_wf("binary"),  # pyright: ignore[reportPrivateUsage]
            ["join:__join_lane__j__d4374032+b:j"],
        ),
        "plain_lanes": (cases["unbalanced_single_end_edge"][0], ["join:a2+b:j"]),
        "nested_joins": (cases["nested_joins"][0], ["join:a+b:j1", "join:c3+j1:j2"]),
    }


@pytest.mark.parametrize("name", list(_shapes()))
def test_barrier_channel_names_match_the_pre_adr0040_release(name: str) -> None:
    wf, expected = _shapes()[name]
    graph: Any = build_graph(wf, MemorySaver())
    assert sorted(c for c in graph.channels if c.startswith("join:")) == expected
