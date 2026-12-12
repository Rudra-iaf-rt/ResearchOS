"""Configuration validation and secure defaults."""

from __future__ import annotations

from uuid import UUID

import pytest
from app.core.config import (
    DEFAULT_DEV_WORKSPACE_ID,
    AppEnvironment,
    Settings,
    get_settings,
)
from pydantic import ValidationError


def test_environment_defaults_to_production() -> None:
    settings = Settings(_env_file=None)

    assert settings.environment is AppEnvironment.PRODUCTION
    assert settings.dev_principal_enabled is False
    assert settings.debug is False


def test_development_principal_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="DEV_PRINCIPAL_ENABLED"):
        Settings(_env_file=None, environment="production", dev_principal_enabled=True)


def test_debug_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="DEBUG"):
        Settings(_env_file=None, environment="production", debug=True)


def test_development_principal_is_allowed_in_development() -> None:
    settings = Settings(
        _env_file=None,
        environment="development",
        dev_principal_enabled=True,
    )

    assert settings.dev_principal_enabled is True


@pytest.mark.parametrize("prefix", ["api/v1", "/api/v1/", "//api/v1", ""])
def test_invalid_api_prefix_is_rejected(prefix: str) -> None:
    with pytest.raises(ValidationError, match="api_v1_prefix"):
        Settings(_env_file=None, api_v1_prefix=prefix)


def test_non_postgres_database_url_is_rejected() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None, database_url="sqlite:///local.db")


def test_database_url_accepts_psycopg_scheme() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:secret@db:5432/researchos",
    )

    assert settings.database_url.startswith("postgresql+psycopg://")
    assert "secret" not in settings.safe_database_url
    assert settings.safe_database_url.endswith("@db:5432/researchos")


def test_log_level_is_normalized_and_validated() -> None:
    assert Settings(_env_file=None, log_level="debug").log_level == "DEBUG"

    with pytest.raises(ValidationError, match="log_level"):
        Settings(_env_file=None, log_level="verbose")


def test_openapi_url_tracks_prefix() -> None:
    settings = Settings(_env_file=None, api_v1_prefix="/api/v9")

    assert settings.openapi_url == "/api/v9/openapi.json"


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESEARCHOS_ENVIRONMENT", "development")
    monkeypatch.setenv("RESEARCHOS_LOG_LEVEL", "warning")
    get_settings.cache_clear()

    try:
        settings = Settings(_env_file=None)
    finally:
        get_settings.cache_clear()

    assert settings.environment is AppEnvironment.DEVELOPMENT
    assert settings.log_level == "WARNING"


def test_get_settings_is_cached() -> None:
    get_settings.cache_clear()
    try:
        assert get_settings() is get_settings()
    finally:
        get_settings.cache_clear()


def test_allowed_workspace_ids_defaults_to_the_dev_workspace() -> None:
    settings = Settings(_env_file=None, dev_workspace_id=DEFAULT_DEV_WORKSPACE_ID)

    assert settings.allowed_workspace_ids == (DEFAULT_DEV_WORKSPACE_ID,)


def test_allowed_workspace_ids_uses_the_configured_scope() -> None:
    other = UUID("0192f5c0-0000-7000-8000-000000000003")
    settings = Settings(
        _env_file=None,
        dev_workspace_id=DEFAULT_DEV_WORKSPACE_ID,
        dev_workspace_ids=(DEFAULT_DEV_WORKSPACE_ID, other),
    )

    assert settings.allowed_workspace_ids == (DEFAULT_DEV_WORKSPACE_ID, other)


def test_dev_workspace_must_be_in_the_allowed_scope() -> None:
    other = UUID("0192f5c0-0000-7000-8000-000000000003")

    with pytest.raises(ValidationError, match="dev_workspace_id"):
        Settings(
            _env_file=None,
            dev_workspace_id=DEFAULT_DEV_WORKSPACE_ID,
            dev_workspace_ids=(other,),
        )


def test_workspace_header_is_validated() -> None:
    with pytest.raises(ValidationError, match="workspace_header"):
        Settings(_env_file=None, workspace_header="bad header")


def test_dev_role_is_validated() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"dev_user_role": "superuser"})
