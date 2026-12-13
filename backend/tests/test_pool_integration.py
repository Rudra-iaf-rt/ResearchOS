"""Pool exhaustion recovery against a live PostgreSQL instance (E-6)."""

from __future__ import annotations

import pytest
from app.db.session import build_engine
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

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
