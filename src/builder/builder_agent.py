"""Builder agent loop + ephemeral in-memory BuildSession."""

import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.builder.builder_tools import BuilderContext, make_builder_tools
from src.builder.completeness import collect_completeness_issues
from src.builder.diagnostics import build_diagnosis
from src.builder.draft import Draft
from src.builder.layout import compute_layout
from src.builder.node_catalog import is_hidden_from_builder
from src.builder.normalize import normalize_orchestration
from src.builder.prompts import build_system_prompt, describe_canvas
from src.engine.graph_builder import (
    collect_barrier_refusals,
    collect_missing_branches,
    collect_workflow_violations,
    dedupe_edges,
    find_barrier_problems,
    find_missing_branches,
)
from src.engine.workflow import Workflow, WorkflowEdge
from src.executors.agent import unwrap_message_content

MAX_TOOL_ITERATIONS = 12
MAX_REPAIR_ROUNDS = 2
# A repair round fixes a few named items; it gets a smaller tool budget.
REPAIR_ROUND_ITERATIONS = 4
# Anthropic rejects an empty assistant message mid-conversation.
_EMPTY_REPLY = "(done)"
_APPROVE_PATCH = "__APPROVE_PATCH__"
_REJECT_PATCH = "__REJECT_PATCH__"

ModelCatalog = Mapping[str, str | None]


@dataclass
class BuildSession:
    workflow_id: str
    messages: list[BaseMessage] = field(default_factory=list[BaseMessage])
    pending_plan: dict[str, Any] | None = None
    pending_patch: dict[str, Any] | None = None
    last_activity: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_activity = time.monotonic()


def _system_messages(workflow: Workflow, models: ModelCatalog | None) -> list[BaseMessage]:
    canvas = describe_canvas(workflow.nodes, workflow.edges)
    return [SystemMessage(content=build_system_prompt(canvas, models))]


def _draft_system_messages(draft: Draft, models: ModelCatalog | None) -> list[BaseMessage]:
    nodes, edges = draft.snapshot()
    return [SystemMessage(content=build_system_prompt(describe_canvas(nodes, edges), models))]


def _node_dumps(workflow: Workflow) -> dict[str, dict[str, Any]]:
    # Position is excluded: layout repositions every node on every build turn.
    return {n.id: n.model_dump(by_alias=True, exclude={"position"}) for n in workflow.nodes}


def _draft_state(draft: Draft) -> tuple[dict[str, Any], dict[str, Any]]:
    """Everything a tool can change in the draft, for spotting a turn that changed nothing."""
    return (
        {i: n.model_dump(by_alias=True) for i, n in draft.nodes.items()},
        {i: e.model_dump(by_alias=True) for i, e in draft.edges.items()},
    )


def _turn_issues(
    workflow: Workflow,
    ctx: BuilderContext,
    models: ModelCatalog | None,
    before: Mapping[str, dict[str, Any]],
) -> list[str]:
    """Structural violations workflow-wide; content issues only for nodes this turn touched."""
    now = _node_dumps(workflow)
    touched = {node_id for node_id, dump in now.items() if before.get(node_id) != dump}
    requested = {str(e.get("node_id")) for e in ctx.events if e.get("type") == "credential_request"}
    return [
        *collect_workflow_violations(workflow),
        *collect_missing_branches(workflow),
        *collect_barrier_refusals(workflow),
        *collect_completeness_issues(
            workflow, model_catalog=models, credential_requested=requested, only=touched
        ),
    ]


def _turn_advice(workflow: Workflow) -> list[str]:
    """Advisory barrier warnings (a parallel path can skip a waiting step).

    Before ADR-0040 these were refusals the builder had to repair; now the
    canvas runs, so they are passed on as advice rather than forced repairs.
    """
    return [p.message for p in find_barrier_problems(workflow) if not p.blocking]


def _flagged_node_settings(workflow: Workflow, issues: list[str]) -> list[str]:
    """`data` of each node an issue names, minus fields the builder must not see.

    The system prompt's canvas listing carries only id/type/label; without
    this the model repairs a node it cannot read. Issues quote ids as repr
    (`node 'pii'`) or in double quotes (`step "approval-1"`), which is how
    flagged nodes are found. A missing-branch issue names the node by label
    (`step "Label" (node-id)`), so those nodes are matched structurally.
    """
    text = "\n".join(issues)
    flagged = {m.node_id for m in find_missing_branches(workflow) if m.message in issues}
    lines: list[str] = []
    for node in workflow.nodes:
        if node.id not in flagged and repr(node.id) not in text and f'"{node.id}"' not in text:
            continue
        data = node.data.model_dump(by_alias=True, exclude_none=True, mode="json")
        shown = {k: v for k, v in data.items() if k != "label" and not is_hidden_from_builder(k)}
        lines.append(f"- `{node.id}` ({node.type}): {json.dumps(shown, default=str)}")
    return lines


def _repair_prompt(issues: list[str], workflow: Workflow, advice: list[str] | None = None) -> str:
    listed = "\n".join(f"- {i}" for i in issues)
    prompt = (
        "Automatic check: the workflow is not finished. Fix each item with the "
        f"tools, then reply with a one-line summary.\n{listed}"
    )
    if advice:
        prompt += (
            "\n\nAdvisory (the workflow runs; change these only if they are not what the "
            "user wants):\n" + "\n".join(f"- {a}" for a in advice)
        )
    settings = _flagged_node_settings(workflow, issues)
    if settings:
        prompt += "\n\nCurrent settings of those nodes:\n" + "\n".join(settings)
    return prompt


_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def _try_parse_plan(text: str) -> dict[str, Any] | None:
    """Parse the plan JSON, tolerating code fences or a line of prose around it."""
    match = _JSON_OBJECT.search(text)
    if match is None:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict) and isinstance(data.get("stages"), list):  # pyright: ignore[reportUnknownMemberType]
        return cast("dict[str, Any]", data)
    return None


def _extract_text(response: Any) -> str:
    # Claude 5.x replies arrive as content blocks (thinking + text); keep the text only.
    return unwrap_message_content(getattr(response, "content", ""))


async def _tool_loop(
    model: BaseChatModel,
    ctx: BuilderContext,
    session: BuildSession,
    models: ModelCatalog | None = None,
    max_iterations: int = MAX_TOOL_ITERATIONS,
) -> str:
    tools = make_builder_tools(ctx)
    bound = model.bind_tools(tools)
    messages: list[BaseMessage] = [*_draft_system_messages(ctx.draft, models), *session.messages]
    for _ in range(max_iterations):
        response = await bound.ainvoke(messages)
        messages.append(response)
        tool_calls: list[Any] = getattr(response, "tool_calls", None) or []
        if not tool_calls:
            return _extract_text(response)
        for call in tool_calls:
            name: str = call.get("name")
            args: dict[str, Any] = call.get("args") or {}
            tool = next((t for t in tools if t.name == name), None)
            if tool is None:
                result = f"ERROR: unknown tool {name!r}."
            else:
                try:
                    result = await tool.ainvoke(args)
                except Exception as exc:
                    result = f"ERROR: {exc}"
            messages.append(ToolMessage(content=str(result), tool_call_id=call.get("id", "0")))
    return "I couldn't finish that within the iteration budget."


def _diff_workflows(original: Workflow, candidate: Workflow) -> dict[str, Any]:
    """Compute a patch diff between two workflow snapshots."""
    orig_nodes = {n.id: n for n in original.nodes}
    cand_nodes = {n.id: n for n in candidate.nodes}
    added_nodes = [
        n.model_dump(by_alias=True) for i, n in cand_nodes.items() if i not in orig_nodes
    ]
    removed_nodes = [i for i in orig_nodes if i not in cand_nodes]
    changed_nodes = [
        i
        for i in orig_nodes
        if i in cand_nodes
        and orig_nodes[i].model_dump(by_alias=True) != cand_nodes[i].model_dump(by_alias=True)
    ]
    orig_edges = {(e.source, e.target, e.branch) for e in original.edges}
    cand_edges = {(e.source, e.target, e.branch) for e in candidate.edges}
    added_edges = [list(e) for e in cand_edges - orig_edges]
    removed_edges = [list(e) for e in orig_edges - cand_edges]
    return {
        "added_nodes": added_nodes,
        "removed_nodes": removed_nodes,
        "changed_nodes": changed_nodes,
        "added_edges": added_edges,
        "removed_edges": removed_edges,
    }


def _apply_layout(workflow: Workflow) -> Workflow:
    """Reposition builder-generated nodes using the deterministic layered layout.

    ``_try_build_node`` creates every node at ``Position(x=0, y=0)``, so without
    this the canvas would stack the whole graph at the origin. Positions are
    advisory — the user can drag nodes afterward.
    """
    positions = compute_layout(workflow.nodes, workflow.edges)
    nodes = [n.model_copy(update={"position": positions[n.id]}) for n in workflow.nodes]
    return Workflow(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        nodes=nodes,
        edges=workflow.edges,
    )


def _draft_to_workflow(workflow: Workflow, draft: Draft) -> Workflow:
    nodes, edges = draft.snapshot()
    return _apply_layout(
        Workflow(
            id=workflow.id,
            name=workflow.name,
            description=workflow.description,
            nodes=nodes,
            edges=edges,
        )
    )


def _workflow_from_patch(workflow: Workflow, patch: dict[str, Any]) -> Workflow:
    return _apply_layout(
        Workflow(
            id=workflow.id,
            name=workflow.name,
            description=workflow.description,
            nodes=patch["nodes"],
            edges=dedupe_edges([WorkflowEdge.model_validate(e) for e in patch["edges"]]),
        )
    )


async def run_builder_turn(
    *,
    model: BaseChatModel,
    workflow_id: str,
    workflow: Workflow,
    session: BuildSession,
    message: str,
    execution_id: str | None,
    sessionmaker: async_sessionmaker[AsyncSession] | None,
    user_id: str,
    role: str = "user",
    model_catalog: ModelCatalog | None = None,
) -> tuple[list[dict[str, Any]], str, Workflow]:
    """Run one turn. Returns (events, reply, workflow-to-persist)."""
    session.touch()
    events: list[dict[str, Any]] = []
    session.messages.append(HumanMessage(content=message))

    # 1. Approve/reject a pending patch (deterministic; no LLM).
    if message == _APPROVE_PATCH and session.pending_patch is not None:
        updated = _workflow_from_patch(workflow, session.pending_patch)
        session.pending_patch = None
        session.messages.append(AIMessage(content="Patch applied."))
        return (
            [
                {
                    "type": "stage_applied",
                    "node_count": len(updated.nodes),
                    "edge_count": len(updated.edges),
                }
            ],
            "Patch applied.",
            updated,
        )
    if message == _REJECT_PATCH and session.pending_patch is not None:
        session.pending_patch = None
        session.messages.append(AIMessage(content="Patch discarded."))
        return [{"type": "message", "content": "Patch discarded."}], "Patch discarded.", workflow

    # 2. Diagnose turn: propose a patch, do NOT apply.
    if execution_id:
        if sessionmaker is not None:
            diag = await build_diagnosis(
                sessionmaker, execution_id, workflow_id=workflow_id, user_id=user_id, role=role
            )
            if diag is not None:
                session.messages.append(
                    SystemMessage(
                        content=(
                            f"Diagnosis of failed execution {execution_id}: "
                            f"status={diag.status!r}, error={diag.error!r}, "
                            f"node_results={diag.node_results!r}, variables={diag.variables_tail!r}"
                        )
                    )
                )
        ctx = BuilderContext(draft=Draft())
        for node in workflow.nodes:
            ctx.draft.nodes[node.id] = node
        for edge in workflow.edges:
            ctx.draft.edges[edge.id] = edge
        reply = await _tool_loop(model, ctx, session, model_catalog)
        candidate = _draft_to_workflow(workflow, ctx.draft)
        diff = _diff_workflows(workflow, candidate)
        session.pending_patch = {
            "nodes": [n.model_dump(by_alias=True) for n in candidate.nodes],
            "edges": [e.model_dump(by_alias=True) for e in candidate.edges],
        }
        session.messages.append(AIMessage(content=reply))
        events.append({"type": "patch_proposal", "diff": diff, "explanation": reply})
        return events, reply, workflow  # unchanged — nothing applied yet

    # 3. Planning turn.
    if session.pending_plan is None:
        response = await model.ainvoke(
            [*_system_messages(workflow, model_catalog), *session.messages]
        )
        text = _extract_text(response)
        plan = _try_parse_plan(text)
        if plan is not None:
            session.pending_plan = plan
            session.messages.append(AIMessage(content=json.dumps(plan)))
            return (
                [{"type": "plan", "stages": plan.get("stages", [])}],
                ("Here's my plan. Approve it and I'll start building."),
                workflow,
            )
        # Fall through to build if the model didn't return a plan.

    # 4. Build turn.
    ctx = BuilderContext(draft=Draft())
    for node in workflow.nodes:
        ctx.draft.nodes[node.id] = node
    for edge in workflow.edges:
        ctx.draft.edges[edge.id] = edge
    before = _node_dumps(workflow)
    untouched = _draft_state(ctx.draft)
    reply = await _tool_loop(model, ctx, session, model_catalog)
    if _draft_state(ctx.draft) == untouched:
        # A question or chat reply: the tools changed nothing, so the canvas is
        # left exactly as it was (no layout pass, no repair round, nothing saved).
        session.messages.append(AIMessage(content=reply or _EMPTY_REPLY))
        return [*ctx.events], reply, workflow
    normalize_orchestration(ctx.draft)
    updated = _draft_to_workflow(workflow, ctx.draft)
    issues = _turn_issues(updated, ctx, model_catalog, before)
    for _ in range(MAX_REPAIR_ROUNDS):
        if not issues:
            break
        # A HumanMessage, not a SystemMessage: Anthropic only accepts a system
        # prompt at the start of the conversation.
        session.messages.append(AIMessage(content=reply or _EMPTY_REPLY))
        session.messages.append(
            HumanMessage(content=_repair_prompt(issues, updated, _turn_advice(updated)))
        )
        reply = await _tool_loop(
            model, ctx, session, model_catalog, max_iterations=REPAIR_ROUND_ITERATIONS
        )
        normalize_orchestration(ctx.draft)
        updated = _draft_to_workflow(workflow, ctx.draft)
        previous = sorted(issues)
        issues = _turn_issues(updated, ctx, model_catalog, before)
        if sorted(issues) == previous:
            break  # the round fixed nothing; another would only repeat it
    if issues:
        events.append({"type": "message", "content": "Remaining issues: " + "; ".join(issues[:5])})
    advice = _turn_advice(updated)
    if advice:
        events.append({"type": "message", "content": "Note: " + "; ".join(advice[:5])})
    events.extend(ctx.events)
    events.append(
        {
            "type": "stage_applied",
            "node_count": len(updated.nodes),
            "edge_count": len(updated.edges),
        }
    )
    session.messages.append(AIMessage(content=reply or _EMPTY_REPLY))
    return events, reply, updated
