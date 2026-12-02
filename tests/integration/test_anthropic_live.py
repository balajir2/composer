"""Live Anthropic checks for the SDK 2.x upgrade (ADR-0042).

Run only by `live-provider-smoke.yml` (`-m live`). Each test skips cleanly
when ANTHROPIC_API_KEY is absent. They exercise the paths a unit test cannot:
Haiku 4.5 (forced tool_choice), Sonnet 5.5 (native structured outputs, since
it rejects forced tool_choice) and the guardrails one-word verdict, all
against API version 2026-10-21 without sampling parameters.
"""

import asyncio
import os
from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = [pytest.mark.integration, pytest.mark.live]

HAIKU = "anthropic/claude-haiku-4-5-20251001"
SONNET_5 = "anthropic/claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def _require_anthropic_key() -> None:  # pyright: ignore[reportUnusedFunction]
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY not set - skipping live Anthropic test")


async def _run(client: AsyncClient, middle: dict[str, Any], text: str) -> dict[str, Any]:
    """start -> set-state(lastOutput=text) -> <middle node> -> end; return the final body."""
    nodes: list[dict[str, Any]] = [
        {"id": "s", "type": "start", "position": {"x": 0, "y": 0}, "data": {"label": "S"}},
        {
            "id": "ss",
            "type": "set-state",
            "position": {"x": 100, "y": 0},
            "data": {"label": "SS", "stateKey": "lastOutput", "stateValue": text},
        },
        {**middle, "position": {"x": 200, "y": 0}},
        {"id": "e", "type": "end", "position": {"x": 300, "y": 0}, "data": {"label": "E"}},
    ]
    edges: list[dict[str, Any]] = [
        {"id": "e1", "source": "s", "target": "ss"},
        {"id": "e2", "source": "ss", "target": middle["id"]},
    ]
    # A decision must wire every outcome (true/false, or one edge per option
    # label); the API refuses an unlabelled exit with 422. Other steps have one.
    if middle["type"] == "decision":
        data = middle["data"]
        branches = (
            ["true", "false"]
            if data.get("mode") == "binary"
            else [o["label"] for o in data["options"]]
        )
        edges += [
            {"id": f"e3-{b}", "source": middle["id"], "target": "e", "branch": b} for b in branches
        ]
    else:
        edges.append({"id": "e3", "source": middle["id"], "target": "e"})
    wf = await client.post(
        "/workflows", json={"name": "ADR-0042 live", "nodes": nodes, "edges": edges}
    )
    assert wf.status_code == 201, wf.text
    start = await client.post("/executions", json={"workflowId": wf.json()["id"], "input": ""})
    assert start.status_code == 202, start.text
    execution_id = start.json()["id"]

    deadline = asyncio.get_running_loop().time() + 60.0
    while asyncio.get_running_loop().time() < deadline:
        body: dict[str, Any] = (await client.get(f"/executions/{execution_id}")).json()
        if body["status"] in {"completed", "failed"}:
            return body
        await asyncio.sleep(0.3)
    raise AssertionError(f"Execution {execution_id} did not finish within 60s")


def _decision(model: str, **data: Any) -> dict[str, Any]:
    return {
        "id": "d",
        "type": "decision",
        "data": {"label": "D", "model": model, **data},
    }


async def test_decision_binary_haiku(client: AsyncClient) -> None:
    done = await _run(
        client,
        _decision(
            HAIKU,
            mode="binary",
            instruction="Is the text a greeting?",
        ),
        "Hello there, good morning!",
    )
    assert done["status"] == "completed", done
    out = done["nodeResults"]["d"]["output"]
    assert out["decision"] is True
    assert 0.0 <= out["confidence"] <= 1.0


async def test_decision_choice_haiku(client: AsyncClient) -> None:
    done = await _run(
        client,
        _decision(
            HAIKU,
            mode="choice",
            instruction="Classify the customer message.",
            options=[{"label": "billing"}, {"label": "shipping"}, {"label": "other"}],
        ),
        "I was charged twice for my last invoice.",
    )
    assert done["status"] == "completed", done
    out = done["nodeResults"]["d"]["output"]
    assert out["decision"] == "billing"
    assert 0.0 <= out["confidence"] <= 1.0


async def test_decision_sonnet_5_structured_output(client: AsyncClient) -> None:
    """Sonnet 5.5 rejects forced tool_choice, so this uses method=json_schema."""
    done = await _run(
        client,
        _decision(
            SONNET_5,
            mode="binary",
            instruction="Is the text a greeting?",
        ),
        "Hello there, good morning!",
    )
    assert done["status"] == "completed", done
    out = done["nodeResults"]["d"]["output"]
    assert isinstance(out["decision"], bool)
    assert 0.0 <= out["confidence"] <= 1.0


async def test_guardrails_pii_haiku(client: AsyncClient) -> None:
    done = await _run(
        client,
        {
            "id": "gr",
            "type": "guardrails",
            "data": {
                "label": "GR",
                "piiEnabled": True,
                "actionOnViolation": "warn",
                "model": HAIKU,
            },
        },
        "My name is Alice Johnson, email alice.johnson@example.com, phone 555-123-4567.",
    )
    assert done["status"] == "completed", done
    result = (done.get("variables") or {}).get("_guardrails_result")
    assert isinstance(result, dict), done
    assert result["passed"] is False
    assert "PII detected" in result["violations"]
