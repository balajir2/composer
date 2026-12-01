"""Integration -- ADR-0040 end to end: the support-ticket example through the real executor,
Postgres checkpointer and event store.

    Start -> Fetch ticket -> { Is it urgent? (if) , Summarise }
    Is it urgent? true  -> Page on-call -> Send summary email
    Is it urgent? false -> End
    Summarise -> Send summary email -> Done (End)

"Send summary email" is reached by two parallel paths (through "Is it urgent?" and through
"Summarise"), so it waits for both and runs once. When the ticket is not urgent, the path
through "Is it urgent?" finishes at End without reaching it: a save-time warning only. The
waiting step's barrier never fires; the run must still complete (not hang, not stay running)
with End's output.
"""

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient

from src.db.models import ExecutionEvent
from tests.integration._rows import Rows

pytestmark = pytest.mark.integration


def _node(
    node_id: str, kind: str, label: str, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": kind,
        "position": {"x": 0, "y": 0},
        "data": {"label": label, **(data or {})},
    }


def _set(node_id: str, label: str, value: str) -> dict[str, Any]:
    return _node(node_id, "set-state", label, {"stateKey": f"ran_{node_id}", "stateValue": value})


def _edge(source: str, target: str, branch: str | None = None) -> dict[str, Any]:
    edge: dict[str, Any] = {"id": f"{source}-{target}-{branch}", "source": source, "target": target}
    if branch is not None:
        edge["branch"] = branch
    return edge


def _ticket(urgent: bool) -> dict[str, Any]:
    return {
        "name": f"Ticket triage ({'urgent' if urgent else 'routine'})",
        "nodes": [
            _node("s", "start", "Start"),
            _set("fetch", "Fetch ticket", "fetched"),
            _node("urgent", "if-else", "Is it urgent?", {"condition": str(urgent)}),
            _set("page", "Page on-call", "paged"),
            _set("summary", "Summarise", "summarised"),
            _set("email", "Send summary email", "emailed"),
            _node("done", "end", "Done"),
            _node("end", "end", "End"),
        ],
        "edges": [
            _edge("s", "fetch"),
            _edge("fetch", "urgent"),
            _edge("urgent", "page", "true"),
            _edge("page", "email"),
            _edge("urgent", "end", "false"),
            _edge("fetch", "summary"),
            _edge("summary", "email"),
            _edge("email", "done"),
        ],
    }


async def _poll_until_terminal(client: AsyncClient, execution_id: str) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + 30.0
    body: dict[str, Any] = {}
    while asyncio.get_running_loop().time() < deadline:
        body = (await client.get(f"/executions/{execution_id}")).json()
        if body["status"] not in {"queued", "running"}:
            return body
        await asyncio.sleep(0.2)
    raise AssertionError(f"Execution {execution_id} did not finish: {body.get('status')}")


async def _started(rows: Rows, execution_id: str) -> list[str]:
    events = await rows.where(ExecutionEvent, ExecutionEvent.execution_id == execution_id)
    return [
        str(e.payload.get("nodeId"))
        for e in sorted(events, key=lambda e: e.seq)
        if e.type == "node_started"
    ]


async def _run(client: AsyncClient, urgent: bool) -> tuple[dict[str, Any], str]:
    created = await client.post("/workflows", json=_ticket(urgent))
    assert created.status_code == 201, created.text
    started = await client.post(
        "/executions", json={"workflowId": created.json()["id"], "input": ""}
    )
    assert started.status_code == 202, started.text
    execution_id = started.json()["id"]
    return await _poll_until_terminal(client, execution_id), execution_id


async def test_ticket_saves_with_a_lane_escape_warning_only(client: AsyncClient) -> None:
    created = await client.post("/workflows", json=_ticket(False))
    assert created.status_code == 201, created.text
    (warning,) = created.json()["warnings"]
    assert warning["code"] == "join_lane_escapes"
    assert warning["nodeId"] == "email"
    assert warning["message"] == (
        'Step "Send summary email" (email) waits for every parallel path, but the path '
        'through "Is it urgent?" (urgent) can finish at "End" (end) without reaching it; '
        'when that happens "Send summary email" (email) will not run.'
    )


async def test_urgent_ticket_sends_the_summary_once(client: AsyncClient, rows: Rows) -> None:
    final, execution_id = await _run(client, urgent=True)
    assert final["status"] == "completed", final
    started = await _started(rows, execution_id)
    assert started.count("email") == 1, started
    assert started.count("done") == 1, started
    assert "end" not in started
    assert final["variables"]["ran_email"] == "emailed"
    assert final["output"] == "emailed"  # Done's output: the only End that finished


async def test_routine_ticket_completes_without_the_waiting_step(
    client: AsyncClient, rows: Rows
) -> None:
    final, execution_id = await _run(client, urgent=False)
    assert final["status"] == "completed", final
    assert final.get("error") is None
    started = await _started(rows, execution_id)
    assert "email" not in started and "done" not in started, started
    assert started.count("end") == 1, started
    assert started.count("summary") == 1
    assert "ran_email" not in final["variables"]
    assert final["output"] == "summarised"  # End's output: the last step before it
