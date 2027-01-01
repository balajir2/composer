"""Workflow → LangGraph StateGraph compilation.

Task 8 implements validation. Task 9 adds compile().

Reference: OAB lib/workflow/langgraph.ts:169-427.
"""

import hashlib
from collections import OrderedDict, deque
from collections.abc import Callable, Hashable, Iterable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.constants import END, START
from langgraph.graph import StateGraph  # pyright: ignore[reportMissingTypeStubs]
from langgraph.graph.state import CompiledStateGraph  # pyright: ignore[reportMissingTypeStubs]

from src.engine.events_wrapper import wrap_executor_with_events
from src.engine.state import WorkflowStateDict
from src.engine.workflow import (
    DecisionNode,
    IfElseNode,
    UserApprovalNode,
    WhileNode,
    Workflow,
    WorkflowEdge,
    WorkflowNode,
)

# Executors are registered as a side effect of import; importing them here
# ensures the registry is populated before build_graph reads it.
from src.executors import (
    agent as _agent_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    arcade as _arcade_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    confluence as _confluence_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    data_transform as _data_transform_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    decision as _decision_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    download_pdf as _download_pdf_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    email as _email_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import end as _end_executor  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.executors import (
    extract as _extract_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    file_write as _file_write_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    gamma_ai as _gamma_ai_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    guardrails as _guardrails_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    http as _http_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    if_else as _if_else_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    jira as _jira_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    join as _join_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    join_chunks as _join_chunks_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    mcp as _mcp_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    set_state as _set_state_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    start as _start_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    transform as _transform_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    user_approval as _user_approval_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    vector_db as _vector_db_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors import (
    while_loop as _while_loop_executor,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from src.executors._eval import EvalError, evaluate
from src.executors.base import build_executor
from src.extraction.config_check import find_extract_config_problems


class WorkflowValidationError(ValueError):
    """Raised when a workflow's shape is invalid before execution."""


# Node types that never execute: they are pure canvas annotations / metadata
# consumed by tooling outside the execution graph (note = author's memo;
# file-trigger = config read by the `composer watch` CLI). graph_builder
# skips them entirely and workflow-shape validation allows them disconnected.
_VISUAL_ONLY_TYPES = {"note", "file-trigger"}


def _nodes_by_id(nodes: Iterable[WorkflowNode]) -> dict[str, WorkflowNode]:  # pyright: ignore[reportUnusedFunction]
    seen: dict[str, WorkflowNode] = {}
    for node in nodes:
        if node.id in seen:
            raise WorkflowValidationError(f"Node id {node.id!r} is duplicated.")
        seen[node.id] = node
    return seen


def _check_edges(edges: Iterable[WorkflowEdge], ids: set[str]) -> None:  # pyright: ignore[reportUnusedFunction]
    for edge in edges:
        if edge.source not in ids:
            raise WorkflowValidationError(
                f"Edge {edge.id!r} references unknown source node id {edge.source!r}."
            )
        if edge.target not in ids:
            raise WorkflowValidationError(
                f"Edge {edge.id!r} references unknown target node id {edge.target!r}."
            )


def _check_reachability(  # pyright: ignore[reportUnusedFunction]
    start_id: str, nodes: dict[str, WorkflowNode], edges: list[WorkflowEdge]
) -> None:
    """BFS from start; every non-visual-only node must be reachable.

    Uses the same edge projection build_graph uses at compile time (edges
    touching a visual-only node on either end are dropped — see the
    "normal edges" pass below) so a node reachable only via a detour
    through a note/file-trigger isn't falsely validated as reachable
    when it would actually be disconnected once compiled (P0-8).
    """
    outgoing: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for edge in edges:
        if nodes[edge.source].type in _VISUAL_ONLY_TYPES:
            continue
        if nodes[edge.target].type in _VISUAL_ONLY_TYPES:
            continue
        outgoing[edge.source].append(edge.target)

    reachable: set[str] = set()
    queue: deque[str] = deque([start_id])
    while queue:
        current = queue.popleft()
        if current in reachable:
            continue
        reachable.add(current)
        queue.extend(outgoing[current])

    for node_id, node in nodes.items():
        if node.type in _VISUAL_ONLY_TYPES:
            continue  # visual-only, allowed disconnected
        if node_id not in reachable:
            raise WorkflowValidationError(
                f"Node {node_id!r} ({node.type!r}) is unreachable from the start node."
            )


def _branch_markers(
    nodes: dict[str, WorkflowNode], edges: list[WorkflowEdge]
) -> dict[str, set[tuple[str, str]]]:
    """For each node, the (conditional_node_id, branch_label) pairs that hold
    on every path from Start to that node -- i.e. which branch of which
    if-else/while/user-approval ancestor was taken to reach it. Used to prove
    two `End`-reaching branches are mutually exclusive (can never both fire
    in the same run) rather than requiring a `join` node in between.

    Approximate for cyclic graphs (a `while` body edge feeds back into an
    already-visited node): iterates to a fixed point instead of a strict
    topological walk. Workflows are capped at 100 nodes / 200 edges
    (Phase 8), so the extra passes are cheap regardless.
    """
    markers: dict[str, set[tuple[str, str]]] = {node_id: set() for node_id in nodes}
    incoming: dict[str, list[WorkflowEdge]] = {}
    for edge in edges:
        incoming.setdefault(edge.target, []).append(edge)

    start_id = next((n.id for n in nodes.values() if n.type == "start"), None)
    changed = True
    iterations = 0
    while changed and iterations <= len(nodes):
        changed = False
        iterations += 1
        for node_id, node_edges in incoming.items():
            if node_id == start_id:
                continue
            new_marks: set[tuple[str, str]] = set()
            for edge in node_edges:
                source = nodes.get(edge.source)
                if source is None:
                    continue
                new_marks |= markers.get(edge.source, set())
                if source.type in CONDITIONAL_SOURCE_TYPES and edge.branch is not None:
                    new_marks.add((edge.source, edge.branch))
            if not new_marks.issubset(markers[node_id]):
                markers[node_id] |= new_marks
                changed = True
    return markers


def _mutually_exclusive(
    markers_a: AbstractSet[tuple[str, str]], markers_b: AbstractSet[tuple[str, str]]
) -> bool:
    """True if some shared conditional ancestor was reached via disjoint
    branch sets on the way to each -- meaning a single run that reaches one
    can never also reach the other."""
    conds_a = {cond for cond, _ in markers_a}
    conds_b = {cond for cond, _ in markers_b}
    for cond in conds_a & conds_b:
        branches_a = {branch for c, branch in markers_a if c == cond}
        branches_b = {branch for c, branch in markers_b if c == cond}
        if branches_a.isdisjoint(branches_b):
            return True
    return False


def dedupe_edges(edges: list[WorkflowEdge]) -> list[WorkflowEdge]:
    """Keep the first edge per (source, target, branch); drop later copies.

    The engine routes on `branch` only (never `sourceHandle`), so two edges
    agreeing on all three are indistinguishable at run time. Applied on every
    save and run path instead of being reported as a violation: rejecting
    duplicates would make workflows that already contain them unsaveable.
    """
    seen: set[tuple[str, str, str | None]] = set()
    kept: list[WorkflowEdge] = []
    for edge in edges:
        key = (edge.source, edge.target, edge.branch)
        if key not in seen:
            seen.add(key)
            kept.append(edge)
    return kept


# --- Barrier analysis: which steps wait for parallel paths (ADR-0040) -------
#
# LangGraph fires a node in every superstep in which any plain-edge
# predecessor finishes, so a step fed by parallel paths of different lengths
# would run (and everything after it) once per arrival. The product rule is
# that a step reached by two or more parallel paths waits until every one of
# them has arrived and then runs once, whatever its type (End included).
#
# `analyze_barriers` plans every executable step with two or more incoming
# edges. Its inputs are split by how they relate pairwise:
#
#   * two inputs CO-FIRE when one run can put a token on both: some fan-out
#     (a non-conditional step with two or more successors) sends tokens down
#     different paths and those tokens reach the two edges without having
#     been merged into one first;
#   * otherwise they are alternatives (if/else branches meeting, a loop
#     re-entering), which keep plain edges and fire once per arrival.
#
# The result is a tree of `Arrival` (one incoming edge), `AnyOf`
# (alternatives: fire per arrival) and `AllOf` (parallel paths: one LangGraph
# barrier that waits for one arrival per part). `collect_workflow_violations`
# (End rule), the run gate and `build_graph` (wiring) all read the same
# analysis, so they cannot drift apart.

JOIN_RELAY_PREFIX = "__join_lane__"

BarrierProblemCode = Literal["join_mixed_inputs", "join_lane_escapes", "loop_repeats"]


# (source, target, branch): what identifies an edge once duplicates are dropped.
_EdgeKey = tuple[str, str, str | None]

# A set of a fan-out's successors: the parallel paths a token stands for. A
# token leaving the fan-out towards successor `s` stands for `{s}`; a token
# leaving a step that waited for several of the fan-out's paths stands for
# all of them.
_Group = frozenset[str]


def _key(edge: WorkflowEdge) -> _EdgeKey:
    return (edge.source, edge.target, edge.branch)


class BarrierProblem(NamedTuple):
    """A step whose waiting is impossible (blocking) or may leave it unrun (a warning)."""

    node_id: str
    code: BarrierProblemCode
    message: str
    # True: run, publish, promote, invoke and resume refuse the canvas.
    # False: shown as a warning on save only.
    blocking: bool


@dataclass(frozen=True)
class Arrival:
    """One incoming edge."""

    edge: WorkflowEdge


@dataclass(frozen=True)
class AnyOf:
    """Alternatives: at most one part carries a token at a time; fire per arrival."""

    parts: "tuple[Wait, ...]"


@dataclass(frozen=True)
class AllOf:
    """Parallel paths: wait for one arrival from every part, then fire once."""

    parts: "tuple[Wait, ...]"


Wait = Arrival | AnyOf | AllOf


def _wait_edges(wait: Wait) -> list[WorkflowEdge]:
    if isinstance(wait, Arrival):
        return [wait.edge]
    return [edge for part in wait.parts for edge in _wait_edges(part)]


def _has_all_of(wait: Wait) -> bool:
    if isinstance(wait, Arrival):
        return False
    return isinstance(wait, AllOf) or any(_has_all_of(p) for p in wait.parts)


@dataclass(frozen=True)
class StepPlan:
    """How one step with two or more incoming edges is wired.

    `wait` is None only when the inputs cannot be expressed (a blocking
    `join_mixed_inputs` problem). `separating_fan_outs` are the fan-outs whose
    parallel paths the step waits for. `unordered_pairs` are pairs of inputs
    that neither co-fire nor exclude each other by branch: both can arrive,
    one after the other (a loop re-entering), so the step fires for each.
    """

    node_id: str
    wait: Wait | None
    separating_fan_outs: frozenset[str] = frozenset()
    unordered_pairs: tuple[tuple[_EdgeKey, _EdgeKey], ...] = ()
    problems: tuple[BarrierProblem, ...] = ()

    @property
    def waits(self) -> bool:
        """True when the step (or an internal wait in front of it) waits for parallel paths."""
        return self.wait is not None and _has_all_of(self.wait)


@dataclass(frozen=True)
class BarrierAnalysis:
    plans: dict[str, StepPlan] = field(default_factory=lambda: {})
    # Advisory `loop_repeats` warnings (steps a loop reaches once per iteration).
    loop_warnings: tuple[BarrierProblem, ...] = ()

    @property
    def problems(self) -> list[BarrierProblem]:
        return [*(p for plan in self.plans.values() for p in plan.problems), *self.loop_warnings]

    @property
    def refusals(self) -> list[BarrierProblem]:
        return [p for p in self.problems if p.blocking]

    @property
    def waiting_steps(self) -> list[str]:
        return [node_id for node_id, plan in self.plans.items() if plan.waits]


def _quoted_label(node: WorkflowNode) -> str:
    """`"Label"` or, when the label differs from the id, `"Label" (id)`."""
    label = getattr(node.data, "label", None) or node.id
    return f'"{label}"' if label == node.id else f'"{label}" ({node.id})'


def _step_label(node: WorkflowNode) -> str:
    return (
        f"Join step {_quoted_label(node)}" if node.type == "join" else f"Step {_quoted_label(node)}"
    )


def decompose_arrivals(
    edges: Sequence[WorkflowEdge], co_fire: Callable[[int, int], bool]
) -> Wait | None:
    """Nest `edges` into AnyOf / AllOf parts, or None if impossible.

    `co_fire(i, j)` says whether edges i and j can both carry a token in one
    run. A set of inputs whose co-fire graph is disconnected splits into
    alternatives (`AnyOf` of the components: no input of one component
    co-fires with one of another). A set whose complement ("never both
    fire") is disconnected splits into parallel parts (`AllOf`: every input of
    one part co-fires with every input of every other). Recursing on the
    parts gives the nesting; it exists exactly when the co-fire graph is a
    cograph, and the decomposition (its cotree) is unique, so the same canvas
    always gets the same wiring.
    """

    def components(members: list[int], linked: Callable[[int, int], bool]) -> list[list[int]]:
        seen: set[int] = set()
        out: list[list[int]] = []
        for first in members:
            if first in seen:
                continue
            seen.add(first)
            component = [first]
            stack = [first]
            while stack:
                current = stack.pop()
                for other in members:
                    if other not in seen and linked(current, other):
                        seen.add(other)
                        component.append(other)
                        stack.append(other)
            out.append(sorted(component))
        return out

    def apart(a: int, b: int) -> bool:
        return not co_fire(a, b)

    def build(members: list[int]) -> Wait | None:
        if len(members) == 1:
            return Arrival(edges[members[0]])
        for linked, kind in ((co_fire, AnyOf), (apart, AllOf)):
            split = components(members, linked)
            if len(split) > 1:
                parts = [build(c) for c in split]
                if any(p is None for p in parts):
                    return None
                return kind(tuple(cast("list[Wait]", parts)))
        return None

    return build(list(range(len(edges))))


def _wait_groups(wait: Wait, groups: dict[_EdgeKey, frozenset[_Group]]) -> frozenset[_Group]:
    """The groups a step's output stands for, given the groups on each input edge.

    Alternatives pass each arriving token through; a wait for parallel paths
    turns everything it waited for into one token, standing for the union.
    """
    if isinstance(wait, Arrival):
        return groups.get(_key(wait.edge), frozenset())
    if isinstance(wait, AnyOf):
        return frozenset[_Group]().union(*(_wait_groups(p, groups) for p in wait.parts))
    merged = frozenset[str]().union(*(g for p in wait.parts for g in _wait_groups(p, groups)))
    return frozenset({merged}) if merged else frozenset()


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
        for node_id in self.incoming:
            self.incoming[node_id].sort(key=_edge_sort_key)
        self.fan_outs = {
            node_id
            for node_id, targets in self.successors.items()
            if nodes[node_id].type not in CONDITIONAL_SOURCE_TYPES and len(targets) >= 2
        }
        self._markers = _branch_markers(nodes, self.edges)
        self._forward_cache: dict[tuple[str, frozenset[str]], frozenset[str]] = {}
        self._backward_cache: dict[str, frozenset[str]] = {}
        self.order = self._planning_order()
        self.rank = {node_id: i for i, node_id in enumerate(self.order)}

    def _planning_order(self) -> list[str]:
        """Topological order of the graph with loop re-entry edges removed.

        Depth-first from Start (then from any node Start cannot reach, so a
        half-built canvas still gets an order), successors by id; an edge to a
        node still on the depth-first stack closes a loop and is ignored. The
        reverse postorder of what remains is a topological order of an
        acyclic graph, and is deterministic for a given canvas.
        """
        start_ids = sorted(n for n, node in self.nodes.items() if node.type == "start")
        roots = start_ids + sorted(self.nodes)
        state: dict[str, int] = {}  # 1 = on the stack, 2 = finished
        postorder: list[str] = []
        for root in roots:
            if root in state:
                continue
            state[root] = 1
            stack: list[tuple[str, list[str]]] = [
                (root, sorted(self.successors[root], reverse=True))
            ]
            while stack:
                node_id, pending = stack[-1]
                if pending:
                    nxt = pending.pop()
                    if nxt not in state:
                        state[nxt] = 1
                        stack.append((nxt, sorted(self.successors[nxt], reverse=True)))
                    continue
                state[node_id] = 2
                postorder.append(node_id)
                stack.pop()
        return postorder[::-1]

    def is_reentry(self, edge: WorkflowEdge) -> bool:
        """A loop re-entry (back) edge: it leads to a step no later in the planning order."""
        return self.rank[edge.target] <= self.rank[edge.source]

    def cycle_of(self, node_id: str) -> set[str]:
        """The steps on a loop with `node_id` (empty if it is on none)."""
        loop = self.forward(node_id, frozenset())
        if node_id not in loop:
            return set()
        return {n for n in loop if node_id in self.forward(n, frozenset())} | {node_id}

    def per_iteration_sources(self) -> dict[str, tuple[str, str]]:
        """Steps reached once per loop iteration from outside the loop.

        Maps each such step to (the fan-out sending the path, the step that
        names the loop: its first `while`, else the fan-out). A fan-out inside a
        loop (a step on a cycle with two or more successors) that also sends a
        path out of the loop sends a token down that path on every iteration.
        A `while` exit is a branch, not a fan-out, so a normal loop exit is not
        included.
        """
        out: dict[str, tuple[str, str]] = {}
        for fan_out in sorted(self.fan_outs, key=self.rank.__getitem__):
            cycle = self.cycle_of(fan_out)
            if not cycle:
                continue
            whiles = sorted(
                (n for n in cycle if self.nodes[n].type == "while"), key=self.rank.__getitem__
            )
            loop = whiles[0] if whiles else fan_out
            for successor in sorted(self.successors[fan_out] - cycle):
                for node_id in {successor} | self.forward(successor, frozenset()):
                    out.setdefault(node_id, (fan_out, loop))
        return out

    def is_sink(self, node_id: str) -> bool:
        return self.nodes[node_id].type == "end" or not self.successors[node_id]

    def edge_markers(self, edge: WorkflowEdge) -> frozenset[tuple[str, str]]:
        """Branch markers of one edge: how its source was reached, plus the
        branch it leaves a conditional source by."""
        marks = set(self._markers[edge.source])
        if self.nodes[edge.source].type in CONDITIONAL_SOURCE_TYPES and edge.branch is not None:
            marks.add((edge.source, edge.branch))
        return frozenset(marks)

    def forward(self, start: str, avoid: frozenset[str]) -> frozenset[str]:
        """Nodes reachable from `start` (excluding `start` unless a loop returns to it)
        without entering `avoid`."""
        key = (start, avoid)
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
            stack.extend(t for t in self.successors[current] if t not in avoid)
        result = frozenset(seen)
        self._forward_cache[key] = result
        return result

    def backward(self, target: str) -> frozenset[str]:
        """Steps from which `target` can be reached (excluding `target` unless on a loop)."""
        cached = self._backward_cache.get(target)
        if cached is None:
            seen: set[str] = set()
            stack = [e.source for e in self.incoming[target]]
            while stack:
                current = stack.pop()
                if current not in seen:
                    seen.add(current)
                    stack.extend(e.source for e in self.incoming[current])
            cached = self._backward_cache[target] = frozenset(seen)
        return cached

    def edge_groups(
        self, fan_out: str, target: str, plans: dict[str, StepPlan]
    ) -> dict[_EdgeKey, frozenset[_Group]]:
        """Which of `fan_out`'s parallel paths a token on each incoming edge of `target`
        can stand for (empty: no token from this fan-out reaches the edge).

        Tokens are followed from the fan-out without passing through `target`
        (a token that has been through it is the step's own output, not an
        input) or back into the fan-out (that is its next run). A step already
        planned to wait (`plans`) merges what it waited for into one token;
        any other step passes tokens through. Tokens are NOT carried over a
        loop re-entry edge: going round the loop starts the next iteration,
        which is not a parallel path of the iteration that sent it. A step fed
        from inside a loop body and from after the loop's exit therefore takes
        those inputs as alternatives (it runs once per arrival) and never
        waits for a body that may run zero times. With re-entry edges cut, the
        propagation only follows edges forward in `self.order`, so every step
        it passes through is planned already.

        One pass in planning order is therefore the whole computation: each
        step's inputs come only from steps earlier in that order, already
        settled, so it terminates and is exact. Only steps that can still
        reach `target` matter, so the walk is limited to them.
        """
        avoid = frozenset({target, fan_out})
        upstream = self.backward(target)
        # `target` itself is left out, so nothing flows through it; a step reached only
        # through it gets no input here (its edges from `target` carry nothing).
        region = sorted(
            (self.forward(fan_out, frozenset({fan_out})) & upstream) - avoid,
            key=self.rank.__getitem__,
        )
        out: dict[str, frozenset[_Group]] = {}

        def on_edge(edge: WorkflowEdge) -> frozenset[_Group]:
            if self.is_reentry(edge):
                return frozenset()  # the next iteration, not a parallel path of this one
            if edge.source == fan_out:
                return frozenset({frozenset({edge.target})})
            return out.get(edge.source, frozenset())

        for node_id in region:
            arriving = {_key(e): on_edge(e) for e in self.incoming[node_id]}
            plan = plans.get(node_id)
            if plan is not None and plan.wait is not None:
                out[node_id] = _wait_groups(plan.wait, arriving)
            else:
                out[node_id] = frozenset[_Group]().union(*arriving.values())
        return {_key(e): on_edge(e) for e in self.incoming[target]}


def _disjoint_pair(first: frozenset[_Group], second: frozenset[_Group]) -> bool:
    """Two tokens standing for different parallel paths: they can both be alive."""
    return any(a.isdisjoint(b) for a in first for b in second)


def plan_step(graph: _ExecutableGraph, node_id: str, plans: dict[str, StepPlan]) -> StepPlan:
    """Decide how `node_id` (two or more incoming edges) is wired.

    `plans` holds the steps planned so far (earlier in `graph.order`).
    """
    incoming = graph.incoming[node_id]
    markers = [graph.edge_markers(e) for e in incoming]
    reaching = [f for f in sorted(graph.fan_outs) if node_id in graph.forward(f, frozenset({f}))]
    groups = {f: graph.edge_groups(f, node_id, plans) for f in reaching}
    pair_fan_outs: dict[tuple[int, int], set[str]] = {}
    unordered: list[tuple[_EdgeKey, _EdgeKey]] = []
    for a in range(len(incoming)):
        for b in range(a + 1, len(incoming)):
            if _mutually_exclusive(markers[a], markers[b]):
                continue
            ka, kb = _key(incoming[a]), _key(incoming[b])
            hits = {f for f in reaching if _disjoint_pair(groups[f][ka], groups[f][kb])}
            if hits:
                pair_fan_outs[(a, b)] = hits
            else:
                unordered.append((ka, kb))
    separating = frozenset(f for hits in pair_fan_outs.values() for f in hits)
    node = graph.nodes[node_id]

    def label(step: str) -> str:
        return _quoted_label(graph.nodes[step])

    wait = decompose_arrivals(incoming, lambda a, b: (min(a, b), max(a, b)) in pair_fan_outs)
    if wait is None:
        (x, y) = min(pair_fan_outs)
        others = [
            incoming[i].source
            for i in range(len(incoming))
            if i not in (x, y) and (min(i, x), max(i, x)) not in pair_fan_outs
        ]
        instead = label(others[0]) if others else "another incoming step"
        problem = BarrierProblem(
            node_id,
            "join_mixed_inputs",
            f"{_step_label(node)} mixes parallel paths with alternative paths in a way it cannot "
            f"wait for: the steps {label(incoming[x].source)} and {label(incoming[y].source)} run "
            f"in parallel, but {instead} runs instead of one of them. Merge the parallel paths "
            f"with their own Join first, then connect that Join and the alternative path to this "
            f"step.",
            True,
        )
        return StepPlan(node_id, None, separating, tuple(unordered), (problem,))
    problems: tuple[BarrierProblem, ...] = ()
    if separating:
        escape = _find_escape(graph, node_id, separating)
        if escape is not None:
            through, sink = escape
            step = _step_label(node)
            problems = (
                BarrierProblem(
                    node_id,
                    "join_lane_escapes",
                    f"{step} waits for every parallel path, but the path through {label(through)} "
                    f"can finish at {label(sink)} without reaching it; when that happens "
                    f"{_quoted_label(node)} will not run."
                    + (
                        ""
                        if graph.nodes[sink].type == "end"
                        else f" {label(sink)} is not an End step, so the run then finishes "
                        f"without an End and its output is the last step's result."
                    ),
                    False,
                ),
            )
    return StepPlan(node_id, wait, separating, tuple(unordered), problems)


def _find_escape(
    graph: _ExecutableGraph, node_id: str, separating: frozenset[str]
) -> tuple[str, str] | None:
    """A step on a parallel path into `node_id` that can leave that path and finish at a sink
    without reaching `node_id`, and the sink; None when every such path reaches it.

    The region of a separating fan-out is what lies between it and the step.
    Only a conditional step (if/else, approval, decision, while) can take a
    path out of the region: any other step sends a token to every successor,
    so one still heads for the waiting step. The step named is the earliest
    (in planning order) such branching step, so the message points at it.
    """
    avoid = frozenset({node_id})
    for fan_out in sorted(separating, key=graph.rank.__getitem__):
        region = {
            n
            for n in graph.forward(fan_out, avoid)
            if n not in (node_id, fan_out) and node_id in graph.forward(n, frozenset())
        }
        for step in sorted(region, key=graph.rank.__getitem__):
            if graph.nodes[step].type not in CONDITIONAL_SOURCE_TYPES:
                continue
            leaving = [
                t
                for t in graph.successors[step] - region
                if t != node_id and node_id not in graph.forward(t, frozenset())
            ]
            for successor in sorted(leaving, key=graph.rank.__getitem__):
                reachable = {successor} | graph.forward(successor, avoid)
                sinks = sorted(
                    (t for t in reachable if graph.is_sink(t)), key=graph.rank.__getitem__
                )
                if sinks:
                    return (step, sinks[0])
    return None


def analyze_barriers(nodes: dict[str, WorkflowNode], edges: list[WorkflowEdge]) -> BarrierAnalysis:
    """Plan every executable step with two or more incoming edges.

    Planning order matters: whether a step waits depends on which parallel
    paths its inputs stand for, and a step that waits merges the paths it
    waited for into one token for everything after it. Steps are planned in
    `_ExecutableGraph.order` (topological once loop re-entry edges are
    removed), so every step upstream of a step is planned before it. Tokens
    are never carried over a loop re-entry edge (that is the next iteration,
    not a parallel path), so the token walk only moves forward in that order
    and only ever meets planned steps: the plan is exact for the model, with
    or without loops. Loop re-entry stays an alternative (a merge), and a step
    fed from a loop body and from after the loop runs once per arrival
    instead of waiting for a body that may not run.

    One request analyses the same canvas several times (the shape check, the
    run-gate warnings, the compile), so results are kept in a small LRU keyed
    by everything the analysis reads: node ids, types and labels, and the
    de-duplicated edges. The returned object is shared and must be treated as
    read-only.
    """
    key = (
        tuple((n.id, n.type, getattr(n.data, "label", None)) for n in nodes.values()),
        tuple((e.source, e.target, e.branch) for e in dedupe_edges(edges)),
    )
    cached = _ANALYSIS_CACHE.get(key)
    if cached is not None:
        _ANALYSIS_CACHE.move_to_end(key)
        return cached
    result = _analyze_barriers_uncached(nodes, edges)
    _ANALYSIS_CACHE[key] = result
    while len(_ANALYSIS_CACHE) > _ANALYSIS_CACHE_SIZE:
        _ANALYSIS_CACHE.popitem(last=False)
    return result


_ANALYSIS_CACHE_SIZE = 32
_ANALYSIS_CACHE: OrderedDict[Any, BarrierAnalysis] = OrderedDict()


def _analyze_barriers_uncached(
    nodes: dict[str, WorkflowNode], edges: list[WorkflowEdge]
) -> BarrierAnalysis:
    graph = _ExecutableGraph(nodes, edges)
    plans: dict[str, StepPlan] = {}
    for node_id in graph.order:
        if len(graph.incoming[node_id]) >= 2:
            plans[node_id] = plan_step(graph, node_id, plans)
    return BarrierAnalysis(plans, _loop_warnings(graph))


def _loop_warnings(graph: _ExecutableGraph) -> tuple[BarrierProblem, ...]:
    """Advisory warnings for steps a loop reaches once per iteration (ADR-0040).

    Going round a loop is not a parallel path, so such a step does not wait:
    it runs once per arrival. That is allowed but said on save for a step fed
    both by that per-iteration path and by another input (for example from
    after the loop), and for an End with a single input that finishes once
    per iteration. An End with several such inputs is refused instead (the
    End rule), and a step fed only from the loop is simply part of it.
    """
    out: list[BarrierProblem] = []
    per_iteration = graph.per_iteration_sources()
    for node_id in sorted(per_iteration, key=graph.rank.__getitem__):
        fan_out, loop = per_iteration[node_id]
        node = graph.nodes[node_id]
        loop_label = _quoted_label(graph.nodes[loop])
        incoming = graph.incoming[node_id]
        if node.type == "end":
            if len(incoming) != 1:
                continue  # refused by the End rule
            out.append(
                BarrierProblem(
                    node_id,
                    "loop_repeats",
                    f"End {_quoted_label(node)} finishes once per loop iteration of "
                    f"{loop_label}: {_quoted_label(graph.nodes[fan_out])} inside the loop also "
                    f"sends a path to it on every iteration, so the run's output for it is "
                    f"the last iteration's.",
                    False,
                )
            )
            continue
        cycle = graph.cycle_of(fan_out)
        others = [e for e in incoming if e.source not in per_iteration and e.source not in cycle]
        if len(incoming) >= 2 and others:
            out.append(
                BarrierProblem(
                    node_id,
                    "loop_repeats",
                    f"Step {_quoted_label(node)} runs once per loop iteration of {loop_label}, "
                    f"plus once after the loop ends.",
                    False,
                )
            )
    return tuple(out)


def _analyze_workflow(workflow: Workflow) -> BarrierAnalysis:
    """`analyze_barriers` for a workflow that may be half-built: duplicate node
    ids keep the first, edges to unknown nodes are ignored."""
    nodes: dict[str, WorkflowNode] = {}
    for node in workflow.nodes:
        nodes.setdefault(node.id, node)
    return analyze_barriers(nodes, workflow.edges)


def find_barrier_problems(workflow: Workflow) -> list[BarrierProblem]:
    """Every waiting step that cannot wait (blocking) or may never run (warning).

    Like required branches, both are reported on save (a half-built canvas
    must save). Only blocking ones are refused at run, publish, promote,
    invoke and resume (`validate_workflow_runnable`); `build_graph` refuses to
    compile them too.
    """
    return _analyze_workflow(workflow).problems


def collect_barrier_refusals(workflow: Workflow) -> list[str]:
    """One user-facing message per blocking problem in `find_barrier_problems`."""
    return [p.message for p in find_barrier_problems(workflow) if p.blocking]


def collect_workflow_violations(workflow: Workflow) -> list[str]:
    """Return every structural violation as human-readable strings (empty = valid).

    Unlike validate_workflow_shape (raise-on-first), this gathers all so the
    builder can report them and the agent can rectify them incrementally.
    Check order mirrors the original raise order so `violations[0]` preserves
    the historical first-error message.
    """
    violations: list[str] = []

    # 1. Duplicate node ids.
    nodes: dict[str, WorkflowNode] = {}
    for node in workflow.nodes:
        if node.id in nodes:
            violations.append(f"Node id {node.id!r} is duplicated.")
        else:
            nodes[node.id] = node

    # 2. Start cardinality.
    start_ids = [n.id for n in workflow.nodes if n.type == "start"]
    if len(start_ids) != 1:
        violations.append(
            f"Workflow must contain exactly one start node (found: {len(start_ids)})."
        )

    # 3. End cardinality.
    end_ids = [n.id for n in workflow.nodes if n.type == "end"]
    if not end_ids:
        violations.append("Workflow must contain at least one end node.")

    # 4. Edge endpoints reference known nodes (drop bad edges for later checks).
    known_ids = set(nodes.keys())
    clean_edges: list[WorkflowEdge] = []
    for edge in workflow.edges:
        if edge.source not in known_ids:
            violations.append(
                f"Edge {edge.id!r} references unknown source node id {edge.source!r}."
            )
            continue
        if edge.target not in known_ids:
            violations.append(
                f"Edge {edge.id!r} references unknown target node id {edge.target!r}."
            )
            continue
        clean_edges.append(edge)

    if len(start_ids) != 1:
        return violations
    start_id = start_ids[0]

    # 5. End incoming-edge rule. An End reached by parallel paths waits for all of
    # them and finishes once, like any other step (ADR-0040), and alternatives
    # (if/else branches, approval outcomes) each finish it once. Still refused:
    # an End nobody reaches, and an End with two inputs that are neither
    # parallel nor alternatives -- both can arrive, one after the other (two
    # edges leaving one branch), so the End would finish twice.
    analysis = analyze_barriers(nodes, clean_edges)
    executable_edges = dedupe_edges(clean_edges)
    per_iteration = _ExecutableGraph(nodes, clean_edges).per_iteration_sources()
    for end_id in end_ids:
        incoming = [
            e
            for e in executable_edges
            if e.target == end_id and nodes[e.source].type not in _VISUAL_ONLY_TYPES
        ]
        if len(incoming) == 1:
            continue
        looped = per_iteration.get(end_id)
        if looped is not None and len(incoming) > 1:
            violations.append(
                f"End node {end_id!r} can be reached once per loop iteration: "
                f"{_quoted_label(nodes[looped[0]])} is inside a loop and also sends a path out "
                f"of it on every iteration, so the End would finish more than once. Let that "
                f"path rejoin the loop, or end it at a step reached only after the loop."
            )
            continue
        plan = analysis.plans.get(end_id)
        if plan is not None and not plan.unordered_pairs:
            continue
        if plan is None or not incoming:
            violations.append(
                f"End node {end_id!r} must have exactly one incoming edge from an "
                f"executable node (found {len(incoming)})."
            )
            continue
        (first, _, _), (second, _, _) = plan.unordered_pairs[0]
        violations.append(
            f"End node {end_id!r} has incoming edges from {_quoted_label(nodes[first])} and "
            f"{_quoted_label(nodes[second])} that are neither parallel paths nor alternatives: "
            f"both can reach it, one after the other, so it would finish more than once. Keep "
            f"one of these connections, or give the other its own End step."
        )

    # 6. Join outgoing-edge rule.
    for node in nodes.values():
        if node.type != "join":
            continue
        outgoing = [
            e
            for e in clean_edges
            if e.source == node.id and nodes[e.target].type not in _VISUAL_ONLY_TYPES
        ]
        if len(outgoing) != 1:
            violations.append(
                f"Join node {node.id!r} must have exactly one outgoing edge (found {len(outgoing)})."
            )

    # 7. Branch-label rules.
    for edge in clean_edges:
        source = nodes[edge.source]
        if source.type in CONDITIONAL_SOURCE_TYPES:
            if edge.branch is None:
                violations.append(
                    f"Edge {edge.id!r} leaves {source.type} node {source.id!r} "
                    f"but has no branch label."
                )
        elif edge.branch is not None:
            violations.append(
                f"Edge {edge.id!r} has branch={edge.branch!r} but its source "
                f"{source.id!r} is not a conditional node."
            )

    # 8. Reachability.
    outgoing_map: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for edge in clean_edges:
        if nodes[edge.source].type in _VISUAL_ONLY_TYPES:
            continue
        if nodes[edge.target].type in _VISUAL_ONLY_TYPES:
            continue
        outgoing_map[edge.source].append(edge.target)
    reachable: set[str] = set()
    queue: deque[str] = deque([start_id])
    while queue:
        current = queue.popleft()
        if current in reachable:
            continue
        reachable.add(current)
        queue.extend(outgoing_map[current])
    for node_id, node in nodes.items():
        if node.type in _VISUAL_ONLY_TYPES:
            continue
        if node_id not in reachable:
            violations.append(
                f"Node {node_id!r} ({node.type!r}) is unreachable from the start node."
            )

    return violations


def validate_workflow_shape(workflow: Workflow) -> None:
    """Validate a workflow's structural invariants. Raises WorkflowValidationError on failure."""
    violations = collect_workflow_violations(workflow)
    if violations:
        raise WorkflowValidationError(violations[0])


CONDITIONAL_SOURCE_TYPES = {"if-else", "while", "user-approval", "decision"}

# Names shown to the user for each conditional node type (the Designer's palette wording).
_CONDITIONAL_DISPLAY_NAMES = {
    "if-else": "If / Else",
    "while": "While",
    "user-approval": "User approval",
    "decision": "Decision",
}


def required_branches(node: WorkflowNode) -> set[str] | None:
    """Branch labels that must each have an outgoing edge, or None if `node`
    is not a conditional source.

    The single definition of "which exits does this node need": build_graph
    (via _branch_mapping) and collect_missing_branches both use it, so the
    save-time warning, the run gate and the compiler cannot disagree.
    """
    if isinstance(node, IfElseNode):
        return {"true", "false"}
    if isinstance(node, WhileNode):
        return {"body", "exit"}
    if isinstance(node, UserApprovalNode):
        return {"approved", "rejected"}
    if isinstance(node, DecisionNode):
        if node.data.mode == "binary":
            return {"true", "false"}
        assert node.data.options is not None
        return {o.label for o in node.data.options}
    return None


class MissingBranch(NamedTuple):
    """A required branch with no outgoing edge."""

    node_id: str
    branch: str
    message: str


def find_missing_branches(workflow: Workflow) -> list[MissingBranch]:
    """Every required branch with no outgoing edge, with a user-facing message.

    Only absent branches are reported; mislabelled or duplicate edges stay the
    job of collect_workflow_violations.
    """
    connected: dict[str, set[str]] = {}
    for edge in workflow.edges:
        if edge.branch is not None:
            connected.setdefault(edge.source, set()).add(edge.branch)
    found: list[MissingBranch] = []
    for node in workflow.nodes:
        required = required_branches(node)
        if required is None:
            continue
        shown = _quoted_label(node)
        kind = _CONDITIONAL_DISPLAY_NAMES.get(node.type, node.type)
        for branch in sorted(required - connected.get(node.id, set())):
            found.append(
                MissingBranch(
                    node.id,
                    branch,
                    f'{kind} step {shown} has no "{branch}" path. '
                    f'Connect its "{branch}" handle to a step (for example End).',
                )
            )
    return found


def collect_missing_branches(workflow: Workflow) -> list[str]:
    """One user-facing message per required branch with no outgoing edge.

    Saving a half-built canvas must succeed, so this is reported as a warning
    on save; running or publishing refuses on it (validate_workflow_runnable),
    and the AI Builder treats it as an issue to repair.
    """
    return [m.message for m in find_missing_branches(workflow)]


def validate_workflow_runnable(workflow: Workflow) -> None:
    """Raise WorkflowValidationError if the workflow cannot run as drawn.

    Gate for running, publishing and resuming a paused run. It enforces every
    structural rule (`collect_workflow_violations`, so a canvas edited into an
    invalid shape is refused with the same user-facing message instead of
    failing inside `build_graph`), then the required-branch check and the
    blocking barrier problems (`collect_barrier_refusals`: a step whose
    parallel and alternative inputs cannot be waited for). A path that can
    finish without reaching a waiting step is only a warning
    (`find_barrier_problems`): the step just does not run then. An upgraded
    Extract step with an invalid schema or example text is refused too. NOT part of
    validate_workflow_shape: that one runs on every canvas save, and a
    half-built canvas must save.
    """
    violations = collect_workflow_violations(workflow)
    if violations:
        raise WorkflowValidationError(violations[0])
    problems = [
        *collect_missing_branches(workflow),
        *collect_barrier_refusals(workflow),
        *(p.message for p in find_extract_config_problems(workflow) if p.blocking),
    ]
    if problems:
        raise WorkflowValidationError(" ".join(problems))


def _branch_mapping(
    node: WorkflowNode,
    edges: list[WorkflowEdge],
    required: set[str],
) -> dict[str, str]:
    """Build a {branch: target_node_id} mapping for a conditional source.

    Raises WorkflowValidationError if any edge has no branch label, duplicate
    branch labels exist, or the edge set doesn't exactly match
    `required`.
    """
    out_edges = [e for e in edges if e.source == node.id]
    seen: dict[str, str] = {}
    for e in out_edges:
        if e.branch is None:
            raise WorkflowValidationError(
                f"Edge {e.id!r} leaving {node.type} node {node.id!r} has no branch label."
            )
        if e.branch in seen:
            raise WorkflowValidationError(
                f"Duplicate branch {e.branch!r} on edges leaving {node.id!r}."
            )
        if e.branch not in required:
            raise WorkflowValidationError(
                f"Edge {e.id!r} leaving {node.type} node {node.id!r} has "
                f"unexpected branch {e.branch!r}; allowed: {sorted(required)}."
            )
        seen[e.branch] = e.target
    missing = required - seen.keys()
    if missing:
        raise WorkflowValidationError(
            f"{node.type} node {node.id!r} branches mismatch: "
            f"missing={sorted(missing)}, got={sorted(seen.keys())}."
        )
    return seen


def _route_if_else(node: IfElseNode) -> Callable[[WorkflowStateDict], str]:
    """Router closure for an if-else node.  Evaluates the condition fresh on
    each traversal (not reading from node_results — that can be stale on retry).
    Returns the fallback 'false' on EvalError to avoid wedging the graph.
    """
    expr = node.data.condition or ""

    def _router(state: WorkflowStateDict) -> str:
        if not expr:
            return "false"
        try:
            result = evaluate(expr, state)
        except EvalError:
            return "false"
        return "true" if result else "false"

    return _router


def _route_while(node: WhileNode) -> Callable[[WorkflowStateDict], str]:
    """Router closure for a while node.  Same logic as _route_if_else but
    returns 'body' / 'exit' branch keys.  The executor handles the
    max-iterations check before this router runs.
    """
    expr = node.data.condition or ""

    def _router(state: WorkflowStateDict) -> str:
        if not expr:
            return "exit"
        try:
            result = evaluate(expr, state)
        except EvalError:
            return "exit"
        return "body" if result else "exit"

    return _router


def _route_user_approval(
    node: UserApprovalNode,
) -> Callable[[WorkflowStateDict], str]:
    """Router for user-approval: reads _approval_<node_id> from variables."""

    def _router(state: WorkflowStateDict) -> str:
        variables = state.get("variables") or {}
        decision = variables.get(f"_approval_{node.id}")
        return "approved" if decision == "approved" else "rejected"

    return _router


def _route_decision(node: DecisionNode) -> Callable[[WorkflowStateDict], str]:
    """Router closure for a decision node. Reads the already-computed result
    from node_results (an LLM/judgment call isn't free or idempotent enough
    to repeat during routing, unlike if-else's simpleeval re-evaluation).
    Falls back to the first branch on a missing/malformed result so a
    provider hiccup can't wedge the graph.
    """

    def _fallback() -> str:
        if node.data.mode == "binary":
            return "false"
        assert node.data.options is not None
        return node.data.options[0].label

    def _router(state: WorkflowStateDict) -> str:
        node_results = state.get("node_results") or {}
        result = node_results.get(node.id)
        if not result or "output" not in result:
            return _fallback()
        decision = result["output"].get("decision")
        if node.data.mode == "binary":
            return "true" if decision else "false"
        assert node.data.options is not None
        labels = {o.label for o in node.data.options}
        if isinstance(decision, str) and decision in labels:
            return decision
        return _fallback()

    return _router


_ROUTER_FACTORIES: dict[str, Callable[[Any], Callable[[WorkflowStateDict], str]]] = {
    "if-else": _route_if_else,
    "while": _route_while,
    "user-approval": _route_user_approval,
    "decision": _route_decision,
}


def _edge_sort_key(edge: WorkflowEdge) -> tuple[str, str, str]:
    return (edge.source, edge.target, edge.branch or "")


def _canonical_parts(parts: tuple[Wait, ...]) -> list[tuple[Wait, tuple[WorkflowEdge, ...]]]:
    """Each part with its edges, both in an order that depends only on WHAT the edges
    are, never on the order they were drawn or saved in.

    The barrier's channel name and its relay ids are stored in the checkpoint of
    a paused run, and resume recompiles the live workflow: an edge-order change
    (reconnecting a handle, a Builder rewrite) must not rename them.
    """
    ordered = [(p, tuple(sorted(_wait_edges(p), key=_edge_sort_key))) for p in parts]
    return sorted(ordered, key=lambda item: [_edge_sort_key(e) for e in item[1]])


def _relay_id(step_id: str, edges: tuple[WorkflowEdge, ...], tag: str = "") -> str:
    """`__join_lane__<step>__<tag><hash of the edges>`: stable for the same edges.

    Lane relays (no tag) keep the ids they had when only Joins waited, so a run
    paused before ADR-0040 still finds its relays; internal waits in front of a
    step (tag "all") are new.
    """
    # Record and unit separators, exactly as before ADR-0040: the hash must stay
    # byte-identical or every paused run's relay channel would be renamed.
    content = "\x1e".join("\x1f".join(_edge_sort_key(e)) for e in sorted(edges, key=_edge_sort_key))
    digest = hashlib.sha1(content.encode(), usedforsecurity=False).hexdigest()[:8]
    return f"{JOIN_RELAY_PREFIX}{step_id}__{tag}{digest}"


async def _join_lane_relay(_state: WorkflowStateDict) -> dict[str, Any]:
    """Internal no-op step: a barrier lane member standing in for several
    exclusive incoming edges (or one conditional branch), or an internal wait
    in front of a step. Writes no state and, being added without the events
    wrapper, emits no events: users never see it."""
    return {}


class _BarrierWiring:
    """Turns step plans into LangGraph nodes and edges for `build_graph`.

    A wait for parallel paths (`AllOf`) becomes one barrier,
    `add_edge([members...], target)`, with one member per part. A part that is
    a single plain edge uses its source node itself; any other part (several
    alternative edges, an edge leaving a conditional branch, or a nested wait)
    gets a no-op relay that the edges or branches target instead, because a
    barrier waits on a node finishing, not on one of its branches being
    taken. A wait nested in alternatives (`AnyOf`) gets its own internal node,
    which then feeds the step with a plain edge.
    """

    def __init__(
        self, builder: "StateGraph[Any, Any, Any, Any]", nodes: dict[str, WorkflowNode]
    ) -> None:
        self.builder = builder
        self.nodes = nodes
        self.taken = set(nodes)
        self.relayed: dict[_EdgeKey, str] = {}  # edge -> internal node it now targets
        self.carried: set[_EdgeKey] = set()  # edges replaced by a barrier membership
        self.barriers: list[tuple[list[str], str]] = []
        self.plain: list[tuple[str, str]] = []  # internal node -> what it feeds

    def wire(self, plan: StepPlan) -> None:
        if isinstance(plan.wait, AllOf):
            self._wait_for_all(plan.wait, plan.node_id, plan.node_id)
        elif plan.wait is not None:
            self._route(plan.wait, plan.node_id, plan.node_id)

    def _internal(self, owner: str, edges: tuple[WorkflowEdge, ...], tag: str) -> str:
        node_id = _relay_id(owner, edges, tag)
        while node_id in self.taken:
            node_id += "_"
        self.taken.add(node_id)
        self.builder.add_node(node_id, _join_lane_relay)  # pyright: ignore[reportUnknownMemberType,reportArgumentType]
        return node_id

    def _route(self, wait: Wait, owner: str, target: str) -> None:
        """Make every arrival of `wait` reach `target`, once per arrival."""
        if isinstance(wait, Arrival):
            if target != wait.edge.target:
                self.relayed[_key(wait.edge)] = target
        elif isinstance(wait, AnyOf):
            for part in wait.parts:
                self._route(part, owner, target)
        else:
            # Its own internal node even when `target` is the step: a barrier's
            # target is then only ever triggered by that barrier, which the
            # resume check for runs paused before ADR-0040 relies on.
            hidden = self._internal(owner, tuple(_wait_edges(wait)), "all")
            self._wait_for_all(wait, owner, hidden)
            self.plain.append((hidden, target))

    def _wait_for_all(self, wait: AllOf, owner: str, target: str) -> None:
        members: list[str] = []
        for part, edges in _canonical_parts(wait.parts):
            if (
                isinstance(part, Arrival)
                and self.nodes[part.edge.source].type not in CONDITIONAL_SOURCE_TYPES
            ):
                members.append(part.edge.source)
                self.carried.add(_key(part.edge))
                continue
            relay = self._internal(owner, edges, "")
            members.append(relay)
            self._route(part, owner, relay)
        # Sorted: LangGraph names the barrier channel after its members in list
        # order, and a paused run's progress is stored under that name.
        self.barriers.append((sorted(members), target))


def build_graph(
    workflow: Workflow,
    checkpointer: BaseCheckpointSaver[Any],
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Validate the workflow, compile it into a LangGraph StateGraph, return the compiled graph.

    LangGraph's generic type parameters (StateT, InputT, OutputT, RawInputT) are
    parameterized with Any here — the state type `WorkflowStateDict` is passed
    to the StateGraph constructor at runtime and LangGraph infers reducers from
    it, but pyright can't bridge the runtime-inferred type to the compile-time
    generics. Any is the honest annotation rather than fighting the type system.

    Every step with two or more incoming edges is wired per its `StepPlan`:
    plain edges for alternatives, a barrier (`add_edge([parts...], step)`)
    that waits for every parallel path exactly once otherwise (ADR-0040). A
    step whose inputs cannot be waited for is refused here rather than
    compiled into a graph that runs it twice.
    """
    workflow = workflow.model_copy(update={"edges": dedupe_edges(workflow.edges)})
    validate_workflow_shape(workflow)
    nodes_by_id = {node.id: node for node in workflow.nodes}
    analysis = analyze_barriers(nodes_by_id, workflow.edges)
    if analysis.refusals:
        raise WorkflowValidationError(analysis.refusals[0].message)

    builder: StateGraph[Any, Any, Any, Any] = StateGraph(WorkflowStateDict)

    for node in workflow.nodes:
        if node.type in _VISUAL_ONLY_TYPES:
            continue  # visual-only; skipped at build time per OAB behavior
        executor = build_executor(node)  # may raise NotImplementedError
        arun_with_events = wrap_executor_with_events(executor, node)
        builder.add_node(node.id, arun_with_events)  # pyright: ignore[reportUnknownMemberType,reportArgumentType]

    wiring = _BarrierWiring(builder, nodes_by_id)
    for plan in analysis.plans.values():
        wiring.wire(plan)
    relayed = wiring.relayed

    # Emit normal edges first; conditional edges handled in a second pass.
    for edge in workflow.edges:
        source_node = nodes_by_id[edge.source]
        if source_node.type in CONDITIONAL_SOURCE_TYPES:
            continue  # handled by conditional-edges pass below
        # Skip edges whose source or target is a visual-only node
        if source_node.type in _VISUAL_ONLY_TYPES:
            continue
        if nodes_by_id[edge.target].type in _VISUAL_ONLY_TYPES:
            continue
        key = (edge.source, edge.target, edge.branch)
        if key in wiring.carried:
            continue  # a barrier below carries this edge
        builder.add_edge(edge.source, relayed.get(key, edge.target))  # pyright: ignore[reportUnknownMemberType]
    for source, target in wiring.plain:
        builder.add_edge(source, target)  # pyright: ignore[reportUnknownMemberType]
    for members, target in wiring.barriers:
        builder.add_edge(members, target)  # pyright: ignore[reportUnknownMemberType]

    # Conditional edges pass — AFTER normal edges + all nodes are in place.
    for node in workflow.nodes:
        router_factory = _ROUTER_FACTORIES.get(node.type)
        if router_factory is None:
            continue
        branch_targets = _branch_mapping(
            node, list(workflow.edges), required_branches(node) or set()
        )
        mapping = cast(
            "dict[Hashable, str]",
            {
                branch: relayed.get((node.id, target, branch), target)
                for branch, target in branch_targets.items()
            },
        )
        builder.add_conditional_edges(node.id, router_factory(node), mapping)  # pyright: ignore[reportUnknownMemberType]

    start_id = next(n.id for n in workflow.nodes if n.type == "start")
    end_ids = [n.id for n in workflow.nodes if n.type == "end"]

    builder.add_edge(START, start_id)
    for end_id in end_ids:
        builder.add_edge(end_id, END)

    return builder.compile(checkpointer=checkpointer)  # pyright: ignore[reportUnknownMemberType]


__all__ = [
    "JOIN_RELAY_PREFIX",
    "AllOf",
    "AnyOf",
    "Arrival",
    "BarrierAnalysis",
    "BarrierProblem",
    "MissingBranch",
    "StepPlan",
    "Wait",
    "WorkflowValidationError",
    "analyze_barriers",
    "build_graph",
    "collect_barrier_refusals",
    "collect_missing_branches",
    "collect_workflow_violations",
    "decompose_arrivals",
    "find_barrier_problems",
    "find_missing_branches",
    "plan_step",
    "required_branches",
    "validate_workflow_runnable",
    "validate_workflow_shape",
]
