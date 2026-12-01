"""LangGraphExecutor — the orchestrator that bridges HTTP and LangGraph.

Responsibilities:
  - Create WorkflowExecution rows (thread_id generation)
  - Compile the graph and drive execution
  - Persist terminal state (status, output, node_results, variables, error)

Short-session rule: the executor holds an ``async_sessionmaker`` and opens one short
session per database step (load, workflow read, each guarded transition), closing it
before any graph run, email or event emit. No session spans slow work.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command  # pyright: ignore[reportUnknownVariableType]
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.config import get_settings
from src.db.repos import executions as executions_repo
from src.db.repos import workflows as workflows_repo
from src.db.repos.executions import ExecutionRecord
from src.db.types import utcnow
from src.engine.approval_email import send_approval_email
from src.engine.context import (
    LangSmithConfig,
    set_current_event_bus,
    set_current_execution_id,
    set_current_langsmith,
    set_current_sessionmaker,
)
from src.engine.events import EventType, ExecutionEvent
from src.engine.events_notify import notify_execution_event
from src.engine.events_pg import PostgresEventStore
from src.engine.execution_control import ExecutionStopped, ensure_execution_running
from src.engine.graph_builder import JOIN_RELAY_PREFIX, build_graph
from src.engine.state import initial_state
from src.engine.workflow import Workflow

logger = logging.getLogger(__name__)


class _ExecutionDeadlineExceeded(TimeoutError):
    """Composer's graph-invocation budget expired."""


class CheckpointMissing(Exception):
    """A resume found no checkpoint for the run; it must not restart the graph."""


class CheckpointReadFailed(Exception):
    """Probing the run's checkpoint failed before the graph ran; the saved state is intact."""


class CheckpointIncompatible(Exception):
    """A paused run's saved Join progress does not fit the workflow as it is now."""


_CHECKPOINT_INCOMPATIBLE_MESSAGE = (
    "The workflow was changed while this run was paused, in a way that the run cannot "
    "continue from (a Join now waits for different paths). Start a new run."
)


def _wiring_changed_message(step: str) -> str:
    return (
        f'This run was paused before step "{step}" waited for all of its parallel paths, and '
        f"one of those paths had already reached it. Continuing could run it before the other "
        f"paths finish, or leave it waiting forever. Start a new run."
    )


def _predecessors(compiled: Any) -> dict[str, set[str]]:
    """For each node of the compiled graph, the nodes whose edges, branches or barriers lead
    into it."""
    builder = getattr(compiled, "builder", None)
    out: dict[str, set[str]] = {}
    if builder is None:
        return out
    for start, end in cast("set[tuple[str, str]]", getattr(builder, "edges", set())):
        out.setdefault(end, set()).add(start)
    branches = cast("dict[str, dict[str, Any]]", getattr(builder, "branches", {}))
    for start, specs in branches.items():
        for spec in specs.values():
            for end in cast("dict[Any, str]", getattr(spec, "ends", None) or {}).values():
                out.setdefault(end, set()).add(start)
    waiting = cast("set[tuple[tuple[str, ...], str]]", getattr(builder, "waiting_edges", set()))
    for starts, end in waiting:
        out.setdefault(end, set()).update(starts)
    return out


def _upstream(predecessors: dict[str, set[str]], node: str) -> set[str]:
    seen: set[str] = set()
    stack = list(predecessors.get(node, ()))
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(predecessors.get(current, ()))
    return seen


def _waiting_step(target: str) -> str:
    """The user's step behind a barrier target: itself, or the step an internal wait feeds."""
    if target.startswith(JOIN_RELAY_PREFIX):
        return target[len(JOIN_RELAY_PREFIX) :].rsplit("__", 1)[0]
    return target


def _transition_succeeded(execution_id: str, intended_status: str, updated: int) -> bool:
    """Report a lost compare-and-set without exposing execution payloads."""
    if updated != 1:
        logger.info(
            "Execution %s did not transition to %s",
            execution_id,
            intended_status,
            extra={
                "execution_id": execution_id,
                "transition_source": "executor",
                "previous_status": "running",
                "intended_status": intended_status,
                "transition_outcome": "lost",
            },
        )
    return updated == 1


def _extract_pending_info(snapshot: Any) -> dict[str, Any]:
    """Extract {node_id, prompt} from snapshot.tasks[*].interrupts.

    Returns an empty dict if no interrupt payload is found.
    """
    tasks = getattr(snapshot, "tasks", None) or ()
    for task in tasks:
        interrupts = getattr(task, "interrupts", None) or ()
        for interrupt_obj in interrupts:
            value = getattr(interrupt_obj, "value", None)
            if isinstance(value, dict):
                return cast("dict[str, Any]", value)
    return {}


class LangGraphExecutor:
    """Orchestrates workflow execution via LangGraph and SQLAlchemy."""

    def __init__(
        self,
        *,
        sessionmaker: async_sessionmaker[AsyncSession],
        checkpointer: BaseCheckpointSaver[Any],
        event_bus: PostgresEventStore | None = None,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.checkpointer = checkpointer
        self.event_bus = event_bus

    async def _emit(
        self,
        event_type: EventType,
        execution_id: str,
        payload: dict[str, Any],
    ) -> None:
        """Append + notify, but never raise.

        `run()`/`resume()` call this AFTER state-mutating writes (e.g.
        `_mark_completed`, `_mark_waiting_approval`) have already committed
        the real outcome to Postgres. A network hiccup on the event-log
        side (event insert or the NOTIFY call) must not propagate
        into the outer `try/except`, which would overwrite an already-
        correct "completed"/"waiting_approval" status with "failed" —
        corrupting the real execution outcome over a telemetry failure.
        Self-guarding here means every call site (including the
        `workflow_started` emit in both `run()` and `resume()`) is safe by construction.
        """
        if self.event_bus is None:
            return
        try:
            event = ExecutionEvent(type=event_type, execution_id=execution_id, payload=payload)
            seq = await self.event_bus.append(event)
            await notify_execution_event(execution_id, seq=seq)
        except Exception:
            logger.exception("Failed to emit %s event for execution %s", event_type, execution_id)

    async def start_execution(
        self,
        *,
        workflow_id: str,
        input: Any,
        user_id: str | None,
        idempotency_key: str | None = None,
    ) -> ExecutionRecord:
        """Create the execution row (status=queued) and commit it.

        P1-2: the row starts life as `queued`, not `running` — the caller
        (src/api/executions.py's create_execution) enqueues a Cloud Task
        rather than running this execution inline, and the row only
        becomes `running` once POST /internal/claim-and-run actually
        claims it (src/api/internal.py). A row that never gets claimed
        (e.g. the Cloud Tasks enqueue itself fails) stays visibly
        `queued` rather than lying about being `running`.

        Raises ``AlreadyExists`` when the (workflow, user, idempotency key) is taken.
        """
        async with self.sessionmaker() as session:
            record = await executions_repo.create(
                session,
                workflow_id=workflow_id,
                user_id=user_id,
                input=input,
                thread_id=str(uuid.uuid4()),
                idempotency_key=idempotency_key,
            )
            await session.commit()
        return record

    async def _load_execution(self, execution_id: str) -> ExecutionRecord | None:
        """Load and return the execution row (short session), or None if not found."""
        async with self.sessionmaker() as session:
            return await executions_repo.get(session, execution_id)

    async def _prepare_compiled(
        self, execution: ExecutionRecord
    ) -> tuple[Any, Any, dict[str, Any]]:
        """Load workflow, build graph, prepare state + LangGraph config.

        Returns (compiled_graph, state, langgraph_config).
        """
        # Short session: closed before the graph is built and the run starts.
        async with self.sessionmaker() as session:
            workflow_row = await workflows_repo.get(session, execution.workflow_id)
        if workflow_row is None:
            raise RuntimeError(f"Workflow {execution.workflow_id!r} not found")

        workflow = Workflow.model_validate(
            {
                "id": workflow_row.id,
                "name": workflow_row.name,
                "nodes": workflow_row.nodes,
                "edges": workflow_row.edges,
            }
        )
        compiled = build_graph(workflow, self.checkpointer)

        state = initial_state(execution.input if execution.input is not None else "")
        if execution.user_id:
            state["user_id"] = execution.user_id  # Phase 7a

        settings = get_settings()
        ls_config = (
            LangSmithConfig(
                tracing_v2=settings.langchain_tracing_v2,
                project=settings.langchain_project,
                endpoint=settings.langchain_endpoint,
                api_key=settings.langchain_api_key,
            )
            if settings.langchain_tracing_v2
            else None
        )
        set_current_langsmith(ls_config)
        set_current_sessionmaker(self.sessionmaker)
        set_current_execution_id(execution.id)
        set_current_event_bus(self.event_bus)

        lg_config: dict[str, Any] = {"configurable": {"thread_id": execution.thread_id}}
        return compiled, state, lg_config

    async def _has_checkpoint(self, thread_id: str) -> bool:
        """Whether the saver holds any checkpoint for the thread (a resume needs one)."""
        probe: Any = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
        return await self.checkpointer.aget_tuple(probe) is not None

    async def _assert_barriers_carry_over(self, compiled: Any, thread_id: str) -> None:
        """Refuse a resume whose saved progress does not fit the compiled graph's barriers.

        Resume compiles the LIVE workflow and the current wiring, so the checkpoint
        may come from another shape:

        * A barrier keeps its progress in a `join:<members>:<step>` channel. An edit
          that changes a step's parallel paths while the run is paused renames that
          channel; LangGraph would drop the progress and the step would never fire,
          yet the run would end looking complete.
        * A run paused before ADR-0040 (only Joins waited) reached a step that now
          waits over plain edges. If the step is mid-wait -- some of its parallel
          paths have arrived and others have not -- those arrivals cannot be
          replayed into the new barrier: the step already ran (or is about to run)
          early, and the barrier would never fire for the rest. If every path has
          arrived and the step consumed its trigger, it is done and the run resumes;
          if no path has arrived yet, the new barrier simply collects them.

        Both refusals fail the run with `checkpoint_incompatible` before anything
        runs. A path has arrived when its member node finished (committed, per
        `versions_seen`, or in the paused superstep, per its pending `node_results`
        write); a relay lane has arrived when a step feeding the relay finished.
        Even when every lane has arrived, the step is mid-wait while any step that
        can still reach it has a trigger waiting (a token still on its way, or the
        step's own second run).
        """
        probe: Any = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
        head = await self.checkpointer.aget_tuple(probe)
        checkpoint = getattr(head, "checkpoint", None)
        channels = getattr(compiled, "channels", None)
        if not isinstance(checkpoint, dict) or channels is None:
            return
        saved = cast("dict[str, Any]", checkpoint)
        values = saved.get("channel_values")
        if isinstance(values, dict):
            for name, value in cast("dict[str, Any]", values).items():
                if name.startswith("join:") and value and name not in channels:
                    raise CheckpointIncompatible(_CHECKPOINT_INCOMPATIBLE_MESSAGE)

        written: set[str] = set(cast("dict[str, Any]", saved.get("channel_versions") or {}))
        seen = cast("dict[str, Any]", saved.get("versions_seen") or {})
        pending_channels: set[str] = set()
        finished: set[str] = set(seen)
        finished_while_paused: set[str] = set()
        for _task, channel, value in cast(
            "list[tuple[str, str, Any]]", getattr(head, "pending_writes", None) or []
        ):
            written.add(channel)
            pending_channels.add(channel)
            if channel == "node_results" and isinstance(value, dict):
                finished_while_paused.update(str(k) for k in cast("dict[str, Any]", value))
        finished |= finished_while_paused
        predecessors = _predecessors(compiled)

        def arrived(member: str) -> bool:
            if member.startswith(JOIN_RELAY_PREFIX):
                feeders = predecessors.get(member, set())
                return member in finished or any(f in finished for f in feeders)
            return member in finished

        live = cast("dict[str, Any]", values if isinstance(values, dict) else {})

        def trigger_pending(step: str) -> bool:
            # `branch:to:<step>` is an ephemeral trigger: LangGraph clears it once the
            # step has consumed it, so a saved value means the step is still to run --
            # unless it ran in the paused superstep, whose clean-up was not committed.
            channel = f"branch:to:{step}"
            if channel in pending_channels:
                return True
            return channel in live and step not in finished_while_paused

        for name in channels:
            if not (isinstance(name, str) and name.startswith("join:")) or name in written:
                continue
            _, members, target = name.split(":", 2)
            step = _waiting_step(target)
            lanes = [arrived(m) for m in members.split("+")]
            if not any(lanes):
                continue  # nothing reached the step under the old wiring
            if not all(lanes):
                raise CheckpointIncompatible(_wiring_changed_message(step))
            # Every lane looks arrived, but a lane whose feeder was a conditional may have
            # taken a longer branch whose token is still on its way: any step that can
            # still reach this one with a trigger waiting means the step is mid-wait.
            in_transit = {step, target} | _upstream(predecessors, target)
            if any(trigger_pending(n) for n in in_transit):
                raise CheckpointIncompatible(_wiring_changed_message(step))

    async def _mark_completed(
        self, execution_id: str, final_state: dict[str, Any], *, attempt_id: str | None = None
    ) -> bool:
        """Persist completion results only while the execution is running."""
        final_vars: dict[str, Any] = final_state.get("variables") or {}
        final_outputs: dict[str, Any] = final_state.get("final_outputs") or {}
        # final_outputs is keyed by End-node id (see src/executors/end.py).
        # The common case is exactly one End that finished -- collapse to a
        # plain scalar so the persisted `output` is byte-for-byte identical
        # to every existing single-End workflow's historical behavior. An End
        # reached by parallel paths waits for them and finishes once
        # (ADR-0040), so it contributes one entry; several entries mean
        # several different End steps finished (independent parallel paths
        # each with its own End), and the full dict is persisted instead of
        # picking one arbitrarily. When a waiting step never ran because one
        # of its paths finished at another End (a lane escape), only that End
        # is here, and the run completes with its output.
        # Tuple-unpack / falsy checks (not `or`) so a legitimately falsy
        # value (0, False, "", [], {}) isn't discarded (P0-7).
        if len(final_outputs) == 1:
            (output_value,) = final_outputs.values()
        elif len(final_outputs) > 1:
            output_value = final_outputs
        else:
            output_value = final_vars.get("lastOutput")
        async with self.sessionmaker() as session:
            won = await executions_repo.mark_completed_if_running(
                session,
                execution_id,
                output=output_value,
                variables=final_vars,
                node_results=final_state.get("node_results") or {},
                now=utcnow(),
                attempt_id=attempt_id,
            )
            await session.commit()
        updated = 1 if won else 0
        return _transition_succeeded(execution_id, "completed", updated)

    async def _mark_waiting_approval(
        self,
        execution_id: str,
        pending_info: dict[str, Any],
        existing_vars: dict[str, Any] | None,
        pending_since: str,
        *,
        attempt_id: str | None = None,
    ) -> bool:
        """Persist waiting_approval status + pending node/prompt into variables.

        Merges pending markers into existing_vars so pre-interrupt state is preserved.

        `pending_since` is computed once by the caller (not here) so the exact
        same timestamp is stamped into `variables` AND threaded into the
        emailed approve/reject tokens' `pending_since` claim — the two must
        match byte-for-byte for the approval-email endpoint's pause-instance
        guard to accept a token issued for this pause.
        """
        merged: dict[str, Any] = {**(existing_vars or {})}
        merged["_pending_approval_node"] = pending_info.get("node_id")
        merged["_pending_approval_prompt"] = pending_info.get("prompt")
        merged["_pending_approval_since"] = pending_since

        async with self.sessionmaker() as session:
            won = await executions_repo.mark_waiting_approval_if_running(
                session, execution_id, variables=merged, now=utcnow(), attempt_id=attempt_id
            )
            await session.commit()
        updated = 1 if won else 0
        return _transition_succeeded(execution_id, "waiting_approval", updated)

    async def _mark_failed(
        self,
        execution_id: str,
        exc: Exception,
        *,
        failure_code: str = "execution_error",
        attempt_id: str | None = None,
    ) -> bool:
        """Persist failure details only while the execution is running."""
        async with self.sessionmaker() as session:
            won = await executions_repo.mark_failed_if_running(
                session,
                execution_id,
                error=f"{type(exc).__name__}: {exc}",
                failure_code=failure_code,
                now=utcnow(),
                attempt_id=attempt_id,
            )
            await session.commit()
        updated = 1 if won else 0
        return _transition_succeeded(execution_id, "failed", updated)

    async def _invoke_with_timeout(self, awaitable: Awaitable[dict[str, Any]]) -> dict[str, Any]:
        runtime = get_settings().execution_max_runtime_seconds
        deadline = asyncio.timeout(runtime)
        try:
            async with deadline:
                return await awaitable
        except TimeoutError as exc:
            if deadline.expired():
                raise _ExecutionDeadlineExceeded(
                    f"Execution exceeded its {runtime}-second processing budget"
                ) from exc
            raise

    async def run(self, execution_id: str, *, attempt_id: str | None = None) -> None:
        """Drive the compiled graph to completion and persist results.

        Exceptions are caught here — they're recorded on the execution row so
        the API caller sees status='failed' rather than a background crash.

        LangGraph >= 0.2.x catches GraphInterrupt internally in ainvoke and
        returns cleanly with pre-interrupt state.  After ainvoke returns, we
        inspect compiled.aget_state(config) to detect a pending pause:
        snapshot.next is a non-empty tuple when the graph is paused.
        """
        execution = await self._load_execution(execution_id)
        if execution is None:
            logger.error("Execution %s not found at run time", execution_id)
            return

        try:
            await ensure_execution_running(self.sessionmaker, execution_id)
            await self._emit("workflow_started", execution_id, {"status": "running"})
            compiled, state, lg_config = await self._prepare_compiled(execution)

            final_state = await self._invoke_with_timeout(compiled.ainvoke(state, config=lg_config))

            snapshot = await compiled.aget_state(lg_config)  # pyright: ignore[reportUnknownMemberType]
            if snapshot.next:  # non-empty tuple → graph is paused at an interrupt
                logger.info("Execution %s paused at user-approval node", execution_id)
                pending_info = _extract_pending_info(snapshot)
                existing_vars: dict[str, Any] = {}
                if isinstance(final_state.get("variables"), dict):
                    existing_vars = final_state["variables"]
                pending_since = datetime.now(UTC).isoformat()
                if await self._mark_waiting_approval(
                    execution_id, pending_info, existing_vars, pending_since, attempt_id=attempt_id
                ):
                    await send_approval_email(
                        execution_id=execution_id,
                        node_id=str(pending_info.get("node_id", "")),
                        prompt=str(pending_info.get("prompt", "")),
                        approver_email=str(pending_info.get("approver_email", "")),
                        approver_cc=str(pending_info.get("approver_cc", "")) or None,
                        pending_since=pending_since,
                        attachment_path=str(pending_info.get("attachment_path", "")) or None,
                    )
                    await self._emit(
                        "approval_required",
                        execution_id,
                        {
                            "node_id": pending_info.get("node_id"),
                            "prompt": pending_info.get("prompt"),
                            "status": "waiting_approval",
                        },
                    )
                return

            if await self._mark_completed(execution_id, final_state, attempt_id=attempt_id):
                await self._emit(
                    "workflow_completed",
                    execution_id,
                    {"status": "completed"},
                )

        except ExecutionStopped as stopped:
            logger.info("Execution %s stopped with status %s", execution_id, stopped.status)
            return
        except _ExecutionDeadlineExceeded as exc:
            logger.warning("Execution %s timed out", execution_id)
            if await self._mark_failed(
                execution_id, exc, failure_code="execution_timeout", attempt_id=attempt_id
            ):
                await self._emit("workflow_completed", execution_id, {"status": "failed"})
        except Exception as exc:
            logger.exception("Execution %s failed", execution_id)
            if await self._mark_failed(execution_id, exc, attempt_id=attempt_id):
                # _emit is self-guarding (never raises) — no outer try/except needed.
                await self._emit(
                    "workflow_completed",
                    execution_id,
                    {"status": "failed"},
                )

    async def resume(
        self, execution_id: str, decision: str, *, attempt_id: str | None = None
    ) -> None:
        """Continue a paused execution with a user decision (approved/rejected).

        Loads the checkpoint from the official Postgres saver and feeds the decision via
        Command(resume=decision).  A run with no checkpoint fails with
        ``failure_code="checkpoint_missing"``, and a failed probe with
        ``"checkpoint_sync_failed"``; neither restarts the graph.  If another user-approval node
        is hit during resume, the execution is marked waiting_approval again.
        """
        execution = await self._load_execution(execution_id)
        if execution is None:
            logger.error("Execution %s not found at resume time", execution_id)
            return

        try:
            await ensure_execution_running(self.sessionmaker, execution_id)
            try:
                has_checkpoint = await self._has_checkpoint(execution.thread_id)
            except Exception as read_exc:
                # Not "execution_error": the graph never ran and the saved state is intact, so
                # the run can be retried. Log the class only (messages may carry conninfo).
                logger.error(
                    "Execution %s checkpoint read failed (%s)",
                    execution_id,
                    type(read_exc).__name__,
                )
                raise CheckpointReadFailed(type(read_exc).__name__) from None
            if not has_checkpoint:
                raise CheckpointMissing(execution.id)
            await self._emit("workflow_started", execution_id, {"status": "running"})
            compiled, _state, lg_config = await self._prepare_compiled(execution)
            await self._assert_barriers_carry_over(compiled, execution.thread_id)

            final_state = await self._invoke_with_timeout(
                compiled.ainvoke(
                    Command(resume=decision),  # pyright: ignore[reportArgumentType]
                    config=lg_config,
                )
            )

            snapshot = await compiled.aget_state(lg_config)  # pyright: ignore[reportUnknownMemberType]
            if snapshot.next:  # non-empty tuple → chained pause (another user-approval downstream)
                logger.info("Execution %s paused again at another user-approval node", execution_id)
                pending_info = _extract_pending_info(snapshot)
                existing_vars: dict[str, Any] = {}
                if isinstance(final_state.get("variables"), dict):
                    existing_vars = final_state["variables"]
                pending_since = datetime.now(UTC).isoformat()
                if await self._mark_waiting_approval(
                    execution_id, pending_info, existing_vars, pending_since, attempt_id=attempt_id
                ):
                    await send_approval_email(
                        execution_id=execution_id,
                        node_id=str(pending_info.get("node_id", "")),
                        prompt=str(pending_info.get("prompt", "")),
                        approver_email=str(pending_info.get("approver_email", "")),
                        approver_cc=str(pending_info.get("approver_cc", "")) or None,
                        pending_since=pending_since,
                        attachment_path=str(pending_info.get("attachment_path", "")) or None,
                    )
                    await self._emit(
                        "approval_required",
                        execution_id,
                        {
                            "node_id": pending_info.get("node_id"),
                            "prompt": pending_info.get("prompt"),
                            "status": "waiting_approval",
                        },
                    )
                return

            if await self._mark_completed(execution_id, final_state, attempt_id=attempt_id):
                await self._emit(
                    "workflow_completed",
                    execution_id,
                    {"status": "completed"},
                )

        except ExecutionStopped as stopped:
            logger.info(
                "Execution %s stopped during resume with status %s", execution_id, stopped.status
            )
            return
        except CheckpointMissing as exc:
            logger.error("Execution %s has no checkpoint to resume", execution_id)
            if await self._mark_failed(
                execution_id, exc, failure_code="checkpoint_missing", attempt_id=attempt_id
            ):
                await self._emit("workflow_completed", execution_id, {"status": "failed"})
        except CheckpointIncompatible as exc:
            logger.error(
                "Execution %s cannot resume: its barrier progress no longer fits", execution_id
            )
            if await self._mark_failed(
                execution_id, exc, failure_code="checkpoint_incompatible", attempt_id=attempt_id
            ):
                await self._emit("workflow_completed", execution_id, {"status": "failed"})
        except CheckpointReadFailed as exc:
            # Wire value kept from phase 5 (dashboards, stored rows); since phase 7 it means a
            # failed read.
            if await self._mark_failed(
                execution_id, exc, failure_code="checkpoint_sync_failed", attempt_id=attempt_id
            ):
                await self._emit("workflow_completed", execution_id, {"status": "failed"})
        except _ExecutionDeadlineExceeded as exc:
            logger.warning("Execution %s timed out during resume", execution_id)
            if await self._mark_failed(
                execution_id, exc, failure_code="execution_timeout", attempt_id=attempt_id
            ):
                await self._emit("workflow_completed", execution_id, {"status": "failed"})
        except Exception as exc:
            logger.exception("Execution %s failed during resume", execution_id)
            if await self._mark_failed(execution_id, exc, attempt_id=attempt_id):
                # _emit is self-guarding (never raises) — no outer try/except needed.
                await self._emit(
                    "workflow_completed",
                    execution_id,
                    {"status": "failed"},
                )


__all__ = ["LangGraphExecutor"]
