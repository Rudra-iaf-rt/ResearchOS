"""Pool exhaustion recovery against a live PostgreSQL instance (E-6)."""

from __future__ import annotations

import pytest
from app.db.session import build_engine, get_session
from app.main import create_app
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration


def test_pool_exhaustion_times_out_and_recovers(database_url: str) -> None:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=1,
        database_pool_overflow=0,
        database_pool_timeout_seconds=1.0,
    )
    engine = build_engine(settings)
    try:
        with engine.connect() as first:
            assert first.execute(text("SELECT 1")).scalar_one() == 1
            with pytest.raises(PoolTimeoutError), engine.connect() as second:
                second.execute(text("SELECT 1"))

        # Once the only connection returns to the pool, a new checkout works.
        with engine.connect() as recovered:
            assert recovered.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_overflow_connections_are_available_after_exhaustion(database_url: str) -> None:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=1,
        database_pool_overflow=1,
        database_pool_timeout_seconds=1.0,
    )
    engine = build_engine(settings)
    try:
        with engine.connect() as first, engine.connect() as second:
            assert first.execute(text("SELECT 1")).scalar_one() == 1
            assert second.execute(text("SELECT 1")).scalar_one() == 1
            with pytest.raises(PoolTimeoutError), engine.connect() as third:
                third.execute(text("SELECT 1"))
    finally:
        engine.dispose()


def test_readiness_reports_pool_exhaustion_and_recovers(database_url: str) -> None:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=1,
        database_pool_overflow=0,
        database_pool_timeout_seconds=0.25,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        with app.state.engine.connect():
            response = client.get("/api/v1/readiness")
            assert response.status_code == 503
            assert response.json()["code"] == "UNAVAILABLE"
            assert response.headers["X-Request-Id"] == response.json()["requestId"]
            assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/readiness").status_code == 200


def test_workspace_scope_follows_request_across_transactions(database_url: str) -> None:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=2,
        database_pool_overflow=0,
    )
    app = create_app(settings)
    select_pid = text("SELECT pg_backend_pid()")
    select_workspace = text("SELECT nullif(current_setting('app.workspace_id', true), '')")

    @app.get("/api/v1/test-workspace-transaction")
    def inspect_workspace(session: Session = Depends(get_session)) -> list[str]:
        first_pid = session.execute(select_pid).scalar_one()
        first_scope = session.execute(select_workspace).scalar_one()
        session.commit()
        # Keep the previous backend checked out elsewhere during the next transaction.
        with app.state.engine.connect() as idle, app.state.engine.connect() as previous:
            if idle.execute(select_pid).scalar_one() == first_pid:
                idle, previous = previous, idle
            assert previous.execute(select_pid).scalar_one() == first_pid
            assert previous.execute(select_workspace).scalar_one() is None
            idle.close()
            assert session.execute(select_pid).scalar_one() != first_pid
            second_scope = session.execute(select_workspace).scalar_one()
            session.rollback()
            assert session.execute(select_workspace).scalar_one() == second_scope
        return [first_scope, second_scope]

    with TestClient(app) as client:
        response = client.get("/api/v1/test-workspace-transaction")
        assert response.status_code == 200
        assert response.json() == [str(settings.dev_workspace_id)] * 2
