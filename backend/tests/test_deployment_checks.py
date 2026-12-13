"""Startup refuses unsafe production configurations (E-3, E-9)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from app.core.config import DEFAULT_BACKUP_SIGNING_KEY, Settings
from app.core.startup import validate_deployment
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings


def _production(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "production",
        "backup_signing_key": "production-signing-key",
        "trusted_hosts": ("api.example.test",),
        "background_jobs_external": True,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_safe_production_configuration_passes() -> None:
    validate_deployment(_production())


def test_worker_deployment_may_run_jobs_in_process() -> None:
    validate_deployment(_production(background_jobs_external=False, background_jobs_enabled=True))


def test_production_requires_trusted_hosts() -> None:
    with pytest.raises(RuntimeError, match="TRUSTED_HOSTS"):
        validate_deployment(_production(trusted_hosts=()))


def test_production_requires_a_retention_owner() -> None:
    with pytest.raises(RuntimeError, match="Background jobs"):
        validate_deployment(_production(background_jobs_external=False))


def test_production_rejects_the_development_backup_key() -> None:
    with pytest.raises(RuntimeError, match="BACKUP_SIGNING_KEY"):
        validate_deployment(_production(backup_signing_key=DEFAULT_BACKUP_SIGNING_KEY))


def test_development_configuration_is_permissive() -> None:
    validate_deployment(Settings(_env_file=None, environment="development"))


def test_app_startup_fails_loud_when_retention_has_no_owner(
    app_factory: Callable[..., FastAPI],
) -> None:
    settings = build_test_settings(
        environment="production",
        dev_principal_enabled=False,
        backup_signing_key="production-signing-key",
        trusted_hosts=("testserver",),
        background_jobs_external=False,
    )
    application = app_factory(settings=settings)

    with pytest.raises(RuntimeError, match="Background jobs"), TestClient(application):
        pass
