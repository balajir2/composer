"""Integration -- steps that wait for parallel paths (ADR-0040).

A step whose inputs cannot be waited for follows the missing-branch rule
("warn on save, block run"): the canvas SAVES with a warning naming the step,
while running, publishing and the external invoke are refused with the
user-facing message and no execution row exists. A parallel path that can
finish without reaching a waiting step only warns: the canvas runs. The shapes
the Join-only rules refused (J1, J3) now save cleanly and run.
"""

import secrets
from typing import Any

import pytest
from httpx import AsyncClient

from src.db.models import WorkflowExecution
from tests.integration._rows import Rows

pytestmark = pytest.mark.integration


def _node(node_id: str, kind: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": kind,
        "position": {"x": 0, "y": 0},
        "data": {"label": node_id, **(data or {})},
    }


def _set(node_id: str) -> dict[str, Any]:
    return _node(node_id, "set-state", {"stateKey": f"ran_{node_id}", "stateValue": "yes"})


def _edge(source: str, target: str, branch: str | None = None) -> dict[str, Any]:
    edge: dict[str, Any] = {"id": f"{source}-{target}-{branch}", "source": source, "target": target}
    if branch is not None:
        edge["branch"] = branch
    return edge


def _wf(name: str, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    return {"name": name, "nodes": nodes, "edges": edges}


_START, _END, _JOIN = _node("s", "start"), _node("end", "end"), _node("j", "join")
_IF = _node("c", "if-else", {"condition": "True"})

_IF_D = _node("d", "if-else", {"condition": "True"})

# MIXED: F fans out to two if/else steps whose branches meet at N so that no nesting of
# "wait for all" and "any one of" fits N's inputs (A1/A2, A2/A3, A3/B4 parallel; the rest
# alternatives). Still refused at run.
MIXED = _wf(
    "mixed",
    [
        _START,
        _set("F"),
        _IF,
        _IF_D,
        _set("A1"),
        _set("A2"),
        _set("A3"),
        _set("B4"),
        _set("N"),
        _END,
    ],
    [
        _edge("s", "F"),
        _edge("F", "c"),
        _edge("F", "d"),
        _edge("c", "A1", "true"),
        _edge("c", "A3", "false"),
        _edge("d", "A2", "true"),
        _edge("d", "B4", "false"),
        _edge("A1", "N"),
        _edge("A2", "N"),
        _edge("A3", "N"),
        _edge("A3", "B4"),
        _edge("B4", "N"),
        _edge("N", "end"),
    ],
)
# J1: a and b run in parallel, d runs instead of them. Accepted now: the Join waits for a and
# b behind an internal wait, and for d alone.
J1 = _wf(
    "j1",
    [_START, _IF, _set("f"), _set("a"), _set("b"), _set("d"), _JOIN, _END],
    [
        _edge("s", "c"),
        _edge("c", "f", "true"),
        _edge("f", "a"),
        _edge("f", "b"),
        _edge("a", "j"),
        _edge("b", "j"),
        _edge("c", "d", "false"),
        _edge("d", "j"),
        _edge("j", "end"),
    ],
)
# J2: the "false" path of c ends at end2 without reaching the Join: a warning, and it runs.
J2 = _wf(
    "j2",
    [_START, _set("p"), _set("a"), _IF, _set("b"), _JOIN, _END, _node("end2", "end")],
    [
        _edge("s", "p"),
        _edge("p", "a"),
        _edge("a", "c"),
        _edge("c", "j", "true"),
        _edge("c", "end2", "false"),
        _edge("p", "b"),
        _edge("b", "j"),
        _edge("j", "end"),
    ],
)
# J3: a and b both reach m before the Join. Accepted now: m waits for both.
J3 = _wf(
    "j3",
    [_START, _set("p"), _set("a"), _set("b"), _set("m"), _set("c"), _JOIN, _END],
    [
        _edge("s", "p"),
        _edge("p", "a"),
        _edge("p", "b"),
        _edge("p", "c"),
        _edge("a", "m"),
        _edge("b", "m"),
        _edge("m", "j"),
        _edge("c", "j"),
        _edge("j", "end"),
    ],
)
OK = _wf(
    "ok",
    [_START, _set("p"), _set("a"), _set("a2"), _set("b"), _JOIN, _END],
    [
        _edge("s", "p"),
        _edge("p", "a"),
        _edge("a", "a2"),
        _edge("a2", "j"),
        _edge("p", "b"),
        _edge("b", "j"),
        _edge("j", "end"),
    ],
)

# case -> (workflow, code, node id, message fragment)
CASES = {
    "mixed": (MIXED, "join_mixed_inputs", "N", "mixes parallel paths with alternative paths"),
    "j2": (J2, "join_lane_escapes", "j", 'can finish at "end2" without reaching it'),
}


@pytest.mark.parametrize("case", list(CASES))
async def test_barrier_problem_saves_with_a_warning(client: AsyncClient, case: str) -> None:
    body, code, node_id, fragment = CASES[case]
    created = await client.post("/workflows", json=body)
    assert created.status_code == 201, created.text
    wf_id = created.json()["id"]
    for response in (
        created,
        await client.put(f"/workflows/{wf_id}", json=body),
        await client.get(f"/workflows/{wf_id}"),
    ):
        assert response.status_code in (200, 201), response.text
        (warning,) = [w for w in response.json()["warnings"] if w["code"] == code]
        assert (warning["nodeId"], warning["branch"]) == (node_id, None)
        assert fragment in warning["message"]


@pytest.mark.parametrize("body", [J1, J3], ids=["j1", "j3"])
async def test_formerly_refused_join_shapes_save_cleanly_and_run(
    client: AsyncClient, body: dict[str, Any]
) -> None:
    created = await client.post("/workflows", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["warnings"] == []
    started = await client.post(
        "/executions", json={"workflowId": created.json()["id"], "input": ""}
    )
    assert started.status_code == 202, started.text


async def test_a_lane_escape_only_warns_and_runs(client: AsyncClient) -> None:
    created = await client.post("/workflows", json=J2)
    started = await client.post(
        "/executions", json={"workflowId": created.json()["id"], "input": ""}
    )
    assert started.status_code == 202, started.text


async def test_a_sound_join_saves_without_warnings_and_runs(client: AsyncClient) -> None:
    created = await client.post("/workflows", json=OK)
    assert created.status_code == 201, created.text
    assert created.json()["warnings"] == []
    started = await client.post(
        "/executions", json={"workflowId": created.json()["id"], "input": ""}
    )
    assert started.status_code == 202, started.text


async def test_run_is_refused_before_any_execution_row_exists(
    client: AsyncClient, rows: Rows
) -> None:
    body, _code, _node_id, fragment = CASES["mixed"]
    wf_id = (await client.post("/workflows", json=body)).json()["id"]

    resp = await client.post("/executions", json={"workflowId": wf_id, "input": ""})

    assert resp.status_code == 422, resp.text
    assert fragment in resp.json()["detail"]
    assert await rows.count(WorkflowExecution, WorkflowExecution.workflow_id == wf_id) == 0


async def test_publish_is_refused_then_allowed_once_the_step_is_sound(
    client: AsyncClient,
) -> None:
    wf_id = (await client.post("/workflows", json=MIXED)).json()["id"]
    slug = f"jp-{secrets.token_hex(4)}"

    refused = await client.put(
        f"/workflows/{wf_id}", json={**MIXED, "isProduction": True, "externalSlug": slug}
    )
    assert refused.status_code == 422, refused.text
    assert "mixes parallel paths" in refused.json()["detail"]
    assert (await client.get(f"/workflows/{wf_id}")).json()["isProduction"] is False

    allowed = await client.put(
        f"/workflows/{wf_id}", json={**OK, "isProduction": True, "externalSlug": slug}
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["isProduction"] is True
