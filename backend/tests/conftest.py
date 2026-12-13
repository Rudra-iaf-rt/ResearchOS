"""Shared fixtures for backend tests.

Unit tests never require a live PostgreSQL instance: the app factory accepts a
fake database probe. Integration tests opt in through
``RESEARCHOS_TEST_DATABASE_URL``.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator

import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi import FastAPI
from fastapi.testclient import TestClient

DatabaseProbe = Callable[[], float]


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("RESEARCHOS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RESEARCHOS_TEST_DATABASE_URL is not set")
    return url


def build_test_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "log_level": "CRITICAL",
        "log_format": "console",
        "database_url": "postgresql+psycopg://test:test@127.0.0.1:1/researchos_test",
        # Unit tests authenticate as the development principal unless a test
        # explicitly disables it to exercise the 401 path.
        "dev_principal_enabled": True,
        # Unit tests point at an unreachable database on purpose. Integration
        # fixtures opt back in to provision the development identity.
        "dev_identity_autoprovision": False,
        # WP-6 middleware is exercised explicitly; leaving the limiter on for
        # every test would couple unrelated suites to request counts.
        "rate_limit_enabled": False,
        "trusted_hosts": ("testserver",),
        # A production-settings test still needs a declared retention owner.
        "background_jobs_external": True,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


@pytest.fixture
def settings() -> Settings:
    return build_test_settings()


@pytest.fixture
def app_factory() -> Callable[..., FastAPI]:
    def factory(
        *,
        settings: Settings | None = None,
        db_probe: DatabaseProbe | None = None,
    ) -> FastAPI:
        return create_app(settings or build_test_settings(), db_probe=db_probe)

    return factory


@pytest.fixture
def client(app_factory: Callable[..., FastAPI]) -> Iterator[TestClient]:
    application = app_factory(db_probe=lambda: 0.42)
    with TestClient(application) as test_client:
        yield test_client
