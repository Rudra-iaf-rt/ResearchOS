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


def test_cors_is_disabled_by_default() -> None:
    settings = Settings(_env_file=None)

    assert settings.cors_allowed_origins == ()
    assert settings.cors_allow_credentials is True
    assert settings.cors_enabled is False


def test_cors_origins_are_read_from_a_comma_separated_environment_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "RESEARCHOS_CORS_ALLOWED_ORIGINS",
        "http://127.0.0.1:5173, https://app.example.test/",
    )

    settings = Settings(_env_file=None)

    assert settings.cors_allowed_origins == (
        "http://127.0.0.1:5173",
        "https://app.example.test",
    )
    assert settings.cors_enabled is True


def test_cors_origins_are_normalized_and_deduplicated() -> None:
    settings = Settings(
        _env_file=None,
        cors_allowed_origins=(
            "HTTP://LocalHost:5173/",
            "http://localhost:5173",
        ),
    )

    assert settings.cors_allowed_origins == ("http://localhost:5173",)


def test_cors_rejects_a_wildcard_with_credentials() -> None:
    with pytest.raises(ValidationError, match="cors_allowed_origins.*credentials"):
        Settings(
            _env_file=None,
            cors_allowed_origins=("*",),
            cors_allow_credentials=True,
        )


def test_cors_allows_a_wildcard_only_without_credentials() -> None:
    settings = Settings(
        _env_file=None,
        cors_allowed_origins=("*",),
        cors_allow_credentials=False,
    )

    assert settings.cors_allowed_origins == ("*",)


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5173/path",
        "http://localhost:5173?query=1",
        "http://localhost:5173#fragment",
        "http://user:secret@localhost:5173",
        "ftp://localhost:5173",
        "localhost:5173",
    ],
)
def test_cors_rejects_an_origin_that_is_not_scheme_host_port(origin: str) -> None:
    with pytest.raises(ValidationError, match="cors_allowed_origins"):
        Settings(_env_file=None, cors_allowed_origins=(origin,))


def test_cors_negative_max_age_is_rejected() -> None:
    with pytest.raises(ValidationError, match="cors_max_age_seconds"):
        Settings(_env_file=None, cors_max_age_seconds=-1)


def test_wp6_middleware_defaults_are_enabled() -> None:
    settings = Settings(_env_file=None)

    assert settings.rate_limit_enabled is True
    assert settings.rate_limit_requests == 600
    assert settings.rate_limit_window_seconds == 60
    assert settings.request_timeout_seconds == 30.0
    assert settings.security_headers_enabled is True
    assert settings.security_headers_hsts_seconds == 31_536_000
    assert settings.trusted_hosts == ()
    assert settings.background_jobs_external is False


def test_database_pool_defaults_are_configurable() -> None:
    settings = Settings(_env_file=None, database_pool_size=7, database_pool_overflow=3)

    assert settings.database_pool_size == 7
    assert settings.database_pool_overflow == 3
    assert settings.database_pool_recycle_seconds == 1800


def test_trusted_hosts_are_parsed_from_a_comma_separated_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "RESEARCHOS_TRUSTED_HOSTS",
        "API.Example.Test, *.example.test",
    )

    settings = Settings(_env_file=None)

    assert settings.trusted_hosts == ("api.example.test", "*.example.test")


@pytest.mark.parametrize(
    "host",
    [
        "https://api.example.test",
        "api.example.test/path",
        "api.example.test:8443",
        "api.*.example.test",
        "bad host",
    ],
)
def test_invalid_trusted_hosts_are_rejected(host: str) -> None:
    with pytest.raises(ValidationError, match="trusted_hosts"):
        Settings(_env_file=None, trusted_hosts=(host,))


def test_empty_trusted_host_entries_are_ignored() -> None:
    settings = Settings(_env_file=None, trusted_hosts=("",))

    assert settings.trusted_hosts == ()


def test_trusted_hosts_dedupe_after_lowercasing() -> None:
    settings = Settings(
        _env_file=None,
        trusted_hosts=("API.example.test", "api.example.test"),
    )

    assert settings.trusted_hosts == ("api.example.test",)


def test_trusted_hosts_allow_a_bare_wildcard() -> None:
    settings = Settings(_env_file=None, trusted_hosts=("*",))

    assert settings.trusted_hosts == ("*",)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("rate_limit_requests", 0),
        ("rate_limit_window_seconds", 0),
        ("request_timeout_seconds", 0),
        ("request_timeout_seconds", -1.0),
        ("security_headers_hsts_seconds", -1),
        ("database_pool_overflow", -1),
        ("database_pool_recycle_seconds", -1),
    ],
)
def test_wp6_numeric_settings_are_validated(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        Settings(_env_file=None, **{field: value})  # type: ignore[arg-type]
