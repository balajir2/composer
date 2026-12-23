from collections.abc import Iterator
from typing import Any

import pytest

from src.engine import progress as progress_mod
from src.engine.context import (
    reset_current_node_id,
    set_current_event_bus,
    set_current_execution_id,
    set_current_node_id,
)
from src.engine.progress import emit_node_progress


class _Store:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def append(self, event: Any) -> int:
        self.events.append(event)
        return len(self.events)


@pytest.fixture
def node_context() -> Iterator[None]:
    token = set_current_node_id("extract_1")
    try:
        yield
    finally:
        reset_current_node_id(token)
        set_current_event_bus(None)
        set_current_execution_id(None)


async def test_emits_node_progress_with_node_id(
    monkeypatch: pytest.MonkeyPatch, node_context: None
) -> None:
    store = _Store()
    notified: list[Any] = []

    async def _notify(execution_id: str, *, seq: int) -> None:
        notified.append((execution_id, seq))

    monkeypatch.setattr(progress_mod, "notify_execution_event", _notify)
    set_current_event_bus(store)  # pyright: ignore[reportArgumentType]
    set_current_execution_id("exec-1")
    await emit_node_progress("Reading pages 1\u20133 of 9")
    event = store.events[0]
    assert event.type == "node_progress"
    assert event.as_json()["nodeId"] == "extract_1"
    assert event.as_json()["message"] == "Reading pages 1\u20133 of 9"
    assert notified == [("exec-1", 1)]


async def test_no_execution_no_event() -> None:
    set_current_execution_id(None)
    await emit_node_progress("ignored")  # must not raise


async def test_store_failure_never_raises(node_context: None) -> None:
    class _Broken:
        async def append(self, _event: Any) -> int:
            raise RuntimeError("db down")

    set_current_event_bus(_Broken())  # pyright: ignore[reportArgumentType]
    set_current_execution_id("exec-1")
    await emit_node_progress("x")
