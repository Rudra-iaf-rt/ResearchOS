"""Database engine and session construction.

Engines are created per application instance and stored on ``app.state`` so
tests and future workers can build isolated configurations without a global
connection pool.

WP-3 writes the active workspace to the connection-local ``app.workspace_id``
setting before a protected route runs. PostgreSQL row-level security reads that
setting. The value is cleared before the connection returns to the pool so a
later request cannot inherit it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from uuid import UUID

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.identity.principal import Principal

logger = logging.getLogger("researchos.db")

SessionFactory = sessionmaker[Session]

WORKSPACE_SETTING = "app.workspace_id"


def build_engine(settings: Settings) -> Engine:
    """Create a PostgreSQL engine with bounded, configurable pools.

    WP-6 (E-6) exposes overflow and recycle so a deployment can size the pool
    for its worker count instead of inheriting a fixed five connections, and
    recycle long-lived connections rather than holding them until the server
    or a network device drops them.
    """
    return create_engine(
        settings.database_url,
        echo=settings.database_echo,
        hide_parameters=True,
        pool_pre_ping=True,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_pool_overflow,
        pool_recycle=settings.database_pool_recycle_seconds,
        pool_timeout=settings.database_pool_timeout_seconds,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )


def build_session_factory(engine: Engine) -> SessionFactory:
    """Create the session factory used by request-scoped dependencies."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _request_principal(request: Request) -> Principal | None:
    principal = getattr(request.state, "principal", None)
    return principal if isinstance(principal, Principal) else None


def _set_workspace(session: Session, workspace_id: UUID) -> None:
    """Set the connection-local workspace and end the setup transaction.

    Committing the setting leaves the session clean so a route can start its
    own transaction with ``session.begin()`` or ``session.commit()``.
    """
    session.execute(
        text("SELECT set_config(:setting, :workspace_id, false)"),
        {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_id)},
    )
    session.commit()


def _clear_workspace(session: Session) -> None:
    """Clear the workspace setting before the connection returns to the pool."""
    try:
        session.rollback()
        session.execute(
            text("SELECT set_config(:setting, '', false)"),
            {"setting": WORKSPACE_SETTING},
        )
        session.commit()
    except SQLAlchemyError:
        logger.warning("workspace_setting_reset_failed", exc_info=True)
        session.invalidate()


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency yielding a request-scoped session.

    When a principal is present, the active workspace is written to the
    connection-local ``app.workspace_id`` setting before the route runs. The
    setting is cleared before the connection returns to the pool.
    """
    factory: SessionFactory = request.app.state.session_factory
    principal = _request_principal(request)
    with factory() as session:
        if principal is not None:
            try:
                _set_workspace(session, principal.workspace_id)
            except SQLAlchemyError:
                session.invalidate()
                raise
        try:
            yield session
        finally:
            if principal is not None:
                _clear_workspace(session)


__all__ = ["WORKSPACE_SETTING", "build_engine", "build_session_factory", "get_session"]
