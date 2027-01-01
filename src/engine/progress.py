"""Progress from inside a running step ("Reading pages 31\u201333 of 107").

Never raises: progress is informational, and losing one update must not fail a
step that is doing real, possibly expensive work.
"""

import logging

from src.engine.context import (
    get_current_event_bus,
    get_current_execution_id,
    get_current_node_id,
)
from src.engine.events import ExecutionEvent
from src.engine.events_notify import notify_execution_event

logger = logging.getLogger(__name__)


async def emit_node_progress(message: str) -> None:
    execution_id = get_current_execution_id()
    node_id = get_current_node_id()
    store = get_current_event_bus()
    if execution_id is None or node_id is None or store is None:
        return
    event = ExecutionEvent(
        type="node_progress",
        execution_id=execution_id,
        payload={"nodeId": node_id, "message": message},
    )
    try:
        seq = await store.append(event)
        await notify_execution_event(execution_id, seq=seq)
    except Exception:
        logger.exception("Failed to persist node_progress for execution %s", execution_id)


__all__ = ["emit_node_progress"]
