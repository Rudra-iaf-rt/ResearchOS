"""Application configuration.

All settings come from environment variables prefixed with ``RESEARCHOS_`` or
from a local ``.env`` file. There are no baked-in secrets and the development
identity switch is off unless explicitly enabled.
"""

from __future__ import annotations

import json
import re
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.identity.roles import WorkspaceRole

_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
_DATABASE_SCHEMES = ("postgresql+psycopg://", "postgresql://")
_REQUEST_ID_HEADER = "X-Request-Id"
_HEADER_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")

DEFAULT_DEV_USER_ID = UUID("0192f5c0-0000-7000-8000-000000000001")
DEFAULT_DEV_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-000000000002")
DEFAULT_BACKUP_SIGNING_KEY = "researchos-dev-backup-signing-key"

_DEFAULT_CORS_METHODS: tuple[str, ...] = ("GET", "POST", "PATCH", "DELETE", "OPTIONS")
_DEFAULT_CORS_HEADERS: tuple[str, ...] = (
    "Authorization",
    "Content-Type",
    "X-Workspace-Id",
    "Idempotency-Key",
    "If-Match",
    "X-Request-Id",
    "Traceparent",
)
_DEFAULT_CORS_EXPOSE_HEADERS: tuple[str, ...] = (
    "ETag",
    "X-Request-Id",
    "Retry-After",
    "Location",
    "Traceparent",
)


def _parse_string_tuple(value: object) -> tuple[str, ...]:
    """Accept a JSON array, a comma-separated string, or a Python sequence.

    ``pydantic-settings`` would otherwise try to JSON-decode every complex
    field read from the environment, which makes an operator-friendly
    ``http://a,http://b`` list fail. ``NoDecode`` on the fields routes values
    here instead.
    """
    if value is None:
        return ()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        if text.startswith("["):
            decoded = json.loads(text)
            if not isinstance(decoded, list):
                raise ValueError("expected a list")
            return tuple(str(item).strip() for item in decoded if str(item).strip())
        return tuple(part.strip() for part in text.split(",") if part.strip())
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    raise ValueError("expected a comma-separated string or a list")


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

    # Cross-origin access is opt-in and explicit. The Vite app runs on a
    # different origin from the API during development and browser cutover, so
    # an allow-list is required. There is no implicit wildcard: ``*`` is only
    # accepted when credentials are disabled, because a credentialed wildcard
    # is both unsafe and rejected by browsers.
    cors_allowed_origins: Annotated[tuple[str, ...], NoDecode] = ()
    cors_allow_credentials: bool = True
    cors_allowed_methods: Annotated[tuple[str, ...], NoDecode] = _DEFAULT_CORS_METHODS
    cors_allowed_headers: Annotated[tuple[str, ...], NoDecode] = _DEFAULT_CORS_HEADERS
    cors_expose_headers: Annotated[tuple[str, ...], NoDecode] = _DEFAULT_CORS_EXPOSE_HEADERS
    cors_max_age_seconds: int = 600

    # E-3 (WP-6): reject requests whose Host header is not explicitly allowed.
    # Empty disables the middleware outside production; production startup
    # refuses to run until at least one host is configured.
    trusted_hosts: Annotated[tuple[str, ...], NoDecode] = ()

    # E-1 (WP-6): fixed-window limiter keyed by client address. The in-memory
    # store is the approved topology for the single-process Phase 8 deployment.
    # A multi-process deployment needs a shared store before it can claim
    # equivalent enforcement; that is documented as a known limitation.
    rate_limit_enabled: bool = True
    rate_limit_requests: int = 600
    rate_limit_window_seconds: int = 60
    rate_limit_exempt_paths: Annotated[tuple[str, ...], NoDecode] = ()

    # E-5 (WP-6): bound every request so a slow handler cannot pin a worker.
    request_timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    request_max_body_bytes: int = Field(default=16 * 1024 * 1024, gt=0)

    # E-4 (WP-6): browser hardening headers. HSTS is emitted only when the
    # max-age is positive; the API CSP forbids everything except its own JSON.
    security_headers_enabled: bool = True
    security_headers_hsts_seconds: int = 31_536_000
    security_headers_csp: str = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"

    database_url: str = "postgresql+psycopg://researchos:researchos@localhost:55432/researchos"
    database_echo: bool = False
    database_require_runtime_role: bool = False
    database_pool_size: int = 5
    database_pool_overflow: int = 10
    database_pool_recycle_seconds: int = 1800
    database_pool_timeout_seconds: float = 5.0
    database_connect_timeout_seconds: int = 5

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    request_id_header: str = _REQUEST_ID_HEADER
    operations_enabled: bool = False
    operations_etl_report_path: Path | None = None

    # WP-8 signs JSON backups with HMAC-SHA256. The development default keeps
    # local runs deterministic; production must supply its own key and startup
    # fails if the development default is still in use.
    backup_signing_key: str = DEFAULT_BACKUP_SIGNING_KEY

    # WP-6 background loop. Disabled by default so tests and one-off processes
    # never start a scheduler implicitly; production/worker deployments opt in.
    # ``background_jobs_external`` marks a web process as depending on a
    # separate worker deployment that runs the same loop.
    background_jobs_enabled: bool = False
    background_jobs_external: bool = False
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

    @field_validator(
        "cors_allowed_origins",
        "cors_allowed_methods",
        "cors_allowed_headers",
        "cors_expose_headers",
        "trusted_hosts",
        "rate_limit_exempt_paths",
        mode="before",
    )
    @classmethod
    def _parse_cors_lists(cls, value: object) -> tuple[str, ...]:
        return _parse_string_tuple(value)

    @field_validator("cors_allowed_origins")
    @classmethod
    def _normalize_cors_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized: list[str] = []
        for origin in value:
            if origin == "*":
                normalized.append(origin)
                continue
            parts = urlsplit(origin)
            if (
                parts.scheme not in ("http", "https")
                or not parts.netloc
                or parts.path not in ("", "/")
                or parts.query
                or parts.fragment
                or parts.username
                or parts.password
            ):
                raise ValueError(
                    f"cors_allowed_origins entry {origin!r} must be an http(s) origin "
                    "without a path, query, fragment, or credentials"
                )
            normalized.append(f"{parts.scheme}://{parts.netloc}".lower())
        return tuple(dict.fromkeys(normalized))

    @field_validator("cors_max_age_seconds")
    @classmethod
    def _validate_cors_max_age(cls, value: int) -> int:
        if value < 0:
            raise ValueError("cors_max_age_seconds must not be negative")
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

    @field_validator("database_pool_overflow")
    @classmethod
    def _validate_pool_overflow(cls, value: int) -> int:
        if value < 0:
            raise ValueError("database_pool_overflow must not be negative")
        return value

    @field_validator("database_pool_recycle_seconds")
    @classmethod
    def _validate_pool_recycle(cls, value: int) -> int:
        if value < 0:
            raise ValueError("database_pool_recycle_seconds must not be negative")
        return value

    @field_validator("trusted_hosts")
    @classmethod
    def _normalize_trusted_hosts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized: list[str] = []
        for host in value:
            entry = host.strip().lower()
            if entry == "*":
                normalized.append(entry)
                continue
            if not entry or "://" in entry or "/" in entry or ":" in entry or " " in entry:
                raise ValueError(
                    f"trusted_hosts entry {host!r} must be a bare hostname or wildcard"
                )
            if entry.startswith("*."):
                if len(entry) <= 2:
                    raise ValueError("trusted_hosts wildcard must name a domain")
            elif "*" in entry:
                raise ValueError("trusted_hosts wildcard must use the '*.domain' form")
            normalized.append(entry)
        return tuple(dict.fromkeys(normalized))

    @field_validator("rate_limit_requests")
    @classmethod
    def _validate_rate_limit_requests(cls, value: int) -> int:
        if value < 1:
            raise ValueError("rate_limit_requests must be at least 1")
        return value

    @field_validator("rate_limit_window_seconds")
    @classmethod
    def _validate_rate_limit_window(cls, value: int) -> int:
        if value < 1:
            raise ValueError("rate_limit_window_seconds must be at least 1")
        return value

    @field_validator("security_headers_hsts_seconds")
    @classmethod
    def _validate_hsts(cls, value: int) -> int:
        if value < 0:
            raise ValueError("security_headers_hsts_seconds must not be negative")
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

    @model_validator(mode="after")
    def _reject_wildcard_with_credentials(self) -> Self:
        if self.cors_allow_credentials and "*" in self.cors_allowed_origins:
            raise ValueError(
                "cors_allowed_origins cannot contain '*' when cors_allow_credentials is enabled"
            )
        return self

    @property
    def cors_enabled(self) -> bool:
        """Whether an explicit cross-origin allow-list is configured."""
        return bool(self.cors_allowed_origins)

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
