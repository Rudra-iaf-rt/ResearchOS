"""Typed DTOs for WP-9 integration, API key, and webhook endpoints.

Wire names are camelCase and mirror ``src/types/index.ts`` and
``src/features/integrations/types.ts``. Requests reject unknown and
server-owned fields. Responses never expose a stored secret, an API-key hash,
or a demo-account literal: simulation is signalled by the explicit
``simulated``/``environment`` metadata instead.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from app.api.requests import StrictRequestModel

IntegrationId = Literal["zotero", "orcid", "google-drive", "github", "slack"]
ConnectionStatus = Literal["connected", "error", "disconnected"]
ProviderStatus = Literal[
    "not_connected",
    "configuration_required",
    "connected",
    "syncing",
    "error",
    "disconnected",
]
SyncKind = Literal["import", "repository_link", "file_metadata", "profile"]
SyncStatus = Literal["simulated", "completed", "failed"]
DeliveryStatus = Literal["simulated_success", "simulated_failure"]


class IntegrationModel(BaseModel):
    """Base for response models read from ORM rows."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        alias_generator=to_camel,
    )


class RequestModel(StrictRequestModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)


# --- provider catalog ------------------------------------------------------


class ConfigFieldOption(IntegrationModel):
    value: str
    label: str


class ConfigFieldResponse(IntegrationModel):
    key: str
    label: str
    required: bool = False
    secret: bool = False
    type: str = "text"
    placeholder: str = ""
    help: str = ""
    options: list[ConfigFieldOption] = Field(default_factory=list)


class ProviderResponse(IntegrationModel):
    id: str
    name: str
    description: str
    category: str
    capabilities: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=list)
    config_fields: list[ConfigFieldResponse] = Field(default_factory=list)
    # Explicit simulation metadata replaces demo-only account literals (E-10).
    simulated: bool = True
    environment: str = "demo"


# --- connections -----------------------------------------------------------


class ConnectRequest(RequestModel):
    config: dict[str, str]
    scopes: list[str] | None = None


class UpdateIntegrationRequest(RequestModel):
    scopes: list[str] | None = None
    config: dict[str, str] | None = None

    @model_validator(mode="after")
    def _require_a_change(self) -> UpdateIntegrationRequest:
        if self.scopes is None and self.config is None:
            raise ValueError("Provide scopes, config, or both.")
        return self


class ConnectionResponse(IntegrationModel):
    id: UUID
    workspace_id: UUID
    integration_id: str
    status: ConnectionStatus
    account_label: str
    scopes: list[str] = Field(default_factory=list)
    connected_at: datetime
    connected_by: UUID | None = None
    last_error: str | None = None
    data: dict[str, Any] | None = None
    simulated: bool = True
    environment: str = "demo"


class ProviderStatusSnapshot(IntegrationModel):
    provider_id: str
    status: ProviderStatus
    label: str
    connection: ConnectionResponse | None = None
    config_complete: bool = False
    simulated: bool = True
    environment: str = "demo"


class ProviderRefResponse(IntegrationModel):
    id: str


class RecordRefResponse(IntegrationModel):
    id: UUID


# --- syncs -----------------------------------------------------------------


class SyncRequest(RequestModel):
    project_id: UUID | None = None
    selection: list[str] | None = None
    folder_id: str | None = None
    repository: str | None = None


class SyncPreviewLibrary(IntegrationModel):
    name: str
    item_count: int = 0
    collection_count: int = 0


class SyncPreviewItem(IntegrationModel):
    external_id: str
    title: str
    kind: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_url: str | None = None
    collection: str | None = None
    duplicate: bool = False
    action: Literal["create", "skip", "update"] = "create"


class SyncPreviewResponse(IntegrationModel):
    provider_id: str
    kind: SyncKind
    simulated: bool = True
    environment: str = "demo"
    label: str
    collections: list[str] = Field(default_factory=list)
    library: SyncPreviewLibrary | None = None
    items: list[SyncPreviewItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SyncSummary(IntegrationModel):
    total: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0


class SyncJobResponse(IntegrationModel):
    id: UUID
    workspace_id: UUID
    provider_id: str
    kind: str
    status: SyncStatus
    simulated: bool = True
    summary: SyncSummary = Field(default_factory=SyncSummary)
    external_record_ids: list[str] = Field(default_factory=list)
    project_id: UUID | None = None
    created_by: UUID | None = None
    created_at: datetime
    completed_at: datetime | None = None
    error: str | None = None


class ExternalRecordResponse(IntegrationModel):
    id: UUID
    workspace_id: UUID
    provider_id: str
    connection_id: UUID
    sync_job_id: UUID
    kind: str
    external_id: str
    title: str
    project_id: UUID | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict, serialization_alias="metadata")
    source_url: str | None = None
    linked_at: datetime


class IntegrationOverviewResponse(IntegrationModel):
    providers: list[ProviderStatusSnapshot] = Field(default_factory=list)
    sync_jobs: list[SyncJobResponse] = Field(default_factory=list)
    external_records: list[ExternalRecordResponse] = Field(default_factory=list)


# --- API keys --------------------------------------------------------------


class CreateApiKeyRequest(RequestModel):
    name: str
    scopes: list[str]
    expires_in_days: int | None = None


class ApiKeyResponse(IntegrationModel):
    """Public key metadata. The hash and full token are never serialized."""

    id: UUID
    workspace_id: UUID
    name: str
    prefix: str
    last_four: str
    scopes: list[str] = Field(default_factory=list)
    created_by: UUID | None = None
    created_at: datetime
    revoked_at: datetime | None = None
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    usage_count: int = 0


class ApiKeyCreatedResponse(IntegrationModel):
    record: ApiKeyResponse
    token: str


# --- webhooks --------------------------------------------------------------


class CreateWebhookRequest(RequestModel):
    name: str
    url: str
    events: list[str]
    enabled: bool = True


class UpdateWebhookRequest(RequestModel):
    name: str | None = None
    url: str | None = None
    events: list[str] | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def _require_a_change(self) -> UpdateWebhookRequest:
        if all(value is None for value in (self.name, self.url, self.events, self.enabled)):
            raise ValueError("Provide at least one field to update.")
        return self


class WebhookResponse(IntegrationModel):
    id: UUID
    workspace_id: UUID
    name: str
    url: str
    events: list[str] = Field(default_factory=list)
    enabled: bool = True
    created_at: datetime
    updated_at: datetime
    last_tested_at: datetime | None = None
    last_test_result: Literal["success", "failure"] | None = None


class WebhookDeliveryResponse(IntegrationModel):
    id: UUID
    workspace_id: UUID
    webhook_id: UUID
    event_type: str
    status: DeliveryStatus
    response_status: int = 0
    attempt: int = 1
    simulated: bool = True
    requested_at: datetime
    completed_at: datetime
    payload_preview: str = ""
    error: str | None = None


class WebhookTestResponse(IntegrationModel):
    ok: bool = True
    simulated: bool = True
    environment: str = "demo"
    message: str
    webhook: WebhookResponse
    delivery: WebhookDeliveryResponse


__all__ = [
    "ApiKeyCreatedResponse",
    "ApiKeyResponse",
    "ConfigFieldOption",
    "ConfigFieldResponse",
    "ConnectionResponse",
    "ConnectRequest",
    "CreateApiKeyRequest",
    "CreateWebhookRequest",
    "DeliveryStatus",
    "ExternalRecordResponse",
    "IntegrationId",
    "IntegrationOverviewResponse",
    "ProviderRefResponse",
    "ProviderResponse",
    "ProviderStatus",
    "ProviderStatusSnapshot",
    "RecordRefResponse",
    "SyncJobResponse",
    "SyncKind",
    "SyncPreviewItem",
    "SyncPreviewLibrary",
    "SyncPreviewResponse",
    "SyncRequest",
    "SyncSummary",
    "UpdateIntegrationRequest",
    "UpdateWebhookRequest",
    "WebhookDeliveryResponse",
    "WebhookResponse",
    "WebhookTestResponse",
]
