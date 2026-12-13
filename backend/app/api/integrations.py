"""Workspace-scoped integration, API key, and webhook endpoints (WP-9).

Every route is tenant-scoped and server-authoritative. Secrets submitted with a
connection are handed to the app-level secret vault and are never written to the
database or logged. API keys are stored as a SHA-256 hash plus prefix/suffix and
the full token is returned exactly once at creation. Webhook deliveries are
deterministic simulations; retries are idempotent on ``Idempotency-Key``.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from app.audit.events import record_change
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.integrations import service
from app.integrations.providers import PROVIDERS
from app.integrations.vault import SecretVault
from app.permissions import Permission
from app.permissions.artifacts import require_workspace_permission
from app.schemas import integrations as schemas

router = APIRouter(tags=["integrations"])


def _vault(request: Request) -> SecretVault:
    return request.app.state.secret_vault  # type: ignore[no-any-return]


def _audit(
    session: Session,
    request: Request,
    principal: Principal,
    *,
    action: str,
    target_type: str,
    target_id: UUID,
    project_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_change(
        session,
        principal=principal,
        workspace_id=principal.workspace_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        project_id=project_id,
        metadata=metadata,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def _provider_response(provider: Any) -> schemas.ProviderResponse:
    return schemas.ProviderResponse(
        id=provider.id,
        name=provider.name,
        description=provider.description,
        category=provider.category,
        capabilities=list(provider.capabilities),
        scopes=list(provider.scopes),
        config_fields=[
            schemas.ConfigFieldResponse(
                key=field.key,
                label=field.label,
                required=field.required,
                secret=field.secret,
                type=field.kind,
                placeholder=field.placeholder,
                help=field.help,
                options=[
                    schemas.ConfigFieldOption(value=value, label=label)
                    for value, label in field.options
                ],
            )
            for field in provider.config_fields
        ],
    )


# --- provider catalog ------------------------------------------------------


@router.get(
    "/workspaces/{workspace_id}/integration-providers",
    response_model=list[schemas.ProviderResponse],
    summary="List the simulated provider catalogue and capabilities",
)
def list_providers_route(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
) -> list[schemas.ProviderResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return [_provider_response(provider) for provider in PROVIDERS]


# --- connections -----------------------------------------------------------


@router.get(
    "/workspaces/{workspace_id}/integrations",
    response_model=schemas.IntegrationOverviewResponse,
    summary="Provider status joined with sync jobs and external records",
)
def overview_route(
    request: Request,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.IntegrationOverviewResponse:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    vault = _vault(request)
    connections = {
        connection.integration_id: connection
        for connection in service.list_connections(session, workspace_id)
    }
    providers: list[schemas.ProviderStatusSnapshot] = []
    for provider in PROVIDERS:
        connection = connections.get(provider.id)
        complete = service.provider_config_complete(
            session, workspace_id, vault, provider, connection
        )
        status = service.provider_status(connection, config_complete=complete)
        providers.append(
            schemas.ProviderStatusSnapshot(
                provider_id=provider.id,
                status=status,
                label=service.PROVIDER_STATUS_LABELS[status],
                connection=(
                    schemas.ConnectionResponse.model_validate(connection)
                    if connection is not None
                    else None
                ),
                config_complete=complete,
            )
        )
    return schemas.IntegrationOverviewResponse(
        providers=providers,
        sync_jobs=[
            schemas.SyncJobResponse.model_validate(job)
            for job in service.list_sync_jobs(session, workspace_id)
        ],
        external_records=[
            schemas.ExternalRecordResponse.model_validate(record)
            for record in service.list_external_records(session, workspace_id)
        ],
    )


@router.post(
    "/workspaces/{workspace_id}/integrations/{provider}/connect",
    response_model=schemas.ConnectionResponse,
    summary="Connect a simulated provider; secrets go to the vault only",
)
def connect_route(
    request: Request,
    provider: str,
    payload: schemas.ConnectRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ConnectionResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    service.provider_or_404(provider)
    connection = service.connect(
        session,
        principal,
        _vault(request),
        provider,
        config=payload.config,
        scopes=payload.scopes,
    )
    _audit(
        session,
        request,
        principal,
        action="integration.connect",
        target_type="integration",
        target_id=connection.id,
        metadata={
            "provider": provider,
            "accountLabel": connection.account_label,
            "scopes": list(connection.scopes),
            "configuration": {
                key: value
                for key, value in service.connection_config(connection).items()
                if not key.startswith("__")
            },
        },
    )
    session.commit()
    session.refresh(connection)
    return schemas.ConnectionResponse.model_validate(connection)


@router.patch(
    "/workspaces/{workspace_id}/integrations/{provider}",
    response_model=schemas.ConnectionResponse,
    summary="Update scopes and/or non-secret provider configuration",
)
def update_connection_route(
    request: Request,
    provider: str,
    payload: schemas.UpdateIntegrationRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ConnectionResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    service.provider_or_404(provider)
    connection = service.update_connection(
        session,
        principal,
        _vault(request),
        provider,
        scopes=payload.scopes,
        config=payload.config,
    )
    _audit(
        session,
        request,
        principal,
        action="integration.update",
        target_type="integration",
        target_id=connection.id,
        metadata={
            "provider": provider,
            "scopes": list(connection.scopes),
            "changedConfig": sorted((payload.config or {}).keys()),
        },
    )
    session.commit()
    session.refresh(connection)
    return schemas.ConnectionResponse.model_validate(connection)


@router.delete(
    "/workspaces/{workspace_id}/integrations/{provider}",
    response_model=schemas.ProviderRefResponse,
    summary="Disconnect a provider, remove its secrets and external records",
)
def disconnect_route(
    request: Request,
    provider: str,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ProviderRefResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    service.provider_or_404(provider)
    connection = service.require_connection(session, principal.workspace_id, provider)
    target_id = connection.id
    service.disconnect(session, principal, _vault(request), provider)
    _audit(
        session,
        request,
        principal,
        action="integration.disconnect",
        target_type="integration",
        target_id=target_id,
        metadata={"provider": provider},
    )
    session.commit()
    return schemas.ProviderRefResponse(id=provider)


# --- syncs -----------------------------------------------------------------


@router.post(
    "/workspaces/{workspace_id}/integrations/{provider}/sync-preview",
    response_model=schemas.SyncPreviewResponse,
    summary="Deterministic simulated sync preview; never contacts a provider",
)
def preview_sync_route(
    provider: str,
    payload: schemas.SyncRequest | None = None,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.SyncPreviewResponse:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    service.provider_or_404(provider)
    request_payload = payload or schemas.SyncRequest()
    preview = service.preview_sync(
        session,
        workspace_id,
        provider,
        project_id=request_payload.project_id,
        selection=request_payload.selection,
        folder_id=request_payload.folder_id,
        repository=request_payload.repository,
    )
    return schemas.SyncPreviewResponse.model_validate(preview)


@router.post(
    "/workspaces/{workspace_id}/integrations/{provider}/sync",
    response_model=schemas.SyncJobResponse,
    status_code=201,
    summary="Run a deterministic simulated sync and persist external records",
)
def run_sync_route(
    request: Request,
    response: Response,
    provider: str,
    payload: schemas.SyncRequest | None = None,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.SyncJobResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    service.provider_or_404(provider)
    request_payload = payload or schemas.SyncRequest()
    job = service.run_sync(
        session,
        principal,
        provider,
        project_id=request_payload.project_id,
        selection=request_payload.selection,
        folder_id=request_payload.folder_id,
        repository=request_payload.repository,
    )
    _audit(
        session,
        request,
        principal,
        action="integration.sync",
        target_type="integration_sync_job",
        target_id=job.id,
        project_id=job.project_id,
        metadata={
            "provider": provider,
            "kind": job.kind,
            "summary": job.summary,
            "simulated": True,
        },
    )
    session.commit()
    session.refresh(job)
    response.headers["Location"] = f"{request.url.path.rsplit('/sync', 1)[0]}/jobs/{job.id}"
    return schemas.SyncJobResponse.model_validate(job)


@router.get(
    "/workspaces/{workspace_id}/integration-jobs",
    response_model=list[schemas.SyncJobResponse],
    summary="List sync jobs for the workspace",
)
def list_sync_jobs_route(
    provider: str | None = Query(default=None),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[schemas.SyncJobResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return [
        schemas.SyncJobResponse.model_validate(job)
        for job in service.list_sync_jobs(session, workspace_id, provider)
    ]


@router.get(
    "/workspaces/{workspace_id}/integrations/{provider}/jobs",
    response_model=list[schemas.SyncJobResponse],
    summary="List sync jobs for one provider",
)
def list_provider_sync_jobs_route(
    provider: str,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[schemas.SyncJobResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    service.provider_or_404(provider)
    return [
        schemas.SyncJobResponse.model_validate(job)
        for job in service.list_sync_jobs(session, workspace_id, provider)
    ]


@router.get(
    "/workspaces/{workspace_id}/integration-records",
    response_model=list[schemas.ExternalRecordResponse],
    summary="List provider-linked external records",
)
def list_external_records_route(
    provider: str | None = Query(default=None),
    project_id: UUID | None = Query(default=None),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[schemas.ExternalRecordResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return [
        schemas.ExternalRecordResponse.model_validate(record)
        for record in service.list_external_records(session, workspace_id, provider, project_id)
    ]


@router.delete(
    "/workspaces/{workspace_id}/integration-records/{record_id}",
    response_model=schemas.RecordRefResponse,
    summary="Unlink one external record",
)
def unlink_external_record_route(
    request: Request,
    record_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.RecordRefResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    service.unlink_external_record(session, principal, record_id)
    _audit(
        session,
        request,
        principal,
        action="integration.record.unlink",
        target_type="integration_external_record",
        target_id=record_id,
    )
    session.commit()
    return schemas.RecordRefResponse(id=record_id)


# --- API keys --------------------------------------------------------------


@router.get(
    "/workspaces/{workspace_id}/api-keys",
    response_model=list[schemas.ApiKeyResponse],
    summary="List API key metadata (never a token or hash)",
)
def list_api_keys_route(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[schemas.ApiKeyResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return [
        schemas.ApiKeyResponse.model_validate(key)
        for key in service.list_api_keys(session, workspace_id)
    ]


@router.post(
    "/workspaces/{workspace_id}/api-keys",
    response_model=schemas.ApiKeyCreatedResponse,
    status_code=201,
    summary="Create an API key; the full token is returned exactly once",
)
def create_api_key_route(
    request: Request,
    response: Response,
    payload: schemas.CreateApiKeyRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ApiKeyCreatedResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    key, token = service.create_api_key(
        session,
        principal,
        name=payload.name,
        scopes=payload.scopes,
        expires_in_days=payload.expires_in_days,
    )
    _audit(
        session,
        request,
        principal,
        action="integration.key.create",
        target_type="api_key",
        target_id=key.id,
        metadata={
            "name": key.name,
            "prefix": key.prefix,
            "lastFour": key.last_four,
            "scopes": list(key.scopes),
        },
    )
    session.commit()
    session.refresh(key)
    response.headers["Cache-Control"] = "no-store"
    return schemas.ApiKeyCreatedResponse(
        record=schemas.ApiKeyResponse.model_validate(key), token=token
    )


@router.delete(
    "/workspaces/{workspace_id}/api-keys/{key_id}",
    response_model=schemas.ApiKeyResponse,
    summary="Revoke an API key",
)
def revoke_api_key_route(
    request: Request,
    key_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ApiKeyResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    key = service.revoke_api_key(session, principal, key_id)
    _audit(
        session,
        request,
        principal,
        action="integration.key.revoke",
        target_type="api_key",
        target_id=key.id,
        metadata={"name": key.name, "prefix": key.prefix, "lastFour": key.last_four},
    )
    session.commit()
    session.refresh(key)
    return schemas.ApiKeyResponse.model_validate(key)


@router.post(
    "/workspaces/{workspace_id}/api-keys/{key_id}/usage",
    response_model=schemas.ApiKeyResponse,
    summary="Simulate API-key usage metadata without any network call",
)
def use_api_key_route(
    request: Request,
    key_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ApiKeyResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    key = service.use_api_key(session, principal, key_id)
    _audit(
        session,
        request,
        principal,
        action="integration.key.use",
        target_type="api_key",
        target_id=key.id,
        metadata={"usageCount": key.usage_count, "simulated": True},
    )
    session.commit()
    session.refresh(key)
    return schemas.ApiKeyResponse.model_validate(key)


# --- webhooks --------------------------------------------------------------


@router.get(
    "/workspaces/{workspace_id}/webhooks",
    response_model=list[schemas.WebhookResponse],
    summary="List workspace webhooks",
)
def list_webhooks_route(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[schemas.WebhookResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return [
        schemas.WebhookResponse.model_validate(webhook)
        for webhook in service.list_webhooks(session, workspace_id)
    ]


@router.post(
    "/workspaces/{workspace_id}/webhooks",
    response_model=schemas.WebhookResponse,
    status_code=201,
    summary="Create a simulated webhook endpoint",
)
def create_webhook_route(
    request: Request,
    response: Response,
    payload: schemas.CreateWebhookRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.WebhookResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    webhook = service.create_webhook(
        session,
        principal,
        name=payload.name,
        url=payload.url,
        events=payload.events,
        enabled=payload.enabled,
    )
    _audit(
        session,
        request,
        principal,
        action="integration.webhook.create",
        target_type="webhook",
        target_id=webhook.id,
        metadata={
            "name": webhook.name,
            "url": webhook.url,
            "events": list(webhook.events),
            "enabled": webhook.enabled,
            "simulated": True,
        },
    )
    session.commit()
    session.refresh(webhook)
    response.headers["Location"] = f"{request.url.path}/{webhook.id}"
    return schemas.WebhookResponse.model_validate(webhook)


@router.patch(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}",
    response_model=schemas.WebhookResponse,
    summary="Update a webhook endpoint",
)
def update_webhook_route(
    request: Request,
    webhook_id: UUID,
    payload: schemas.UpdateWebhookRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.WebhookResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    webhook = service.update_webhook(
        session,
        principal,
        webhook_id,
        name=payload.name,
        url=payload.url,
        events=payload.events,
        enabled=payload.enabled,
    )
    _audit(
        session,
        request,
        principal,
        action="integration.webhook.update",
        target_type="webhook",
        target_id=webhook.id,
        metadata={
            "name": webhook.name,
            "events": list(webhook.events),
            "enabled": webhook.enabled,
        },
    )
    session.commit()
    session.refresh(webhook)
    return schemas.WebhookResponse.model_validate(webhook)


@router.delete(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}",
    response_model=schemas.RecordRefResponse,
    summary="Delete a webhook and its deliveries",
)
def delete_webhook_route(
    request: Request,
    webhook_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.RecordRefResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    service.delete_webhook(session, principal, webhook_id)
    _audit(
        session,
        request,
        principal,
        action="integration.webhook.delete",
        target_type="webhook",
        target_id=webhook_id,
    )
    session.commit()
    return schemas.RecordRefResponse(id=webhook_id)


@router.post(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}/test",
    response_model=schemas.WebhookTestResponse,
    summary="Run a simulated webhook delivery with no network request",
)
def run_webhook_test_route(
    request: Request,
    webhook_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.WebhookTestResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    webhook, delivery = service.test_webhook(session, principal, webhook_id)
    _audit(
        session,
        request,
        principal,
        action="integration.webhook.test",
        target_type="webhook",
        target_id=webhook.id,
        metadata={
            "eventType": delivery.event_type,
            "deliveryId": str(delivery.id),
            "simulated": True,
        },
    )
    session.commit()
    session.refresh(webhook)
    session.refresh(delivery)
    return schemas.WebhookTestResponse(
        message=(
            "Simulated delivery succeeded. No network request was sent and no "
            "endpoint was contacted."
        ),
        webhook=schemas.WebhookResponse.model_validate(webhook),
        delivery=schemas.WebhookDeliveryResponse.model_validate(delivery),
    )


@router.get(
    "/workspaces/{workspace_id}/webhook-deliveries",
    response_model=list[schemas.WebhookDeliveryResponse],
    summary="List simulated webhook deliveries",
)
def list_deliveries_route(
    webhook_id: UUID | None = Query(default=None),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[schemas.WebhookDeliveryResponse]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return [
        schemas.WebhookDeliveryResponse.model_validate(delivery)
        for delivery in service.list_deliveries(session, workspace_id, webhook_id)
    ]


@router.post(
    "/workspaces/{workspace_id}/webhook-deliveries/{delivery_id}/retry",
    response_model=schemas.WebhookDeliveryResponse,
    summary="Retry a simulated delivery idempotently",
)
def retry_delivery_route(
    request: Request,
    delivery_id: UUID,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.WebhookDeliveryResponse:
    require_workspace_permission(principal, Permission.INTEGRATION_MANAGE)
    delivery, created = service.retry_delivery(
        session, principal, delivery_id, idempotency_key=idempotency_key
    )
    if created:
        _audit(
            session,
            request,
            principal,
            action="integration.webhook.retry",
            target_type="webhook_delivery",
            target_id=delivery.id,
            metadata={
                "webhookId": str(delivery.webhook_id),
                "attempt": delivery.attempt,
                "simulated": True,
            },
        )
    session.commit()
    session.refresh(delivery)
    return schemas.WebhookDeliveryResponse.model_validate(delivery)


__all__ = ["router"]
