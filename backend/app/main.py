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
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI
from sqlalchemy import Engine, text

from app.api.router import api_router
from app.core.config import AppEnvironment, Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.db.bootstrap import ensure_dev_identity
from app.db.session import build_engine, build_session_factory
from app.identity.middleware import AuthMiddleware
from app.identity.resolver import DevPrincipalResolver
from app.integrations.vault import InMemorySecretVault
from app.jobs.scheduler import run_periodic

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
    # Refuse to serve with the built-in development signing key. This runs at
    # startup rather than settings construction so importing the module for
    # tests or tooling never fails, while a production process cannot boot.
    if settings.environment is AppEnvironment.PRODUCTION and settings.uses_development_backup_key:
        raise RuntimeError(
            "RESEARCHOS_BACKUP_SIGNING_KEY must be set to a non-development value in production"
        )
    engine = build_engine(settings)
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
            )
        )
        logger.info(
            "background_jobs_started",
            extra={"interval_seconds": settings.background_jobs_interval_seconds},
        )

    try:
        yield
    finally:
        if job_task is not None:
            job_stop.set()
            with suppress(asyncio.CancelledError):
                await job_task
        engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    db_probe: DatabaseProbe | None = None,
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
    # Provider secrets never touch the database. The default vault is
    # process-local and in-memory; a KMS-backed implementation can replace it
    # without changing route or service code.
    state.secret_vault = InMemorySecretVault()

    resolver = DevPrincipalResolver(resolved)
    state.principal_resolver = resolver
    if resolved.dev_principal_enabled:
        logger.warning(
            "development_principal_enabled",
            extra={"environment": resolved.environment.value},
        )

    # Auth is added first so the request-context middleware wraps it. The
    # outer middleware supplies the request id used by authentication errors.
    application.add_middleware(
        AuthMiddleware,
        settings=resolved,
        resolver=resolver,
    )
    application.add_middleware(
        RequestContextMiddleware,
        header_name=resolved.request_id_header,
    )
    register_exception_handlers(application)
    application.include_router(api_router, prefix=resolved.api_v1_prefix)

    return application


app = create_app()

__all__ = ["app", "create_app"]
