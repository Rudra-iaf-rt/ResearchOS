"""Application configuration.

All settings come from environment variables prefixed with ``RESEARCHOS_`` or
from a local ``.env`` file. There are no baked-in secrets and the development
identity switch is off unless explicitly enabled.
"""

from __future__ import annotations

import re
from enum import StrEnum
from functools import lru_cache
from typing import Literal, Self
from uuid import UUID

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.identity.roles import WorkspaceRole

_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
_DATABASE_SCHEMES = ("postgresql+psycopg://", "postgresql://")
_REQUEST_ID_HEADER = "X-Request-Id"
_HEADER_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")

DEFAULT_DEV_USER_ID = UUID("0192f5c0-0000-7000-8000-000000000001")
DEFAULT_DEV_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-000000000002")
DEFAULT_BACKUP_SIGNING_KEY = "researchos-dev-backup-signing-key"


class AppEnvironment(StrEnum):
    """Deployment environment for the API process."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Validated runtime configuration.

    The default environment is ``production`` on purpose: a process started
    without configuration must not silently enable development-only behaviour.
    Local development opts in through ``.env`` or ``RESEARCHOS_ENVIRONMENT``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="RESEARCHOS_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ResearchOS API"
    app_version: str = "0.1.0"
    environment: AppEnvironment = AppEnvironment.PRODUCTION
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    docs_enabled: bool = True

    database_url: str = "postgresql+psycopg://researchos:researchos@localhost:55432/researchos"
    database_echo: bool = False
    database_pool_size: int = 5
    database_pool_timeout_seconds: float = 5.0
    database_connect_timeout_seconds: int = 5

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    request_id_header: str = _REQUEST_ID_HEADER

    # WP-8 signs JSON backups with HMAC-SHA256. The development default keeps
    # local runs deterministic; production must supply its own key and startup
    # fails if the development default is still in use.
    backup_signing_key: str = DEFAULT_BACKUP_SIGNING_KEY

    # WP-6 background loop. Disabled by default so tests and one-off processes
    # never start a scheduler implicitly; production/worker deployments opt in.
    background_jobs_enabled: bool = False
    background_jobs_interval_seconds: int = 60

    # Phase 8 runs without a real identity provider. WP-3 wires a development
    # principal behind this switch; it is rejected in production. The dev user
    # and workspace are fixed server-side values, never request-body fields.
    dev_principal_enabled: bool = False
    dev_identity_autoprovision: bool = True
    dev_user_id: UUID = DEFAULT_DEV_USER_ID
    dev_user_name: str = "Development User"
    dev_user_role: WorkspaceRole = "owner"
    dev_workspace_id: UUID = DEFAULT_DEV_WORKSPACE_ID
    dev_workspace_ids: tuple[UUID, ...] = ()
    workspace_header: str = "X-Workspace-Id"

    @field_validator("api_v1_prefix")
    @classmethod
    def _validate_api_prefix(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("api_v1_prefix must start with '/'")
        if value.endswith("/") or "//" in value:
            raise ValueError("api_v1_prefix must not contain a trailing or duplicate slash")
        return value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in _LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(_LOG_LEVELS)}")
        return normalized

    @field_validator("request_id_header")
    @classmethod
    def _validate_request_id_header(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("request_id_header must not be empty")
        return value

    @field_validator("dev_user_name")
    @classmethod
    def _validate_dev_user_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("dev_user_name must not be empty")
        return normalized

    @field_validator("workspace_header")
    @classmethod
    def _validate_workspace_header(cls, value: str) -> str:
        if not _HEADER_NAME.fullmatch(value):
            raise ValueError("workspace_header must be a valid HTTP header name")
        return value

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        if not value.startswith(_DATABASE_SCHEMES):
            raise ValueError(
                "database_url must use the postgresql+psycopg:// or postgresql:// scheme"
            )
        return value

    @field_validator("database_pool_size")
    @classmethod
    def _validate_pool_size(cls, value: int) -> int:
        if value < 1:
            raise ValueError("database_pool_size must be at least 1")
        return value

    @field_validator("backup_signing_key")
    @classmethod
    def _validate_backup_signing_key(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("backup_signing_key must not be empty")
        return normalized

    @field_validator("background_jobs_interval_seconds")
    @classmethod
    def _validate_job_interval(cls, value: int) -> int:
        if value < 5:
            raise ValueError("background_jobs_interval_seconds must be at least 5")
        return value

    @model_validator(mode="after")
    def _reject_insecure_production(self) -> Self:
        if self.environment is AppEnvironment.PRODUCTION and self.dev_principal_enabled:
            raise ValueError("RESEARCHOS_DEV_PRINCIPAL_ENABLED cannot be enabled in production")
        if self.environment is AppEnvironment.PRODUCTION and self.debug:
            raise ValueError("RESEARCHOS_DEBUG cannot be enabled in production")
        return self

    @property
    def uses_development_backup_key(self) -> bool:
        """Whether the signing key is still the built-in development default."""
        return self.backup_signing_key == DEFAULT_BACKUP_SIGNING_KEY

    @model_validator(mode="after")
    def _validate_dev_workspace_scope(self) -> Self:
        if self.dev_workspace_ids and self.dev_workspace_id not in self.dev_workspace_ids:
            raise ValueError("dev_workspace_id must be included in dev_workspace_ids")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment is AppEnvironment.PRODUCTION

    @property
    def is_development(self) -> bool:
        return self.environment is AppEnvironment.DEVELOPMENT

    @property
    def allowed_workspace_ids(self) -> tuple[UUID, ...]:
        """Workspaces the development principal may select."""
        return self.dev_workspace_ids or (self.dev_workspace_id,)

    @property
    def openapi_url(self) -> str:
        return f"{self.api_v1_prefix}/openapi.json"

    @property
    def safe_database_url(self) -> str:
        """Database URL with credentials removed, safe for diagnostics."""
        scheme, _, remainder = self.database_url.partition("://")
        _, _, host = remainder.rpartition("@")
        return f"{scheme}://[REDACTED]@{host}" if host else f"{scheme}://[REDACTED]"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
