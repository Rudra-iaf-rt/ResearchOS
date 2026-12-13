"""Database engine and session construction.

Engines are created per application instance and stored on ``app.state`` so
tests and future workers can build isolated configurations without a global
connection pool.

WP-3 writes the active workspace to the transaction-local ``app.workspace_id``
setting on the connection used by the request. PostgreSQL clears the value
when the transaction ends.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.core.config import Settings
from app.identity.principal import Principal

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


def _request_session(request: Request, *, snapshot: bool = False) -> Iterator[Session]:
    factory: SessionFactory = request.app.state.session_factory
    principal = _request_principal(request)
    with factory() as session:
        if principal is not None or snapshot:

            @event.listens_for(session, "after_begin")
            def configure_transaction(
                _session: Session, transaction: SessionTransaction, connection: Connection
            ) -> None:
                if transaction.nested:
                    return
                if snapshot:
                    connection.exec_driver_sql(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                    )
                if principal is not None:
                    connection.execute(
                        text("SELECT set_config(:setting, :workspace_id, true)"),
                        {"setting": WORKSPACE_SETTING, "workspace_id": str(principal.workspace_id)},
                    )

        yield session


def get_session(request: Request) -> Iterator[Session]:
    """Scope every transaction opened by a protected request to its workspace."""
    yield from _request_session(request)


def get_snapshot_session(request: Request) -> Iterator[Session]:
    """Set the snapshot isolation level before the workspace-setting query."""
    yield from _request_session(request, snapshot=True)


__all__ = [
    "WORKSPACE_SETTING",
    "build_engine",
    "build_session_factory",
    "get_session",
    "get_snapshot_session",
]
