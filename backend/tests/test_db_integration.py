"""Database integration tests.

Skipped unless a live PostgreSQL instance is provided through
``RESEARCHOS_TEST_DATABASE_URL`` (CI sets it from the postgres service).
"""

from __future__ import annotations

import os

import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration


@pytest.fixture
def database_url() -> str:
    url = os.environ.get("RESEARCHOS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RESEARCHOS_TEST_DATABASE_URL is not set")
    return url


def test_readiness_against_live_postgres(database_url: str) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=database_url,
        log_level="CRITICAL",
        log_format="console",
    )

    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/readiness")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["status"] == "up"
    assert body["checks"]["database"]["latencyMs"] >= 0
