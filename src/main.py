"""Composer — FastAPI application entrypoint."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from starlette.types import ASGIApp

from src import __version__
from src.api.admin_builder import router as admin_builder_router
from src.api.admin_deployment_settings import router as admin_deployment_settings_router
from src.api.admin_llm_keys import router as admin_llm_keys_router
from src.api.admin_llm_models import router as admin_llm_models_router
from src.api.admin_tools import router as admin_tools_router
from src.api.admin_users import router as admin_users_router
from src.api.api_keys import router as api_keys_router
from src.api.approval_email import router as approval_email_router
from src.api.auth_common import router as auth_common_router
from src.api.auth_standalone import router as auth_standalone_router
from src.api.builder import router as builder_router
from src.api.cloud_storage_oauth import router as cloud_storage_oauth_router
from src.api.events_ws import router as events_ws_router
from src.api.execution_observability import router as execution_observability_router
from src.api.executions import router as executions_router
from src.api.expressions import router as expressions_router
from src.api.insights import router as insights_router
from src.api.internal import router as internal_router
from src.api.llm_models import router as llm_models_router
from src.api.llm_models_live import router as llm_models_live_router
from src.api.mcp_servers import oauth_router
from src.api.mcp_servers import router as mcp_servers_router
from src.api.readiness import router as readiness_router
from src.api.run import router as run_router
from src.api.test_cleanup import router as test_cleanup_router
from src.api.uploads import router as uploads_router
from src.api.users import router as users_router
from src.api.workflows import router as workflows_router
from src.checkpoints.saver import checkpointer_lifespan
from src.config import get_settings
from src.config_validation import validate_execution_timing, validate_production_config
from src.db.lifespan import sqlalchemy_lifespan
from src.engine.events_pg import PostgresEventStore
from src.engine.notifications import notifications_lifespan
from src.execution.cloud_tasks import close_cloud_tasks_client
from src.maintenance.execution_sweeper import start_sweeper, stop_sweeper
from src.security.key_sync import sync_llm_keys_from_db
from src.security.proxy_headers import TrustedProxyHeadersMiddleware
from src.security.rate_limit_pg import PostgresRateLimiter
from src.telemetry.context import CorrelationMiddleware
from src.telemetry.logging import configure_logging
from src.telemetry.runtime import TelemetryRuntime

logger = logging.getLogger(__name__)


async def _start_database_services(
    app: FastAPI, stack: AsyncExitStack, timeout_seconds: float
) -> None:
    """Enter the database-facing lifespans on ``stack`` and sync LLM keys, within one deadline.

    Uvicorn binds the port only after startup, so a step stuck on a database that stopped
    answering (a TCP connection that is open but silent) used to hang the instance until Cloud
    Run's 240 s startup probe killed it (2026-11-26). Each step has its own bound where the
    library allows one; this deadline catches any that do not, so startup raises and Cloud Run
    starts another instance. The exit stack unwinds whatever was entered.
    """
    phase = "sqlalchemy"
    deadline = asyncio.timeout(timeout_seconds)
    try:
        async with deadline:
            await stack.enter_async_context(sqlalchemy_lifespan(app))
            logger.info("startup: sqlalchemy ready")
            phase = "checkpointer"
            await stack.enter_async_context(checkpointer_lifespan(app))
            logger.info("startup: checkpointer ready")
            phase = "notifications"
            await stack.enter_async_context(notifications_lifespan(app))
            logger.info("startup: notifications ready")
            sessionmaker = app.state.db_sessionmaker
            app.state.event_bus = PostgresEventStore(sessionmaker)
            app.state.rate_limiter = PostgresRateLimiter(sessionmaker)
            # Pull admin-UI-managed LLM keys into runtime Settings so workflow
            # execution (src/llm/providers.py reads from settings.*_api_key)
            # can see them.  Env-set values win; DB fills in the blanks.  A
            # revision restart picks up edits made via the admin UI.
            phase = "llm key sync"
            async with sessionmaker() as session:
                await sync_llm_keys_from_db(session)
            logger.info("startup: llm key sync done")
    except TimeoutError as exc:
        if not deadline.expired():
            raise  # a step's own bound fired first; its error says which
        logger.error("startup: deadline exceeded")
        raise TimeoutError(
            f"startup did not finish within {timeout_seconds:g}s (stuck in: {phase})"
        ) from exc


@asynccontextmanager
async def _service_lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application startup and shutdown hooks."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Starting Composer v%s in %s mode", __version__, settings.environment)
    # Fail fast rather than silently serving broken behavior (P0-4) — see
    # src/config_validation.py for what this catches and why.
    validate_production_config(settings)

    async with AsyncExitStack() as stack:
        await _start_database_services(app, stack, settings.startup_timeout_seconds)
        sessionmaker = app.state.db_sessionmaker
        sweeper_task = start_sweeper(
            app,
            sessionmaker,
            interval_seconds=settings.execution_sweeper_interval_seconds,
            orphaned_running_grace_seconds=settings.orphaned_running_grace_seconds,
            approval_timeout_hours=settings.approval_wait_timeout_hours,
        )
        app.state.runtime_initialized = True
        logger.info("startup: complete")
        try:
            yield
        finally:
            app.state.draining = True
            await stop_sweeper(sweeper_task)
            # Each cleanup is independently guarded (a failure in one must not skip the other or
            # the pool and engine shutdown), logged not raised. The LISTEN connection closes in
            # notifications_lifespan's own exit.
            # The cached Cloud Tasks client's grpc transport.
            try:
                await close_cloud_tasks_client()
            except Exception:
                logger.exception("lifespan: close_cloud_tasks_client() failed during shutdown")

    logger.info("Shutting down Composer")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    runtime = app.state.telemetry_runtime
    try:
        with suppress(Exception):
            runtime.start("composer", __version__, settings.environment)
        async with _service_lifespan(app):
            yield
    finally:
        with suppress(Exception):
            runtime.shutdown()


class CorrelatedFastAPI(FastAPI):
    """Wrap Starlette's error handler while keeping trusted proxy processing outermost."""

    def build_middleware_stack(self) -> ASGIApp:
        app = super().build_middleware_stack()
        app = CorrelationMiddleware(app, runtime=self.state.telemetry_runtime)
        return TrustedProxyHeadersMiddleware(app, trusted_hops=self.state.telemetry_trusted_hops)


def create_app() -> FastAPI:
    """Application factory. Keeps tests and scripts free to construct their own."""
    settings = get_settings()
    validate_execution_timing(settings)

    # ADR-0014: fail fast if embedded mode is misconfigured
    if settings.deployment_mode == "embedded":
        if not settings.iep_jwt_issuer:
            raise RuntimeError(
                "COMPOSER_DEPLOYMENT_MODE=embedded requires IEP_JWT_ISSUER "
                "(expected `iss` claim in IEP-issued JWTs)"
            )
        if not (settings.iep_shared_secret or settings.iep_jwks_url):
            raise RuntimeError(
                "COMPOSER_DEPLOYMENT_MODE=embedded requires IEP_SHARED_SECRET "
                "or IEP_JWKS_URL (at least one JWT verification method)"
            )

    # ADR-0015: warn loudly if dev-mode auth fallback is enabled
    if settings.environment == "development":
        logger.warning(
            "auth: dev-mode fallback ENABLED (user_id='dev' when no Authorization header). "
            "Set ENVIRONMENT=production to require real auth."
        )

    app = CorrelatedFastAPI(
        title="Composer",
        description="Python rebuild of Open Agent Builder on IE-compatible stack.",
        version=__version__,
        lifespan=lifespan,
    )

    @app.exception_handler(Exception)
    async def correlation_error_response(request: Request, exc: Exception) -> PlainTextResponse:
        request_id = getattr(request.state, "telemetry_request_id", None)
        headers = {"x-request-id": request_id} if request_id else None
        return PlainTextResponse("Internal Server Error", status_code=500, headers=headers)

    runtime = TelemetryRuntime(settings)
    app.state.telemetry_runtime = runtime
    app.state.telemetry_trusted_hops = settings.trusted_proxy_hops
    app.state.runtime_initialized = False
    app.state.draining = False

    # Mode-aware CORS (Phase 7a)
    if settings.deployment_mode == "embedded":
        allow_origins = [settings.iep_ui_origin] if settings.iep_ui_origin else []
    elif settings.environment == "development":
        allow_origins = ["*"]
    else:
        # Standalone + production: explicit allowlist from env.  An empty
        # list rejects every cross-origin request, which is the correct
        # default but lethal in practice — warn so misconfiguration is
        # visible at boot instead of as a CORS error in the browser.
        allow_origins = [
            o.strip() for o in settings.composer_frontend_origins.split(",") if o.strip()
        ]
        if not allow_origins:
            logger.warning(
                "cors: COMPOSER_FRONTEND_ORIGINS is empty in standalone+production — "
                "every cross-origin request from a browser will be rejected. "
                "Set the env var to a comma-separated list of frontend origins."
            )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(admin_builder_router)
    app.include_router(admin_deployment_settings_router)
    app.include_router(admin_llm_keys_router)
    app.include_router(admin_llm_models_router)
    app.include_router(admin_tools_router)
    app.include_router(admin_users_router)
    app.include_router(api_keys_router)
    app.include_router(approval_email_router)
    app.include_router(builder_router)
    app.include_router(cloud_storage_oauth_router)
    app.include_router(llm_models_router)
    app.include_router(llm_models_live_router)
    app.include_router(workflows_router)
    app.include_router(executions_router)
    app.include_router(execution_observability_router)
    app.include_router(expressions_router)
    app.include_router(insights_router)
    app.include_router(events_ws_router)
    app.include_router(internal_router)
    app.include_router(mcp_servers_router)
    app.include_router(oauth_router)
    app.include_router(run_router)
    app.include_router(uploads_router)
    app.include_router(users_router)
    app.include_router(readiness_router)

    # Test-only self-service hard-delete for e2e accounts (never in
    # production) -- see src/api/test_cleanup.py's module docstring.
    if settings.environment != "production":
        app.include_router(test_cleanup_router)

    # Phase 7a: auth
    if settings.deployment_mode == "standalone":
        app.include_router(auth_standalone_router)
    app.include_router(auth_common_router)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        """Liveness probe. Always returns ok if the process is responding."""
        return {
            "status": "ok",
            "service": "composer",
            "version": __version__,
            "environment": settings.environment,
        }

    return app


app = create_app()
