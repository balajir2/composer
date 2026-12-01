"""The barrier rules as they were before ADR-0040, frozen for the pre-deploy report.

Only Joins waited for parallel paths; a plain step reached by two parallel paths
before a Join was refused (`join_collision`), a path that could finish without
reaching a waiting Join was refused (`join_lane_escapes`), and an End reachable
by parallel paths was refused. `scripts/report_step_barriers.py` uses this to say
which stored workflows were runnable before the deploy. Copied verbatim from
`src/engine/graph_builder.py` at the commit before ADR-0040 (minus the cache and
the End message's Join cross-reference); do not change it to match newer code.
"""

from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from src.engine.graph_builder import (
    _VISUAL_ONLY_TYPES,  # pyright: ignore[reportPrivateUsage]
    CONDITIONAL_SOURCE_TYPES,
    _branch_markers,  # pyright: ignore[reportPrivateUsage]
    _mutually_exclusive,  # pyright: ignore[reportPrivateUsage]
    _quoted_label,  # pyright: ignore[reportPrivateUsage]
    dedupe_edges,
)
from src.engine.workflow import WorkflowEdge, WorkflowNode


def _fan_out_ancestors_of(
    target_id: str,
    nodes: dict[str, WorkflowNode],
    edges: list[WorkflowEdge],
    cleared: frozenset[str] = frozenset(),
) -> bool:
    """True if any ancestor of `target_id` (walking executable edges backwards)
    is a fan-out node: not a conditional router, with two or more distinct
    executable successors. `build_graph` compiles those into parallel
    `add_edge`s, so tokens from different successors can reach one node in
    the same run -- which branch markers alone cannot see. Visual-only nodes
    and edges do not count. A `join` (one successor) is not itself a fan-out,
    but the fan-out feeding it still is an ancestor -- unless a barrier Join
    has `cleared` it: every parallel path of a cleared fan-out is merged
    back into one before this point (see `analyze_joins`).
    """
    successors: dict[str, set[str]] = {}
    predecessors: dict[str, set[str]] = {}
    for edge in edges:
        if nodes[edge.source].type in _VISUAL_ONLY_TYPES:
            continue
        if nodes[edge.target].type in _VISUAL_ONLY_TYPES:
            continue
        successors.setdefault(edge.source, set()).add(edge.target)
        predecessors.setdefault(edge.target, set()).add(edge.source)

    seen: set[str] = set()
    stack = list(predecessors.get(target_id, ()))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        if (
            current not in cleared
            and nodes[current].type not in CONDITIONAL_SOURCE_TYPES
            and len(successors.get(current, ())) >= 2
        ):
            return True
        stack.extend(predecessors.get(current, ()))
    return False


JoinProblemCode = Literal["join_mixed_inputs", "join_lane_escapes", "join_collision"]


# (source, target, branch): what identifies an edge once duplicates are dropped.
_EdgeKey = tuple[str, str, str | None]


class JoinProblem(NamedTuple):
    """A Join that cannot wait correctly for its parallel paths."""

    node_id: str  # the Join, or (join_collision) the step two paths collide on
    code: JoinProblemCode
    message: str


@dataclass(frozen=True)
class JoinPlan:
    """How one Join is wired.

    `lanes` is empty for a merge Join. For a barrier Join each lane is a set
    of incoming edges of which at most one carries a token per run; the
    barrier waits for one arrival per lane. `separating_fan_outs` are the
    fan-outs whose parallel paths the Join waits for. `violations` holds at
    most one problem; a Join with a violation cannot be compiled.
    """

    join_id: str
    kind: Literal["merge", "barrier"]
    lanes: tuple[tuple[WorkflowEdge, ...], ...] = ()
    separating_fan_outs: frozenset[str] = frozenset()
    violations: tuple[JoinProblem, ...] = ()


@dataclass(frozen=True)
class JoinAnalysis:
    plans: dict[str, JoinPlan] = field(default_factory=lambda: {})
    # Fan-outs whose every path is merged by a valid barrier Join: an End
    # reached through such a Join no longer counts as reachable by parallel paths.
    cleared: frozenset[str] = frozenset()

    @property
    def problems(self) -> list[JoinProblem]:
        return [v for plan in self.plans.values() for v in plan.violations]


class _ExecutableGraph:
    """The executable part of a workflow: visual-only nodes and every edge
    touching one are dropped, exactly as `_check_reachability` and
    `build_graph` do."""

    def __init__(self, nodes: dict[str, WorkflowNode], edges: list[WorkflowEdge]) -> None:
        self.nodes = nodes
        self.edges = [
            e
            for e in dedupe_edges(edges)
            if e.source in nodes
            and e.target in nodes
            and nodes[e.source].type not in _VISUAL_ONLY_TYPES
            and nodes[e.target].type not in _VISUAL_ONLY_TYPES
        ]
        self.successors: dict[str, set[str]] = {node_id: set() for node_id in nodes}
        self.incoming: dict[str, list[WorkflowEdge]] = {node_id: [] for node_id in nodes}
        for edge in self.edges:
            self.successors[edge.source].add(edge.target)
            self.incoming[edge.target].append(edge)
        self.fan_outs = {
            node_id
            for node_id, targets in self.successors.items()
            if nodes[node_id].type not in CONDITIONAL_SOURCE_TYPES and len(targets) >= 2
        }
        self._markers = _branch_markers(nodes, self.edges)
        self._forward_cache: dict[tuple[str, frozenset[str], bool], frozenset[str]] = {}
        self._lanes_cache: dict[tuple[str, _EdgeKey], frozenset[str]] = {}
        self._edge_lanes_cache: dict[_EdgeKey, dict[str, frozenset[str]]] = {}
        self._markers_cache: dict[_EdgeKey, frozenset[tuple[str, str]]] = {}

    def is_join(self, node_id: str) -> bool:
        return self.nodes[node_id].type == "join"

    def is_sink(self, node_id: str) -> bool:
        return self.nodes[node_id].type == "end" or not self.successors[node_id]

    def edge_markers(self, edge: WorkflowEdge) -> frozenset[tuple[str, str]]:
        """Branch markers of one edge: how its source was reached, plus the
        branch it leaves a conditional source by."""
        key = (edge.source, edge.target, edge.branch)
        cached = self._markers_cache.get(key)
        if cached is None:
            marks = set(self._markers[edge.source])
            if self.nodes[edge.source].type in CONDITIONAL_SOURCE_TYPES and edge.branch is not None:
                marks.add((edge.source, edge.branch))
            cached = self._markers_cache[key] = frozenset(marks)
        return cached

    def forward(self, start: str, avoid: frozenset[str], *, through_joins: bool) -> frozenset[str]:
        """Nodes reachable from `start` without entering `avoid`. Without
        `through_joins` a Join can be reached but not walked through: a Join's
        own output is a new token, not the lane's."""
        key = (start, avoid, through_joins)
        cached = self._forward_cache.get(key)
        if cached is not None:
            return cached
        seen: set[str] = set()
        stack = [t for t in self.successors[start] if t not in avoid]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            if not through_joins and self.is_join(current):
                continue
            stack.extend(t for t in self.successors[current] if t not in avoid)
        result = frozenset(seen)
        self._forward_cache[key] = result
        return result

    def lanes_from(self, fan_out: str, edge: WorkflowEdge) -> frozenset[str]:
        """The successors of `fan_out` whose token can arrive over `edge`.
        Memoised: `co_fire` asks about every pair of a Join's incoming edges."""
        key = (fan_out, (edge.source, edge.target, edge.branch))
        cached = self._lanes_cache.get(key)
        if cached is None:
            cached = self._lanes_cache[key] = self._compute_lanes_from(fan_out, edge)
        return cached

    def _compute_lanes_from(self, fan_out: str, edge: WorkflowEdge) -> frozenset[str]:
        lanes: set[str] = set()
        avoid = frozenset({edge.target, fan_out})
        for successor in self.successors[fan_out]:
            if (edge.source == fan_out and successor == edge.target) or (
                successor not in avoid
                and (
                    successor == edge.source
                    or edge.source in self.forward(successor, avoid, through_joins=False)
                )
            ):
                lanes.add(successor)
        return frozenset(lanes)

    def co_fire(self, first: WorkflowEdge, second: WorkflowEdge) -> set[str]:
        """Fan-outs that can put a token on both edges in one run (empty =
        the edges can never both carry a token)."""
        if _mutually_exclusive(self.edge_markers(first), self.edge_markers(second)):
            return set()
        lanes_a = self.edge_lanes(first)
        lanes_b = self.edge_lanes(second)
        # Two tokens from one fan-out need two different lanes: both edges
        # reachable from it, and not both only through the same single lane.
        return {
            fan_out
            for fan_out in lanes_a.keys() & lanes_b.keys()
            if not (len(lanes_a[fan_out]) == 1 and lanes_a[fan_out] == lanes_b[fan_out])
        }

    def edge_lanes(self, edge: WorkflowEdge) -> dict[str, frozenset[str]]:
        """`lanes_from` for every fan-out that reaches `edge` (non-empty only)."""
        key = (edge.source, edge.target, edge.branch)
        cached = self._edge_lanes_cache.get(key)
        if cached is None:
            cached = {}
            for fan_out in self.fan_outs:
                lanes = self.lanes_from(fan_out, edge)
                if lanes:
                    cached[fan_out] = lanes
            self._edge_lanes_cache[key] = cached
        return cached


def plan_join(graph: _ExecutableGraph, join_id: str) -> JoinPlan:
    """Decide how `join_id` is wired and whether it can wait correctly.

    Merge: fewer than two incoming edges, or no pair of them can both carry a
    token in one run (if/else branches meeting, a loop re-entering): plain
    edges are right. Barrier: some pair co-fires, so the Join must wait for
    one arrival per lane -- lanes being the classes of "never both fire".
    """
    incoming = graph.incoming[join_id]
    if len(incoming) < 2:
        return JoinPlan(join_id, "merge")
    co_fire: dict[tuple[int, int], set[str]] = {}
    for a in range(len(incoming)):
        for b in range(a + 1, len(incoming)):
            hits = graph.co_fire(incoming[a], incoming[b])
            if hits:
                co_fire[(a, b)] = hits
    if not co_fire:
        return JoinPlan(join_id, "merge")
    separating = frozenset(f for hits in co_fire.values() for f in hits)
    join_label = _quoted_label(graph.nodes[join_id])

    def label(node_id: str) -> str:
        return _quoted_label(graph.nodes[node_id])

    def refuse(problem: JoinProblem) -> JoinPlan:
        return JoinPlan(join_id, "barrier", (), separating, (problem,))

    # Lanes: union-find over the pairs that never both fire.
    parent = list(range(len(incoming)))

    def find(x: int) -> int:
        while parent[x] != x:
            x = parent[x]
        return x

    for a in range(len(incoming)):
        for b in range(a + 1, len(incoming)):
            if (a, b) not in co_fire:
                parent[find(a)] = find(b)
    classes: dict[int, list[int]] = {}
    for index in range(len(incoming)):
        classes.setdefault(find(index), []).append(index)

    # "Never both fire" must be an equivalence: no lane may contain a co-firing pair.
    for members in classes.values():
        for x in members:
            for y in members:
                if x < y and (x, y) in co_fire:
                    others = [
                        incoming[i].source
                        for i in members
                        if i != x and (min(i, x), max(i, x)) not in co_fire
                    ]
                    instead = label(others[0]) if others else "another incoming step"
                    return refuse(
                        JoinProblem(
                            join_id,
                            "join_mixed_inputs",
                            f"Join step {join_label} mixes parallel paths with an alternative "
                            f"path: the steps {label(incoming[x].source)} and "
                            f"{label(incoming[y].source)} run in parallel, but {instead} runs "
                            f"instead of one of them. Merge the parallel paths with their own "
                            f"Join first, then connect that Join and the alternative path to "
                            f"this one.",
                        )
                    )
    lanes = tuple(tuple(incoming[i] for i in members) for members in classes.values())

    # The region between each separating fan-out and the Join is what a
    # parallel path passes through. A path that can finish before the Join
    # leaves the barrier waiting forever; two paths meeting at a plain step
    # run it twice.
    for fan_out in sorted(separating):
        region = sorted(
            n
            for n in graph.forward(fan_out, frozenset({join_id}), through_joins=True)
            if n not in (fan_out, join_id)
            and join_id in graph.forward(n, frozenset(), through_joins=True)
        )
        for node_id in region:
            reachable = {node_id} | graph.forward(node_id, frozenset({join_id}), through_joins=True)
            sinks = sorted(t for t in reachable if graph.is_sink(t))
            if sinks:
                return refuse(
                    JoinProblem(
                        join_id,
                        "join_lane_escapes",
                        f"Join step {join_label} waits for every parallel path, but the path "
                        f"through {label(node_id)} can finish at {label(sinks[0])} without "
                        f"reaching it, so the Join would wait forever. Connect that path to the "
                        f"Join, or end it after the Join.",
                    )
                )
            if graph.is_join(node_id):
                continue
            arriving = graph.incoming[node_id]
            for a in range(len(arriving)):
                for b in range(a + 1, len(arriving)):
                    if graph.co_fire(arriving[a], arriving[b]):
                        return refuse(
                            JoinProblem(
                                node_id,
                                "join_collision",
                                f"Step {label(node_id)} is reached by more than one parallel "
                                f"path before Join step {join_label}, so it would run more than "
                                f"once. Connect those paths to a Join first.",
                            )
                        )
    return JoinPlan(join_id, "barrier", lanes, separating)


def analyze_joins(nodes: dict[str, WorkflowNode], edges: list[WorkflowEdge]) -> JoinAnalysis:
    graph = _ExecutableGraph(nodes, edges)
    plans = {
        node_id: plan_join(graph, node_id) for node_id, node in nodes.items() if node.type == "join"
    }
    cleared: set[str] = set()
    for plan in plans.values():
        if plan.kind != "barrier" or plan.violations:
            continue
        for fan_out in plan.separating_fan_outs:
            reachable = graph.forward(fan_out, frozenset({plan.join_id}), through_joins=True)
            if not any(graph.is_sink(t) for t in reachable):
                cleared.add(fan_out)
    return JoinAnalysis(plans, frozenset(cleared))


def end_rule_violations(
    nodes: dict[str, WorkflowNode], clean_edges: list[WorkflowEdge], end_ids: list[str]
) -> list[str]:
    """The End incoming-edge rule as it was: any End reachable by parallel paths was refused."""
    out: list[str] = []
    branch_markers = _branch_markers(nodes, clean_edges)
    join_analysis = analyze_joins(nodes, clean_edges)
    cleared = join_analysis.cleared
    for end_id in end_ids:
        incoming = [
            e
            for e in clean_edges
            if e.target == end_id and nodes[e.source].type not in _VISUAL_ONLY_TYPES
        ]
        if len(incoming) == 1:
            continue
        if len(incoming) > 1 and _fan_out_ancestors_of(end_id, nodes, clean_edges, cleared):
            out.append(
                f"End node {end_id!r} must have exactly one incoming edge from an "
                f"executable node (found {len(incoming)}): it can be reached by parallel "
                f"paths (an earlier step fans out to several steps), so it would run more "
                f"than once. Give each parallel path its own End step, or merge them with a "
                f"Join first."
            )
            continue
        if len(incoming) > 1:
            # Markers per incoming EDGE, not per source: an edge leaving a
            # conditional node directly (approval --rejected--> End) carries
            # its own (source, branch) pair, which the source node's markers
            # do not contain (those describe how the source was reached).
            edge_markers: list[set[tuple[str, str]]] = []
            for e in incoming:
                marks = set(branch_markers[e.source])
                if nodes[e.source].type in CONDITIONAL_SOURCE_TYPES and e.branch is not None:
                    marks.add((e.source, e.branch))
                edge_markers.append(marks)
            if all(
                _mutually_exclusive(edge_markers[i], edge_markers[j])
                for i in range(len(edge_markers))
                for j in range(i + 1, len(edge_markers))
            ):
                continue
        out.append(
            f"End node {end_id!r} must have exactly one incoming edge from an "
            f"executable node (found {len(incoming)})."
        )

    return out
