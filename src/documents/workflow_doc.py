"""Generated per-workflow pages, built from a stored workflow the viewer may already open.

The input is the route's own ``WorkflowRead`` (redacted nodes plus warnings), so
secrets are masked by the same code the workflow API uses. As defence in depth,
any setting whose name looks like a credential is masked again here.
"""

import heapq
import json
import logging
import re
from collections import defaultdict
from typing import Any, cast
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from src.api.workflows import WorkflowRead
from src.builder.node_catalog import (
    _GUIDE_SKIP,  # pyright: ignore[reportPrivateUsage]
    SECRET_FIELD,
)
from src.db.repos.workflows import WorkflowRecord
from src.engine.graph_builder import analyze_barriers
from src.engine.workflow import JIRA_TOKEN_REDACTED, Workflow
from src.security.encryption import REDACTED_MARKER

_MAX_SETTING_LENGTH = 200
_BRANCHING = {"if-else", "decision", "while"}
_SKIP_SETTINGS = _GUIDE_SKIP | {"inputVariables", "inputs"}
_MARKERS = {REDACTED_MARKER, JIRA_TOKEN_REDACTED}

logger = logging.getLogger(__name__)

# Names whose value is a credential. Broader than the builder's SECRET_FIELD: it also
# catches header names ("X-Custom-Token", "Cookie") and nested keys ("oauthClientSecret").
_SECRET_NAME_PARTS = (
    "token",
    "secret",
    "password",
    "apikey",
    "api-key",
    "api_key",
    "credential",
    "auth",
)
_SECRET_NAMES = {"authorization", "cookie", "set-cookie", "proxy-authorization", "x-api-key"}
_SECRET_QUERY_PARAMS = {
    "api_key",
    "apikey",
    "token",
    "key",
    "sig",
    "signature",
    "secret",
    "password",
    "access_token",
}
_URL = re.compile(r"^https?://", re.IGNORECASE)


def _is_secret_name(name: str) -> bool:
    lowered = name.lower()
    return (
        bool(SECRET_FIELD.search(name))
        or lowered in _SECRET_NAMES
        or any(part in lowered for part in _SECRET_NAME_PARTS)
    )


def _mask_url(url: str) -> str:
    """Drop ``user:pass@`` and mask the values of secret-looking query parameters."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return REDACTED_MARKER
    pieces: list[str] = []
    for piece in parts.query.split("&") if parts.query else []:
        name, eq, _value = piece.partition("=")
        secret = name.lower() in _SECRET_QUERY_PARAMS or _is_secret_name(name)
        pieces.append(f"{name}={REDACTED_MARKER}" if eq and secret else piece)
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc.rpartition("@")[2],
            parts.path,
            "&".join(pieces),
            parts.fragment,
        )
    )


def _mask(value: Any) -> Any:
    """Deep-copy ``value`` with credentials masked, whatever shape they arrive in."""
    if isinstance(value, str):
        if value in _MARKERS:
            return value
        if value.startswith("enc:"):
            return REDACTED_MARKER
        return _mask_url(value) if _URL.match(value) else value
    if isinstance(value, dict):
        source = cast("dict[Any, Any]", value)
        masked: dict[Any, Any] = {}
        pair_name = next(
            (
                source[k]
                for k in ("key", "name")
                if isinstance(source.get(k), str) and "value" in source
            ),
            None,
        )
        pair_secret = isinstance(pair_name, str) and _is_secret_name(pair_name)
        for key, item in source.items():
            is_secret = (isinstance(key, str) and _is_secret_name(key)) or (
                pair_secret and key == "value"
            )
            masked[key] = REDACTED_MARKER if is_secret and item else _mask(item)
        return masked
    if isinstance(value, list):
        return [_mask(item) for item in cast("list[Any]", value)]
    return value


class _DocModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DocNode(_DocModel):
    id: str
    type: str
    label: str
    position: dict[str, float]
    waits: bool
    branch: bool
    loop: bool


class DocEdge(_DocModel):
    source: str
    target: str
    branch: str | None = None


class DocInput(_DocModel):
    name: str
    type: str
    required: bool
    description: str
    default_value: str | None = None


class DocStep(_DocModel):
    id: str
    type: str
    label: str
    settings: list[tuple[str, str]]
    next: list[DocEdge]


class DocWarning(_DocModel):
    code: str
    node_id: str
    branch: str | None = None
    message: str


class WorkflowDoc(_DocModel):
    id: str
    name: str
    description: str | None = None
    owner_id: str | None = None
    status: str
    is_public: bool
    can_edit: bool
    updated_at: str | None = None
    nodes: list[DocNode]
    edges: list[DocEdge]
    inputs: list[DocInput]
    steps: list[DocStep]
    warnings: list[DocWarning]
    outputs: list[str]


def _dicts(items: list[Any]) -> list[dict[str, Any]]:
    return [cast("dict[str, Any]", i) for i in items if isinstance(i, dict)]


def _data(node: dict[str, Any]) -> dict[str, Any]:
    data = node.get("data")
    return cast("dict[str, Any]", data) if isinstance(data, dict) else {}


def _label(node: dict[str, Any]) -> str:
    label = _data(node).get("label")
    return label if isinstance(label, str) and label else str(node["id"])


def _position(node: dict[str, Any]) -> tuple[float, float]:
    pos = node.get("position")
    if not isinstance(pos, dict):
        return 0.0, 0.0
    pos = cast("dict[str, Any]", pos)
    x, y = pos.get("x"), pos.get("y")
    return (
        float(x) if isinstance(x, int | float) else 0.0,
        float(y) if isinstance(y, int | float) else 0.0,
    )


def _waiting(read: WorkflowRead) -> set[str]:
    """Steps the engine plans as barriers (they wait for parallel paths)."""
    try:
        workflow = Workflow.model_validate(
            {"name": read.name, "nodes": read.nodes, "edges": read.edges}
        )
    except ValueError:
        logger.debug(
            "barrier analysis skipped for workflow %s: it does not parse as an engine workflow",
            read.id,
            exc_info=True,
        )
        return set()
    nodes = {n.id: n for n in workflow.nodes}
    return set(analyze_barriers(nodes, list(workflow.edges)).waiting_steps)


def _reach(start: list[str], succ: dict[str, list[str]], stop: str | None = None) -> set[str]:
    seen: set[str] = set()
    todo = list(start)
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        if current == stop:
            continue
        todo.extend(succ.get(current, []))
    return seen


def _loop_members(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], succ: dict[str, list[str]]
) -> set[str]:
    """Each while node, plus the nodes its body reaches that lead back to it."""
    pred: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        pred[str(edge["target"])].append(str(edge["source"]))
    members: set[str] = set()
    for node in nodes:
        if node.get("type") != "while":
            continue
        loop_id = str(node["id"])
        body = [
            str(e["target"]) for e in edges if e["source"] == loop_id and e.get("branch") == "body"
        ]
        forward = _reach(body, succ, stop=loop_id)
        backward = _reach([loop_id], pred)
        members |= {loop_id} | (forward & backward)
    return members


def _run_order(nodes: list[dict[str, Any]], succ: dict[str, list[str]]) -> list[str]:
    """Topological order from Start, ties broken by canvas position.

    Loop re-entry edges (found by a depth-first walk from Start) are ignored so a
    while loop does not block its own body. Nodes Start never reaches follow, in
    canvas order.
    """
    canvas = sorted(
        range(len(nodes)),
        key=lambda i: (_position(nodes[i])[1], _position(nodes[i])[0], i),
    )
    rank = {str(nodes[i]["id"]): n for n, i in enumerate(canvas)}
    ids = [str(n["id"]) for n in nodes]
    start_ids = [str(n["id"]) for n in nodes if n.get("type") == "start"]

    back: set[tuple[str, str]] = set()
    state: dict[str, int] = {}
    for root in sorted(start_ids, key=lambda i: rank[i]):
        if root in state:
            continue
        state[root] = 1
        stack = [(root, iter(sorted(succ.get(root, []), key=lambda i: rank.get(i, 0))))]
        while stack:
            current, children = stack[-1]
            for child in children:
                if child not in rank:
                    continue
                if state.get(child) == 1:
                    back.add((current, child))
                elif child not in state:
                    state[child] = 1
                    stack.append(
                        (child, iter(sorted(succ.get(child, []), key=lambda i: rank.get(i, 0))))
                    )
                    break
            else:
                state[current] = 2
                stack.pop()

    reachable = set(state)
    indegree: dict[str, int] = dict.fromkeys(reachable, 0)
    for source in reachable:
        for target in set(succ.get(source, [])):
            if target in reachable and (source, target) not in back:
                indegree[target] += 1
    heap = [(rank[i], i) for i in reachable if indegree[i] == 0]
    heapq.heapify(heap)
    order: list[str] = []
    while heap:
        _, current = heapq.heappop(heap)
        order.append(current)
        for target in set(succ.get(current, [])):
            if target in reachable and (current, target) not in back:
                indegree[target] -= 1
                if indegree[target] == 0:
                    heapq.heappush(heap, (rank[target], target))
    placed = set(order)
    order.extend(i for i in sorted(ids, key=lambda i: rank[i]) if i not in placed)
    return order


def _setting_text(value: Any) -> str:
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, str):
        text = value
    elif isinstance(value, dict | list | int | float):
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    if len(text) > _MAX_SETTING_LENGTH:
        text = text[: _MAX_SETTING_LENGTH - 1] + "…"
    return text


def _settings(node: dict[str, Any]) -> list[tuple[str, str]]:
    settings: list[tuple[str, str]] = []
    for name, value in _data(node).items():
        if name in _SKIP_SETTINGS or value is None or value in ("", [], {}):
            continue
        if _is_secret_name(name):
            text = value if isinstance(value, str) and value in _MARKERS else REDACTED_MARKER
            settings.append((name, text))
            continue
        settings.append((name, _setting_text(_mask(value))))
    return settings


def _inputs(nodes: list[dict[str, Any]]) -> list[DocInput]:
    start = next((n for n in nodes if n.get("type") == "start"), None)
    if start is None:
        return []
    data = _data(start)
    raw = data.get("inputVariables", data.get("inputs"))
    if not isinstance(raw, list):
        return []
    inputs: list[DocInput] = []
    for item in _dicts(cast("list[Any]", raw)):
        name = item.get("name")
        if not isinstance(name, str):
            continue
        default = item.get("defaultValue")
        if default is not None and _is_secret_name(name):
            default = REDACTED_MARKER
        inputs.append(
            DocInput(
                name=name,
                type=str(item.get("type") or "text"),
                required=bool(item.get("required", False)),
                description=str(item.get("description") or ""),
                default_value=None if default is None else _setting_text(_mask(default)),
            )
        )
    return inputs


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    isoformat = getattr(value, "isoformat", None)
    return str(isoformat()) if callable(isoformat) else str(value)


def workflow_status(read: WorkflowRead | WorkflowRecord) -> str:
    """draft / template / production, from either the API model or the repo record."""
    if read.is_production:
        return "production"
    if read.is_template:
        return "template"
    return "draft"


def build_workflow_doc(read: WorkflowRead, *, can_edit: bool = False) -> WorkflowDoc:
    """The documentation page for one workflow the caller is already allowed to see.

    ``can_edit`` is decided by the caller (the route); this builder stays pure.
    """
    nodes = _dicts(read.nodes)
    edges = _dicts(read.edges)
    known = {str(n["id"]) for n in nodes}
    edges = [e for e in edges if e.get("source") in known and e.get("target") in known]

    succ: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        succ[str(edge["source"])].append(str(edge["target"]))

    waiting = _waiting(read)
    looping = _loop_members(nodes, edges, succ)
    by_id = {str(n["id"]): n for n in nodes}

    def doc_edge(edge: dict[str, Any]) -> DocEdge:
        branch = edge.get("branch")
        return DocEdge(
            source=str(edge["source"]),
            target=str(edge["target"]),
            branch=branch if isinstance(branch, str) else None,
        )

    doc_nodes = [
        DocNode(
            id=str(n["id"]),
            type=str(n.get("type", "")),
            label=_label(n),
            position=dict(zip(("x", "y"), _position(n), strict=True)),
            waits=str(n["id"]) in waiting,
            branch=n.get("type") in _BRANCHING,
            loop=str(n["id"]) in looping,
        )
        for n in nodes
    ]
    steps = [
        DocStep(
            id=node_id,
            type=str(by_id[node_id].get("type", "")),
            label=_label(by_id[node_id]),
            settings=_settings(by_id[node_id]),
            next=[doc_edge(e) for e in edges if e["source"] == node_id],
        )
        for node_id in _run_order(nodes, succ)
        if by_id[node_id].get("type") != "note"
    ]
    step_rank = {s.id: i for i, s in enumerate(steps)}
    outputs = [s.label for s in sorted(steps, key=lambda s: step_rank[s.id]) if s.type == "end"]
    return WorkflowDoc(
        id=read.id,
        name=read.name,
        description=read.description,
        owner_id=read.user_id,
        status=workflow_status(read),
        is_public=read.is_public,
        can_edit=can_edit,
        updated_at=_iso(read.updated_at),
        nodes=doc_nodes,
        edges=[doc_edge(e) for e in edges],
        inputs=_inputs(nodes),
        steps=steps,
        warnings=[
            DocWarning(code=w.code, node_id=w.node_id, branch=w.branch, message=w.message)
            for w in read.warnings
        ],
        outputs=outputs,
    )
