"""Internal-only endpoints secured by Google-signed OIDC push auth (P1-2).

Not part of the public API surface; secured by OIDC token verification
(when CLOUD_TASKS_SERVICE_ACCOUNT is set) rather than user auth, since
the callers are Cloud Tasks and Cloud Scheduler, not end users:

  - POST /internal/claim-and-run — Cloud Tasks delivery target. Claims
    the execution via SELECT ... FOR NO KEY UPDATE SKIP LOCKED (the pattern
    validated in scripts/poc_persistence_row_lock.py, ADR-0031) before
    running it — this, not Cloud Tasks' delivery guarantee, is what
    prevents two concurrent deliveries of the same task from
    double-running an execution.
  - POST /internal/sweep — Cloud Scheduler target (P1-2/P1-4). Runs all
    four maintenance sweeps (orphaned attempts, optional expired approvals,
    expired leases, old execution_events) once per invocation. See the
    2026-07-14 revision note in
    docs/superpowers/plans/2026-07-13-durable-execution-cloud-tasks.md's
    Task 11: this replaces relying on the in-process `_sweeper_loop`
    background task for lease expiry + retention cleanup, since that
    loop requires `--no-cpu-throttling` (removed as the dominant Cloud
    Run cost driver) to keep ticking between requests. A real inbound
    HTTP request needs no background CPU allocation.

Both endpoints share `_verify_internal_oidc`: Cloud Tasks and Cloud
Scheduler both authenticate push requests the same way (a Google-signed
OIDC token asserting a specific service-account identity), so one
verification function serves both rather than duplicating the logic.

Because these are real inbound HTTP requests (not BackgroundTasks
callbacks), Cloud Run keeps the instance alive for their full duration,
directly closing the scale-to-zero gap this subsystem exists to close.
"""

from __future__ import annotations

import asyncio
import json as _json
import logging
from contextlib import suppress
from contextvars import Context as ContextVarsContext
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token
from opentelemetry import context as otel_context
from pydantic import BaseModel, ConfigDict, Field

from src.api._runnable import blocking_warnings
from src.api.app_state import get_checkpointer, get_event_bus
from src.config import get_settings
from src.db.repos import cloud_storage as cloud_storage_repo
from src.db.repos import executions as executions_repo
from src.db.repos import workflows as workflows_repo
from src.db.runtime import require_sessionmaker
from src.db.types import utcnow
from src.engine.langgraph_executor import LangGraphExecutor
from src.engine.workflow import FileTriggerNode
from src.execution.cloud_tasks import enqueue_execution
from src.integrations.google_drive.oauth import get_valid_drive_access_token
from src.maintenance.execution_sweeper import (
    sweep_expired_approvals,
    sweep_expired_leases,
    sweep_old_execution_events,
    sweep_orphaned_running,
    sweep_terminal_open_attempts,
)
from src.storage_providers.google_drive import GoogleDriveProvider
from src.storage_providers.text_extraction import extract_text
from src.telemetry.context import bind_context
from src.telemetry.propagation import extract_task_context
from src.warn_throttle import WarnThrottle

if TYPE_CHECKING:
    from collections.abc import Mapping

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

# One warning per unrunnable workflow per 15 minutes per process, not one per poll.
_UNRUNNABLE_WARNINGS = WarnThrottle(interval_seconds=900)

router = APIRouter(tags=["internal"])


class ClaimAndRunRequest(BaseModel):
    # Field names follow this codebase's existing convention (see
    # src/api/run.py's RunRequest/RunAsyncResponse): snake_case in Python,
    # camelCase on the wire via alias, populate_by_name so either works.
    #
    # No `decision` field (P1-2 Task 13, supersedes the original draft):
    # enqueue_execution's Cloud Task body is hardcoded to
    # {"executionId": ..., "kind": ...} — there is no reliable way for a
    # request-body field to carry the approval decision through Cloud
    # Tasks' at-least-once, possibly-redelivered-later-by-a-sweeper
    # dispatch. The call sites that enqueue a "resume" (POST
    # /executions/{id}/resume, POST /approvals/email/{token}/confirm)
    # stamp `_resume_decision` into the execution row's `variables`
    # BEFORE enqueueing; `claim_and_run` reads it back from the row it
    # just claimed instead.
    execution_id: str = Field(alias="executionId")
    kind: Literal["run", "resume"] = "run"

    model_config = ConfigDict(populate_by_name=True)


def _verify_oidc_token_sync(token: str, audience: str) -> Mapping[str, Any]:
    """Blocking call — see docstring on `_verify_internal_oidc` for why
    this is wrapped in `asyncio.to_thread` at the call site."""
    return id_token.verify_oauth2_token(  # pyright: ignore[reportUnknownMemberType]
        token, GoogleAuthRequest(), audience=audience
    )


async def _verify_internal_oidc(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    """Verify the OIDC token Cloud Tasks/Cloud Scheduler presents.

    Shared by every endpoint in this router (claim-and-run, sweep) — Cloud
    Tasks and Cloud Scheduler both push via a Google-signed OIDC token
    asserting a service-account identity, so one verification function
    covers both rather than duplicating the logic per endpoint.

    Skipped only when CLOUD_TASKS_SERVICE_ACCOUNT is unset AND the
    environment is explicitly "development" (local dev/CI) — mirrors the
    existing dev-mode auth fallback pattern (src/main.py's ADR-0015
    warning). With the identity unset in any other environment the request
    is rejected with 401 (fail closed), and production additionally refuses
    to boot (src/config_validation.py).

    Uses google-auth's verify_oauth2_token (JWKS fetch/cache, signature,
    issuer, expiry all handled internally) rather than hand-rolling JWT
    verification — this is Google's own recommended pattern for verifying
    Cloud Tasks/Cloud Scheduler OIDC push-auth tokens.

    Two checks, not one: (1) the token must be a validly-signed, unexpired
    Google-issued OIDC token for the expected audience (verify_oauth2_token
    itself), and (2) the token's `email` claim — the identity Google's
    token asserts — must match settings.cloud_tasks_service_account
    exactly. Check (1) alone is not an authorization check: any Google
    service account (anyone's) can mint a validly-signed token; only (2)
    ties the request to the specific service account this app's Cloud
    Tasks queue / Cloud Scheduler job is configured to use.

    The expected audience is derived from the current request's own path
    (`{backend_public_url}{request.url.path}`) rather than a single
    hardcoded endpoint, since each push target (claim-and-run, sweep) is
    provisioned with its own audience matching its own URL — Cloud Tasks'
    `enqueue_execution()` sets the OIDC token's audience to the task's
    target URL (src/execution/cloud_tasks.py), and a Cloud Scheduler HTTP
    target is configured the same way pointing at /internal/sweep.

    `verify_oauth2_token` is synchronous and may do a network round-trip
    to fetch/cache Google's JWKS on first use (subsequent calls hit the
    in-process cache google-auth keeps internally, so steady-state cost is
    low) — run it via `asyncio.to_thread` so a cold-cache fetch doesn't
    block the event loop for every other in-flight request on this worker.
    """
    settings = get_settings()
    if not settings.cloud_tasks_service_account:
        # Fail closed (audit P0-1): the unauthenticated path exists only for
        # explicit local development. Any other environment — production,
        # staging, or a mistyped name — with no configured identity must
        # reject rather than expose /internal/* to the open internet.
        if settings.environment == "development":
            return
        logger.error(
            "internal: rejecting %s — CLOUD_TASKS_SERVICE_ACCOUNT is unset and "
            "environment is %r (OIDC bypass is allowed only in 'development')",
            request.url.path,
            settings.environment,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="internal authentication is not configured",
        )
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing OIDC token")
    token = authorization.removeprefix("Bearer ")
    audience = f"{settings.backend_public_url}{request.url.path}"
    try:
        claims = await asyncio.to_thread(_verify_oidc_token_sync, token, audience)
    except (GoogleAuthError, ValueError) as exc:
        logger.warning("internal: OIDC verification failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid OIDC token"
        ) from exc

    if claims.get("email") != settings.cloud_tasks_service_account:
        logger.warning(
            "internal: OIDC token email %r does not match expected service account %r",
            claims.get("email"),
            settings.cloud_tasks_service_account,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="unexpected token issuer"
        )


async def claim_and_run_execution(
    execution_id: str,
    kind: Literal["run", "resume"],
    sessionmaker: async_sessionmaker[AsyncSession],
    checkpointer: Any,
    event_bus: Any,
    *,
    worker_id: str,
) -> dict[str, str]:
    """Claim `execution_id` (FOR NO KEY UPDATE SKIP LOCKED) and run/resume it.

    This is the actual claim-and-run logic, factored out of the
    `claim_and_run` HTTP handler below so it can also be invoked
    in-process — no `Request` required — by `enqueue_execution`'s
    dev-mode fallback (src/execution/cloud_tasks.py) when
    CLOUD_TASKS_SERVICE_ACCOUNT isn't configured. Production's Cloud
    Tasks push and the local dev-mode fallback both end up running this
    exact function, so there is exactly one claim implementation to keep
    correct rather than two that could drift apart.
    """
    lease_seconds = get_settings().execution_lease_seconds
    claim_time = utcnow()
    lease_expires = claim_time + timedelta(seconds=lease_seconds)

    # Fixed, short timeout for the claim transaction — intentionally NOT
    # scaled to `execution_lease_seconds`. The lease duration sizes the
    # REQUEST's overall run time (the lease *is* the heartbeat; see
    # src/config.py's design-decision comment on execution_lease_seconds),
    # not this transaction, which does only one SELECT + one UPDATE and
    # commits before `executor.run()`/`.resume()` is ever called. Sizing it
    # to the lease (1770 seconds by default) would mean an anomalous hang here
    # holds the row lock and a pool connection for the entire lease instead of
    # failing fast — blocking unrelated operations (cancel, delete, status
    # reads) on that row. Matches the precedent set by the identical
    # FOR UPDATE SKIP LOCKED pattern in scripts/poc_persistence_row_lock.py.
    # Deliveries authorize a specific transition: run starts a queued thread; resume
    # continues the unowned running attempt established by approval resolution. Expired
    # ownership belongs to the failure sweeper, never to task redelivery, because replay may
    # repeat external effects. The claim is one statement (see executions_repo.claim); its
    # SET LOCAL timeouts last until this transaction ends, so it commits and its session
    # closes before anything else runs.
    # If this timeout fires after the server committed the claim but before the reply was
    # read, the row stays leased and the handler answers 500; Cloud Tasks redelivers, gets
    # ``already_claimed``, and the row fails at lease expiry (``lease_expired``). There is
    # no duplicate execution. The window is the 10 s claim timeout above.
    async with asyncio.timeout(10), sessionmaker() as session:
        claimed = await executions_repo.claim(
            session,
            execution_id,
            kind=kind,
            worker_id=worker_id,
            now=claim_time,
            lease_expires_at=lease_expires,
        )
        await session.commit()
    if claimed is None:
        # Another worker owns it, the row is locked, or this delivery kind cannot act on
        # its state. Acknowledge without replay.
        return {"status": "already_claimed"}

    # By the time we reach this point, the lease UPDATE above has already
    # committed (the claim session exited) — the row is
    # durably marked 'running' with an owner and an expiry BEFORE any of
    # the code below runs. That ordering matters for what follows: this
    # try/except is a fast-fail belt-and-suspenders layered ALONGSIDE
    # `sweep_expired_leases`, not a replacement for it (P1-2 Task 13
    # follow-up — restores the fast-fail path deleted in e50cb81 after
    # code review flagged that lease+sweep alone waits for the processing
    # lease to expire before recording failure). If a genuine crash happens
    # here (an uncaught exception from the executor, a bug in this handler's own code), we
    # want the row marked 'failed' *now*, synchronously, in the same
    # request.
    #
    # This mirrors the deleted `_run_with_persistence` wrapper
    # (src/api/run.py, removed in e50cb81) in spirit — the *DB* `error`
    # field keeps the exact `f"{type(exc).__name__}: {exc}"` format that
    # wrapper used — adapted from a detached-task done-callback to a
    # request handler: instead of re-raising for a task's done-callback to
    # observe, we raise an `HTTPException` so Cloud Tasks' HTTP client
    # sees a 5xx with a real body instead of an opaque, context-free 500.
    # The client-facing `detail` is deliberately generic, NOT the raw
    # exception text (P1-2 Task 13 follow-up, Issue 2) — that response
    # body is a different retention/IAM surface than this app's own
    # structured logs (Cloud Tasks receives and logs it), and a
    # DB-driver exception's `__str__` can include query/parameter
    # fragments with no functional need to appear there; the full detail
    # is already captured in `logger.exception` above and the DB `error`
    # field below. That 5xx may prompt Cloud Tasks to retry the
    # delivery, but that retry is a harmless no-op: the claim query above
    # only matches eligible queued/run or unowned running/resume rows,
    # and this code path has already stamped the row 'failed' before
    # raising, so the redelivered request finds nothing to claim and
    # returns `{"status": "already_claimed"}`.
    #
    # Deliberately `except Exception`, not `except BaseException`:
    # `asyncio.CancelledError` inherits from `BaseException` (not
    # `Exception`, since Python 3.8), so it is NOT caught here and
    # propagates untouched — a graceful Cloud Run scale-down/shutdown
    # cancelling this request must NOT get marked 'failed' by this fast
    # path; it correctly falls through to `sweep_expired_leases`'s slower
    # failure handling instead, same as a hard worker kill that never runs
    # any Python code at all. `HTTPException` (itself an `Exception`
    # subclass) is caught and immediately re-raised unchanged, before the
    # generic handler below, so the existing "decision is required" 422
    # validation error is untouched by this guard — that's expected
    # application-level rejection, not a crash.
    #
    # The mark-failed write is guarded on `status = 'running'` (P1-2 Task
    # 13 follow-up, Issue 1) via `update_many`, matching the exact
    # pattern used everywhere else in this codebase a status transition
    # is written (`create_execution`'s enqueue-failure handler,
    # `cancel_execution`, `resume_execution` — all in src/api/executions.py):
    # fold the CURRENT status into the WHERE clause instead of an
    # unconditional `update()`. `cancel_execution`'s own docstring
    # confirms cancellation does not preempt an in-flight claim-and-run —
    # a still-running executor can crash into this handler *after* a
    # concurrent cancel has already flipped the row to 'canceled'.
    # Without the guard, this write would clobber that legitimate
    # terminal state with a confusing, incorrect 'failed'. If the guarded
    # write affects zero rows, something else already won the race and
    # that transition is authoritative — this handler reports success
    # rather than overwriting it or misreporting a crash.
    #
    # If persisting 'failed' itself fails (e.g. a DB error while writing
    # the failure), that inner exception is swallowed (logged, not
    # raised) so it can never mask the original crash — and the lease
    # committed above remains in place for `sweep_expired_leases` to
    # eventually mark failed. The safety net has its own safety net.
    try:
        executor = LangGraphExecutor(
            sessionmaker=sessionmaker, checkpointer=checkpointer, event_bus=event_bus
        )

        with bind_context(execution_id=execution_id, attempt_id=claimed.attempt_id):
            if kind == "resume":
                # P1-2 (Task 13): the decision travels via the claimed row's
                # `variables._resume_decision`, stamped by the enqueueing call
                # site BEFORE the Cloud Task fired (see ClaimAndRunRequest's
                # docstring) — not via any request-body field.
                decision = cast("dict[str, Any]", claimed.variables or {}).get("_resume_decision")
                if not decision:
                    # Fail the row now, fenced to this attempt, instead of leaving it leased
                    # with its attempt open until the lease sweeper notices. A failed write
                    # here must not mask the 422; the lease remains for the sweeper.
                    try:
                        async with sessionmaker() as missing_session:
                            await executions_repo.mark_failed_if_running(
                                missing_session,
                                execution_id,
                                error="Resume claimed without a decision.",
                                failure_code="execution_error",
                                now=utcnow(),
                                attempt_id=claimed.attempt_id,
                            )
                            await missing_session.commit()
                    except Exception:
                        logger.exception(
                            "internal: failed to mark decision-less resume %s as failed "
                            "(lease remains for sweep_expired_leases to mark failed)",
                            execution_id,
                        )
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="decision is required when kind='resume'",
                    )
                await executor.resume(execution_id, decision, attempt_id=claimed.attempt_id)
            else:
                await executor.run(execution_id, attempt_id=claimed.attempt_id)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "internal: claim_and_run crashed for execution %s (kind=%s)",
            execution_id,
            kind,
        )
        updated_count: int | None
        try:
            async with sessionmaker() as crash_session:
                won = await executions_repo.mark_failed_if_running(
                    crash_session,
                    execution_id,
                    error=f"{type(exc).__name__}: {exc}",
                    failure_code="execution_error",
                    now=utcnow(),
                    attempt_id=claimed.attempt_id,
                )
                await crash_session.commit()
            updated_count = 1 if won else 0
        except Exception:
            logger.exception(
                "internal: failed to mark crashed execution %s as failed "
                "(lease remains for sweep_expired_leases to mark failed)",
                execution_id,
            )
            updated_count = None

        if updated_count == 0:
            # Lost the race: something else (most likely a concurrent
            # cancel_execution) already transitioned this row out of
            # 'running' before this write landed. That transition is
            # legitimate and already correctly recorded — overwriting it
            # with 'failed' would be the exact bug this guard exists to
            # prevent, and re-raising the 500 below would misreport a
            # crash on a row whose outcome is already correct. Report
            # success instead, same spirit as the `already_claimed`
            # response above.
            logger.info(
                "internal: claim_and_run crash handler for execution %s found the "
                "row no longer 'running' — a concurrent transition already "
                "completed; not overwriting it",
                execution_id,
            )
            return {"status": "already_terminal"}

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                f"execution {execution_id} crashed during {kind}; see application logs for details"
            ),
        ) from exc

    return {"status": "completed"}


@router.post("/internal/claim-and-run", status_code=status.HTTP_200_OK)
async def claim_and_run(  # pyright: ignore[reportUnusedFunction]
    payload: ClaimAndRunRequest,
    request: Request,
    _oidc: None = Depends(_verify_internal_oidc),
) -> dict[str, str]:
    sessionmaker = require_sessionmaker(request)
    worker_id = f"{request.client.host if request.client else 'unknown'}:{id(request)}"

    async def _run_claim() -> dict[str, str]:
        return await claim_and_run_execution(
            payload.execution_id,
            payload.kind,
            sessionmaker,
            get_checkpointer(request),
            get_event_bus(request),
            worker_id=worker_id,
        )

    token = None
    with suppress(Exception):
        token = otel_context.attach(extract_task_context(request.headers))
    if token is None:
        # The current context API failed. Run under a fresh, empty Python
        # context without calling attach again or inheriting stale lineage.
        return await asyncio.create_task(_run_claim(), context=ContextVarsContext())
    try:
        return await _run_claim()
    finally:
        with suppress(Exception):
            otel_context.detach(token)


@router.post("/internal/sweep", status_code=status.HTTP_200_OK)
async def sweep(  # pyright: ignore[reportUnusedFunction]
    request: Request,
    _oidc: None = Depends(_verify_internal_oidc),
) -> dict[str, int | None]:
    """Cloud-Scheduler-triggered maintenance sweep (P1-2/P1-4).

    Runs lease, orphan, and retention maintenance once per invocation;
    approval expiry runs only with a positive timeout. Reads thresholds
    from settings. Intentionally NOT wired into the
    in-process `_sweeper_loop` — see this module's docstring and the
    2026-07-14 revision note in Task 11 of
    docs/superpowers/plans/2026-07-13-durable-execution-cloud-tasks.md.

    Each of the four sweeps is isolated in its own try/except: this
    endpoint is now the SOLE production trigger for lease expiry and
    retention cleanup (no in-process background loop to fall back on —
    see the module docstring), so one sweep raising (e.g. a transient DB
    error on its initial query) must not prevent the other three from
    running, and must not turn the whole invocation into an unhandled
    500 that Cloud Scheduler just retries wholesale. A failed sweep's
    field is `null` in the response; every other field still reflects
    real work done this invocation.
    """
    settings = get_settings()
    sessionmaker = require_sessionmaker(request)

    orphaned_running: int | None
    try:
        orphaned_result = await sweep_orphaned_running(
            sessionmaker, grace_seconds=settings.orphaned_running_grace_seconds
        )
        orphaned_running = orphaned_result.marked_failed
    except Exception:
        logger.exception("internal: sweep_orphaned_running failed")
        orphaned_running = None

    approvals_expired: int | None = 0
    if settings.approval_wait_timeout_hours > 0:
        try:
            approvals_result = await sweep_expired_approvals(
                sessionmaker, timeout_hours=settings.approval_wait_timeout_hours
            )
            approvals_expired = approvals_result.marked_failed
        except Exception:
            logger.exception("internal: sweep_expired_approvals failed")
            approvals_expired = None

    leases_expired: int | None
    try:
        leases_result = await sweep_expired_leases(sessionmaker)
        leases_expired = leases_result.marked_failed
    except Exception:
        logger.exception("internal: sweep_expired_leases failed")
        leases_expired = None

    # Attempts left open under a terminal execution by a rolled-back (0004) image. Runs after the
    # failure sweeps so their own attempt closes are never raced; failures stay isolated and the
    # count is logged, not added to the response (its shape is a Cloud Scheduler contract).
    try:
        await sweep_terminal_open_attempts(sessionmaker)
    except Exception:
        logger.exception("internal: sweep_terminal_open_attempts failed")

    events_deleted: int | None
    try:
        events_deleted = await sweep_old_execution_events(
            sessionmaker, retention_days=settings.execution_events_retention_days
        )
    except Exception:
        logger.exception("internal: sweep_old_execution_events failed")
        events_deleted = None

    return {
        "orphaned_running": orphaned_running,
        "approvals_expired": approvals_expired,
        "leases_expired": leases_expired,
        "events_deleted": events_deleted,
    }


@router.post("/internal/poll-file-triggers", status_code=status.HTTP_200_OK)
async def poll_file_triggers(  # pyright: ignore[reportUnusedFunction]
    request: Request,
    _oidc: None = Depends(_verify_internal_oidc),
) -> dict[str, int]:
    """Cloud-Scheduler-triggered poll of every production workflow's
    google-drive file-trigger node — the server-side replacement for
    `composer watch`, which only works for locally-hosted folders. Fifth
    sweep-style endpoint alongside claim-and-run/sweep: same OIDC auth,
    same isolate-failures-per-item shape as `sweep`. See
    docs/archive/phase-history/specs/2026-07-15-google-drive-oauth-file-trigger-design.md §D.

    Isolation is two-layered, both added in a post-implementation review
    (P1-2): a malformed `nodes` field on a workflow skips just that
    workflow (outer try/except below), and a malformed individual
    file-trigger node skips just that node (inner try/except) — neither
    aborts the rest of the poll, matching this endpoint's own
    isolate-failures-per-item contract.
    """
    settings = get_settings()
    # Up-front 503 without a database.
    sessionmaker = require_sessionmaker(request)
    # Short session: closed before any Drive call below.
    async with sessionmaker() as session:
        workflows = await workflows_repo.list_production(session)
    checkpointer = get_checkpointer(request)
    event_bus = get_event_bus(request)
    executor = LangGraphExecutor(
        sessionmaker=sessionmaker, checkpointer=checkpointer, event_bus=event_bus
    )

    triggered = 0
    failed = 0
    for wf in workflows:
        try:
            raw_nodes: list[Any] = wf.nodes or []
            # `cast(Any, ...)` only defeats pyright's now-always-true narrowing
            # from the `list[Any]` annotation above; this isinstance check still
            # runs at execution time as defensive handling of malformed JSON.
            if not isinstance(cast("Any", raw_nodes), list):
                raise TypeError(f"workflow.nodes is not a list (got {type(raw_nodes).__name__})")
        except Exception:
            logger.exception(
                "poll_file_triggers: workflow %s has a malformed nodes field; skipping", wf.id
            )
            continue

        # A canvas with an unconnected required branch (or a step whose
        # parallel and alternative inputs cannot be waited for) cannot run:
        # leave its files untouched (not moved to the error folder) until it
        # is fixed. Advisory warnings (a lane that can skip a waiting step) run.
        if blocking_warnings(wf):
            if _UNRUNNABLE_WARNINGS.allow(wf.id):
                logger.warning(
                    "poll_file_triggers: workflow %s cannot run as drawn; "
                    "skipping (logged once per 15 minutes)",
                    wf.id,
                )
            continue

        for raw_node in raw_nodes:
            try:
                if raw_node.get("type") != "file-trigger":
                    continue
                data = raw_node.get("data", {})
                if data.get("provider") != "google-drive":
                    continue
                node = FileTriggerNode.model_validate(raw_node)
                connection_id = node.data.connection_id
                folder_id = node.data.drive_folder_id
                target_var = node.data.target_input_variable
                processed_folder_id = node.data.drive_processed_folder_id
                error_folder_id = node.data.drive_error_folder_id
                if not connection_id or not folder_id or not target_var:
                    continue
            except Exception:
                # A single malformed node (bad field types, missing
                # `data`, etc.) must not abort the rest of this
                # workflow's nodes, let alone every other workflow — the
                # same isolate-failures-per-item contract this endpoint
                # documents everywhere else. The `nodes`
                # JSON column decodes to plain Python values, so a hand-edited/corrupted
                # entry can legitimately not be a dict here.
                node_id = (
                    cast("dict[str, Any]", raw_node).get("id")
                    if isinstance(raw_node, dict)
                    else raw_node
                )
                logger.exception(
                    "poll_file_triggers: failed to parse file-trigger node %r in workflow %s; "
                    "skipping",
                    node_id,
                    wf.id,
                )
                continue

            # Short session: closed before any Drive call below.
            async with sessionmaker() as session:
                connection = await cloud_storage_repo.get(session, connection_id)
            if connection is None:
                logger.warning(
                    "poll_file_triggers: workflow %s node %s references missing connection %s",
                    wf.id,
                    node.id,
                    connection_id,
                )
                continue

            # Confused-deputy guard (P1-2 review, Critical #1): a
            # workflow's `nodes` JSON is owner-editable via the Workflow
            # CRUD API, and `connectionId` is just a plain cuid — nothing
            # ties it to that workflow's owner at write time. Without
            # this check, workflow owner A could point a file-trigger
            # node at a connection owned by user B, and this endpoint
            # would use B's OAuth token to list/read B's Drive files and
            # start an execution under B's identity. Same "private = 404
            # for non-owner" ownership convention this codebase applies
            # everywhere else (CLAUDE.md Phase 8) — applied here as
            # skip-not-raise since this endpoint isolates failures per
            # item rather than serving a single caller's request.
            # get_picker_token (src/api/cloud_storage_oauth.py) is the
            # 404-raising sibling of this same check for the interactive
            # (user-facing) path.
            if connection.user_id != wf.user_id:
                logger.warning(
                    "poll_file_triggers: workflow %s node %s references connection %s "
                    "owned by %s, not the workflow's owner %s — skipping "
                    "(confused-deputy guard)",
                    wf.id,
                    node.id,
                    connection_id,
                    connection.user_id,
                    wf.user_id,
                )
                continue

            try:
                access_token = await get_valid_drive_access_token(connection_id, sessionmaker)
            except Exception:
                logger.exception(
                    "poll_file_triggers: failed to get access token for connection %s",
                    connection_id,
                )
                continue

            provider = GoogleDriveProvider(
                access_token,
                processed_folder_id=processed_folder_id,
                error_folder_id=error_folder_id,
            )
            try:
                refs = await provider.list_new_files(folder_id)
            except Exception:
                logger.exception("poll_file_triggers: list_new_files failed for workflow %s", wf.id)
                continue

            for ref in refs:
                try:
                    raw = await provider.read_file(ref)
                    text = extract_text(ref.name, raw)

                    # Input-size cap (P1-2 review, Important #3): every
                    # other execution-creating entry point
                    # (src/api/run.py, src/api/executions.py) enforces
                    # settings.max_execution_input_bytes before calling
                    # start_execution — LangGraphExecutor.start_execution
                    # itself does not enforce it, that's a per-caller
                    # responsibility. A large extracted PDF/DOCX must not
                    # bypass that resource guard just because it arrived
                    # via this trigger instead of a direct API call.
                    # Measured the same way run.py does: true UTF-8 byte
                    # size of the JSON-encoded input, not len() of the
                    # raw text. Raising here (instead of a bespoke
                    # branch) reuses the exact per-file failure handling
                    # below — log, mark 'error', count it, move on.
                    input_payload = {target_var: text}
                    input_size = len(
                        _json.dumps(input_payload, default=str, ensure_ascii=False).encode("utf-8")
                    )
                    if input_size > settings.max_execution_input_bytes:
                        raise ValueError(
                            f"extracted text for file {ref.identifier!r} exceeds "
                            f"max_execution_input_bytes={settings.max_execution_input_bytes}; "
                            f"got {input_size}"
                        )

                    execution = await executor.start_execution(
                        workflow_id=wf.id,
                        input=input_payload,
                        user_id=connection.user_id,
                    )
                    await enqueue_execution(execution.id, kind="run")
                except Exception:
                    logger.exception(
                        "poll_file_triggers: failed to process file %s (workflow %s)",
                        ref.identifier,
                        wf.id,
                    )
                    # Isolate a move_file failure the same way as the
                    # original processing failure: this is the error-path
                    # marker write, and the original exception (logged
                    # above) is what actually makes this a failed file —
                    # that's true whether or not marking it 'error' in
                    # Drive itself succeeds. If THIS also raises (Drive
                    # rejects the PATCH, transport error, etc.), log it too
                    # and fall through to `failed += 1` regardless, rather
                    # than letting a second exception propagate out of this
                    # request and abort every remaining workflow/file in
                    # the batch.
                    try:
                        await provider.move_file(ref, "error")
                    except Exception:
                        logger.exception(
                            "poll_file_triggers: failed to mark file %s as 'error' "
                            "(workflow %s) after the original processing failure above",
                            ref.identifier,
                            wf.id,
                        )
                    failed += 1
                    continue

                # Success-path marker write is isolated the same way: the
                # workflow execution already started successfully above,
                # so a move_file failure here must not crash the batch or
                # count as a processing failure. It also must not count as
                # `triggered` — the file stays unmarked in Drive and will
                # be picked up again (and re-executed) on the next poll
                # tick, an understood, narrow duplicate-execution tradeoff
                # already documented in the design doc's §G, not something
                # to solve here.
                try:
                    await provider.move_file(ref, "processed")
                except Exception:
                    logger.exception(
                        "poll_file_triggers: started execution %s for file %s (workflow %s) "
                        "but failed to mark it 'processed' — it may be reprocessed next poll",
                        execution.id,
                        ref.identifier,
                        wf.id,
                    )
                    continue
                triggered += 1

    return {"triggered": triggered, "failed": failed}


__all__ = ["claim_and_run_execution", "router"]
