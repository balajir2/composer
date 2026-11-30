"""Integration test fixtures.

Fixtures are defined in the top-level `tests/conftest.py` so that both
`tests/integration/` and `tests/regression/` can share them without
requiring `pytest_plugins` in sub-level conftest files (deprecated in
recent pytest). This file adds directory-scoped fixtures specific to
`tests/integration/`.
"""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI

from tests._attempt_reset import attempt_ids, delete_attempts_except
from tests._checkpoint_reset import checkpoint_thread_ids, delete_checkpoint_threads_except
from tests._llm_usage_reset import delete_llm_usage_except, llm_usage_ids
from tests._rate_limit_reset import reset_rate_limit_buckets
from tests.integration._rows import Rows


@pytest_asyncio.fixture(autouse=True)
async def _reset_rate_limit_buckets() -> None:  # pyright: ignore[reportUnusedFunction]
    """Clear rate_limit_buckets before each test. See tests/_rate_limit_reset.py."""
    await reset_rate_limit_buckets()


@pytest_asyncio.fixture(autouse=True)
async def _clean_attempt_rows() -> AsyncIterator[None]:  # pyright: ignore[reportUnusedFunction]
    """Delete the execution_attempts rows a test left behind. See _attempt_reset.py."""
    before = await attempt_ids()
    yield
    if before is not None:
        await delete_attempts_except(before)


@pytest_asyncio.fixture(autouse=True)
async def _clean_llm_usage_rows() -> AsyncIterator[None]:  # pyright: ignore[reportUnusedFunction]
    """Delete the llm_usage rows a test left behind (0007 downgrade refuses over them). See _llm_usage_reset.py."""
    before = await llm_usage_ids()
    yield
    if before is not None:
        await delete_llm_usage_except(before)


@pytest_asyncio.fixture(autouse=True)
async def _clean_checkpoint_rows() -> AsyncIterator[None]:  # pyright: ignore[reportUnusedFunction]
    """Delete the checkpoint rows (the three saver tables) that a test created. See _checkpoint_reset.py."""
    before = await checkpoint_thread_ids()
    yield
    if before is not None:
        await delete_checkpoint_threads_except(before)


@pytest_asyncio.fixture(autouse=True)
async def _drive_cloud_tasks_synchronously(  # pyright: ignore[reportUnusedFunction]
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make POST /executions (and resume/external-invoke) complete
    synchronously in tests, matching the pre-ADR-0033 behavior these tests
    were written against.

    Production drives execution via Cloud Tasks: enqueue_execution() enqueues
    a task, and Cloud Tasks later delivers an OIDC-authenticated HTTP push to
    POST /internal/claim-and-run, which is what actually runs the graph. CI
    and local test runs have neither a publicly reachable URL for Cloud Tasks
    to push to nor real GCP Application Default Credentials, so the real
    enqueue_execution() fails outright (DefaultCredentialsError) or, even if
    it somehow succeeded, nothing would ever call claim-and-run back.

    This fixture replaces enqueue_execution, at every call site that imports
    it, with a same-process ASGI call to /internal/claim-and-run on the same
    `app` instance — the same Prisma client, the same DB, the same
    SELECT ... FOR UPDATE SKIP LOCKED claim guarantee — so the large existing
    suite of tests that predate the Cloud Tasks migration and assume
    synchronous completion keeps working without needing real GCP infra or
    a rewrite. `_verify_internal_oidc` (src/api/internal.py) already no-ops
    when CLOUD_TASKS_SERVICE_ACCOUNT is unset, which it is in this test
    environment, so no OIDC token needs to be minted here.
    """
    from httpx import ASGITransport, AsyncClient

    async def _fake_enqueue(execution_id: str, *, kind: str) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://internal") as c:
            resp = await c.post(
                "/internal/claim-and-run",
                json={"executionId": execution_id, "kind": kind},
            )
            resp.raise_for_status()

    monkeypatch.setattr("src.api.executions.enqueue_execution", _fake_enqueue)
    monkeypatch.setattr("src.api.approval_email.enqueue_execution", _fake_enqueue)
    monkeypatch.setattr("src.api.run.enqueue_execution", _fake_enqueue)


@pytest.fixture
def rows(app: FastAPI) -> Rows:
    return Rows(app.state.db_sessionmaker)
