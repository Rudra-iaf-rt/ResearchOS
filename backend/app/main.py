"""FastAPI application factory.

WP-1 wires configuration, structured logging, request correlation, error
handling, and lifecycle-managed database plumbing. WP-2 adds the schema and
RLS. WP-3 adds default-deny authentication, server-side principal resolution,
and request-scoped workspace context. Domain routes arrive in later work
packages.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, event, text
from sqlalchemy.engine import ExceptionContext
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.router import api_router
from app.assistant.operations import AssistantOperationRegistry
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.metrics import OperationsMetrics
from app.core.middleware import RequestContextMiddleware
from app.core.rate_limit import RateLimitMiddleware
from app.core.security import (
    RequestSizeMiddleware,
    RequestTimeoutMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.startup import validate_deployment
from app.db.bootstrap import ensure_dev_identity
from app.db.roles import verify_runtime_role
from app.db.session import build_engine, build_session_factory
from app.identity.middleware import AuthMiddleware
from app.identity.resolver import DevPrincipalResolver, PrincipalResolver
from app.integrations.vault import InMemorySecretVault
from app.intelligence.worker import run_processing_worker
from app.jobs.scheduler import run_periodic
from app.storage.base import StorageProvider
from app.storage.factory import build_storage_provider

DatabaseProbe = Callable[[], float]

logger = logging.getLogger("researchos.security")


def _build_database_probe(engine: Engine) -> DatabaseProbe:
    def probe() -> float:
        started = time.perf_counter()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return (time.perf_counter() - started) * 1000

    return probe


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create and dispose per-process resources."""
    settings: Settings = app.state.settings
    # Refuse to serve an unsafe production deployment. This runs at startup
    # rather than settings construction so importing the module for tests or
    # tooling never fails, while a production process cannot boot.
    validate_deployment(settings)
    if settings.is_production:
        raise RuntimeError("Production requires an identity provider. See Phase 9.")
    engine = build_engine(settings)
    try:
        if settings.database_require_runtime_role:
            with engine.connect() as connection:
                verify_runtime_role(connection)
    except Exception:
        engine.dispose()
        raise
    metrics: OperationsMetrics = app.state.operations_metrics

    @event.listens_for(engine, "handle_error")
    def record_database_failure(context: ExceptionContext) -> None:
        if context.connection is not None and context.connection.in_transaction():
            metrics.increment("database_transaction_failures")
        execution = context.execution_context
        if execution is not None and execution.isinsert and execution.compiled is not None:
            table = getattr(execution.compiled.statement, "table", None)
            if getattr(table, "name", None) == "audit_events":
                metrics.increment("audit_write_failures")

    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)

    override: DatabaseProbe | None = app.state.db_probe_override
    app.state.db_probe = override or _build_database_probe(engine)

    # Best-effort, idempotent provisioning of the development identity. It is
    # skipped whenever the development principal is disabled (including every
    # production configuration) and never prevents startup on a database error.
    if ensure_dev_identity(engine, settings):
        logger.info("dev_identity_ready")

    job_stop = asyncio.Event()
    job_task: asyncio.Task[None] | None = None
    if settings.background_jobs_enabled:
        job_task = asyncio.create_task(
            run_periodic(
                app.state.session_factory,
                settings.background_jobs_interval_seconds,
                job_stop,
                metrics=metrics if settings.operations_enabled else None,
            )
        )
        logger.info(
            "background_jobs_started",
            extra={"interval_seconds": settings.background_jobs_interval_seconds},
        )

    processing_task = None
    if settings.processing_enabled and settings.processing_worker_enabled:
        processing_task = asyncio.create_task(
            run_processing_worker(
                app.state.session_factory, settings, app.state.storage_provider, job_stop
            )
        )

    try:
        yield
    finally:
        job_stop.set()
        if processing_task is not None:
            with suppress(asyncio.CancelledError):
                await processing_task
        if job_task is not None:
            job_stop.set()
            with suppress(asyncio.CancelledError):
                await job_task
        engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    db_probe: DatabaseProbe | None = None,
    storage_provider: StorageProvider | None = None,
    assistant_provider_override: object | None = None,
    principal_resolver: PrincipalResolver | None = None,
) -> FastAPI:
    """Build an application instance.

    ``settings`` and ``db_probe`` are injectable so tests never need a live
    database for liveness, authentication, error, or documentation coverage.
    """
    resolved = settings or get_settings()
    configure_logging(resolved)

    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        description=(
            "ResearchOS API. Phase 8: operations and identity endpoints; "
            "domain resources are added by later work packages."
        ),
        openapi_url=resolved.openapi_url,
        docs_url="/docs" if resolved.docs_enabled else None,
        redoc_url="/redoc" if resolved.docs_enabled else None,
        lifespan=lifespan,
    )

    state: Any = application.state
    state.settings = resolved
    state.db_probe_override = db_probe
    state.operations_metrics = OperationsMetrics()
    # Provider secrets never touch the database. The default vault is
    # process-local and in-memory; a KMS-backed implementation can replace it
    # without changing route or service code.
    state.secret_vault = InMemorySecretVault()
    state.storage_provider = storage_provider or build_storage_provider(resolved)
    state.assistant_operations = AssistantOperationRegistry()
    state.assistant_provider_override = assistant_provider_override

    resolver = principal_resolver or DevPrincipalResolver(resolved)
    state.principal_resolver = resolver
    if resolved.dev_principal_enabled:
        logger.warning(
            "development_principal_enabled",
            extra={"environment": resolved.environment.value},
        )

    # Authentication runs before the request body is buffered.
    upload_pattern = re.compile(
        rf"^{re.escape(resolved.api_v1_prefix)}/workspaces/[^/]+/files/upload$"
    )
    application.add_middleware(
        RequestSizeMiddleware,
        max_bytes=resolved.request_max_body_bytes,
        streaming_paths=(upload_pattern,),
        streaming_max_bytes=resolved.document_max_upload_bytes + 1_048_576,
    )
    application.add_middleware(
        AuthMiddleware,
        settings=resolved,
        resolver=resolver,
    )
    application.add_middleware(RateLimitMiddleware, settings=resolved)
    application.add_middleware(
        RequestTimeoutMiddleware,
        timeout_seconds=resolved.request_timeout_seconds,
    )
    # CORS sits outside authentication so a preflight OPTIONS request is
    # answered before the default-deny middleware can reject it. It only
    # reflects origins from the explicit allow-list; no wildcard is inferred.
    if resolved.cors_enabled:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved.cors_allowed_origins),
            allow_credentials=resolved.cors_allow_credentials,
            allow_methods=list(resolved.cors_allowed_methods),
            allow_headers=list(resolved.cors_allowed_headers),
            expose_headers=list(resolved.cors_expose_headers),
            max_age=resolved.cors_max_age_seconds,
        )
    # Host validation (E-3) rejects requests addressed to an unknown hostname
    # before routing or authentication sees them.
    if resolved.trusted_hosts:
        application.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=list(resolved.trusted_hosts),
        )
    application.add_middleware(
        RequestContextMiddleware,
        header_name=resolved.request_id_header,
        metrics=state.operations_metrics if resolved.operations_enabled else None,
        operations_prefix=f"{resolved.api_v1_prefix}/operations",
    )
    # Security headers (E-4) are outermost so every response, including 401,
    # 404, 429, and 504 problems, carries the hardening headers.
    if resolved.security_headers_enabled:
        application.add_middleware(SecurityHeadersMiddleware, settings=resolved)
    register_exception_handlers(application)
    application.include_router(api_router, prefix=resolved.api_v1_prefix)

    return application


app = create_app()

__all__ = ["app", "create_app"]
