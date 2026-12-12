"""Server-side integration operations for WP-9.

Connections, simulated syncs, external records, demo API keys, and simulated
webhook deliveries all live here. Secrets are handed to the vault and never
written to the database; demo API keys store only a hash, prefix, and suffix.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.errors import AppError, ErrorCode, FieldError
from app.identity.principal import Principal
from app.integrations.providers import (
    API_KEY_SCOPES,
    EVENT_OPTIONS,
    PROVIDER_BY_ID,
    ProviderDefinition,
    build_preview,
    derive_account_label,
    public_config,
    secret_last_four,
    validate_config,
    validate_webhook_url,
)
from app.integrations.vault import SecretVault
from app.models.common import uuid7
from app.models.integrations import (
    ApiKey,
    Integration,
    IntegrationExternalRecord,
    IntegrationSyncJob,
    Webhook,
    WebhookDelivery,
)
from app.models.knowledge import Paper, ResearchFile
from app.models.projects import Project

API_KEY_PREFIX = "ros_key"
MAX_SYNC_ITEMS = 500


def _not_found(what: str) -> AppError:
    return AppError(ErrorCode.NOT_FOUND, f"{what} not found.")


def _invalid(detail: str) -> AppError:
    return AppError(ErrorCode.VALIDATION_ERROR, detail)


def _conflict(detail: str) -> AppError:
    return AppError(ErrorCode.CONFLICT, detail)


def provider_or_404(provider_id: str) -> ProviderDefinition:
    provider = PROVIDER_BY_ID.get(provider_id)
    if provider is None:
        raise _not_found("Integration provider")
    return provider


def get_connection(session: Session, workspace_id: UUID, provider_id: str) -> Integration | None:
    return session.execute(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.integration_id == provider_id,
        )
    ).scalar_one_or_none()


def require_connection(session: Session, workspace_id: UUID, provider_id: str) -> Integration:
    connection = get_connection(session, workspace_id, provider_id)
    if connection is None:
        raise _conflict("Connect the integration before using it.")
    if connection.status == "error":
        raise _conflict(connection.last_error or "The integration is in an error state.")
    return connection


def _secret_reference(connection_id: UUID, field_key: str) -> str:
    return f"integration:{connection_id}:{field_key}"


def _has_stored_secret(
    vault: SecretVault, workspace_id: UUID, connection: Integration, provider: ProviderDefinition
) -> bool:
    return any(
        vault.retrieve(workspace_id, _secret_reference(connection.id, field.key))
        for field in provider.secret_fields
    )


def _store_secrets(
    vault: SecretVault,
    workspace_id: UUID,
    connection_id: UUID,
    provider: ProviderDefinition,
    config: dict[str, str],
) -> None:
    for field in provider.secret_fields:
        value = (config.get(field.key) or "").strip()
        if value:
            vault.store(workspace_id, _secret_reference(connection_id, field.key), value)


def _data(
    provider: ProviderDefinition,
    config: dict[str, str],
    last_four: str | None,
    previous: dict[str, Any] | None = None,
    *,
    last_sync_at: str | None = None,
) -> dict[str, Any]:
    stored: dict[str, Any] = {
        "config": public_config(provider, config),
        "syncState": "idle",
        "lastSyncAt": last_sync_at,
    }
    if last_four:
        stored["secretLastFour"] = last_four
        stored["config"]["__secretLastFour"] = last_four
    elif previous and previous.get("secretLastFour"):
        stored["secretLastFour"] = previous["secretLastFour"]
        stored["config"]["__secretLastFour"] = previous["secretLastFour"]
    return stored


def connection_config(connection: Integration | None) -> dict[str, str]:
    """Return the public (non-secret) configuration stored on a connection."""
    if connection is None:
        return {}
    config = (connection.data or {}).get("config")
    if not isinstance(config, dict):
        return {}
    return {str(key): str(value) for key, value in config.items() if value is not None}


def connection_last_four(connection: Integration | None) -> str | None:
    if connection is None:
        return None
    value = (connection.data or {}).get("secretLastFour")
    return value if isinstance(value, str) else None


def connection_last_sync_at(connection: Integration | None) -> str | None:
    if connection is None:
        return None
    value = (connection.data or {}).get("lastSyncAt")
    return value if isinstance(value, str) else None


def list_connections(session: Session, workspace_id: UUID) -> list[Integration]:
    return list(
        session.execute(
            select(Integration)
            .where(Integration.workspace_id == workspace_id)
            .order_by(Integration.connected_at.desc(), Integration.id.desc())
        ).scalars()
    )


def connect(
    session: Session,
    principal: Principal,
    vault: SecretVault,
    provider_id: str,
    *,
    config: dict[str, str],
    scopes: list[str] | None,
) -> Integration:
    provider = provider_or_404(provider_id)
    workspace_id = principal.workspace_id
    existing = get_connection(session, workspace_id, provider_id)
    has_secret = existing is not None and _has_stored_secret(
        vault, workspace_id, existing, provider
    )
    issues = validate_config(provider, config, has_secret=has_secret)
    if issues:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            issues[0]["message"],
            errors=[
                FieldError(field=item["field"], code="INVALID", message=item["message"])
                for item in issues
            ],
        )
    last_four = secret_last_four(provider, config)
    now = datetime.now(UTC)
    if existing is None:
        connection = Integration(
            id=uuid7(),
            workspace_id=workspace_id,
            integration_id=provider_id,
            status="connected",
            account_label=derive_account_label(provider, config),
            scopes=list(scopes or provider.scopes),
            connected_at=now,
            connected_by=principal.user_id,
            data=_data(provider, config, last_four),
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(connection)
    else:
        connection = existing
        merged = connection_config(connection)
        merged.update(public_config(provider, config))
        connection.status = "connected"
        connection.account_label = derive_account_label(provider, config)
        connection.scopes = list(scopes or provider.scopes)
        connection.last_error = None
        connection.connected_at = now
        connection.connected_by = principal.user_id
        connection.updated_by = principal.user_id
        connection.data = _data(
            provider,
            config,
            last_four or connection_last_four(connection),
            connection.data or {},
            last_sync_at=connection_last_sync_at(connection),
        )
    session.flush()
    _store_secrets(vault, workspace_id, connection.id, provider, config)
    session.flush()
    return connection


def update_connection(
    session: Session,
    principal: Principal,
    vault: SecretVault,
    provider_id: str,
    *,
    scopes: list[str] | None,
    config: dict[str, str] | None,
) -> Integration:
    provider = provider_or_404(provider_id)
    connection = require_connection(session, principal.workspace_id, provider_id)
    if config is not None:
        merged = connection_config(connection)
        merged.update(public_config(provider, config))
        has_secret = _has_stored_secret(vault, principal.workspace_id, connection, provider)
        issues = validate_config(provider, merged, has_secret=has_secret)
        if issues:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                issues[0]["message"],
                errors=[
                    FieldError(field=item["field"], code="INVALID", message=item["message"])
                    for item in issues
                ],
            )
        last_four = secret_last_four(provider, config) or connection_last_four(connection)
        _store_secrets(vault, principal.workspace_id, connection.id, provider, config)
        connection.data = _data(
            provider,
            merged,
            last_four,
            connection.data or {},
            last_sync_at=connection_last_sync_at(connection),
        )
        connection.account_label = derive_account_label(provider, merged)
    if scopes is not None:
        if not scopes:
            raise _invalid("Keep at least one scope.")
        connection.scopes = list(scopes)
    connection.updated_by = principal.user_id
    session.flush()
    return connection


def disconnect(
    session: Session, principal: Principal, vault: SecretVault, provider_id: str
) -> None:
    provider_or_404(provider_id)
    connection = require_connection(session, principal.workspace_id, provider_id)
    session.execute(
        delete(IntegrationExternalRecord).where(
            IntegrationExternalRecord.workspace_id == principal.workspace_id,
            IntegrationExternalRecord.connection_id == connection.id,
        )
    )
    vault.delete_connection(principal.workspace_id, connection.id)
    session.delete(connection)
    session.flush()


def _existing_paper_context(session: Session, workspace_id: UUID) -> dict[str, set[str]]:
    rows = session.execute(
        select(Paper.doi, Paper.title, Paper.external_id).where(
            Paper.workspace_id == workspace_id,
            Paper.deleted_at.is_(None),
        )
    ).all()
    return {
        "dois": {row.doi for row in rows if row.doi},
        "titles": {row.title for row in rows if row.title},
        "external_ids": {row.external_id for row in rows if row.external_id},
    }


def _existing_file_ids(session: Session, workspace_id: UUID) -> set[str]:
    rows = session.execute(
        select(ResearchFile.provenance).where(
            ResearchFile.workspace_id == workspace_id,
            ResearchFile.deleted_at.is_(None),
        )
    ).scalars()
    found: set[str] = set()
    for provenance in rows:
        if isinstance(provenance, dict):
            value = provenance.get("sourceExternalId")
            if value:
                found.add(str(value))
    return found


def _existing_external_ids(session: Session, workspace_id: UUID) -> set[str]:
    rows = session.execute(
        select(IntegrationExternalRecord.external_id).where(
            IntegrationExternalRecord.workspace_id == workspace_id,
        )
    ).scalars()
    return {str(value) for value in rows if value}


def preview_sync(
    session: Session,
    workspace_id: UUID,
    provider_id: str,
    *,
    project_id: UUID | None = None,
    selection: list[str] | None = None,
    folder_id: str | None = None,
    repository: str | None = None,
) -> dict[str, Any]:
    provider = provider_or_404(provider_id)
    require_connection(session, workspace_id, provider_id)
    context = _existing_paper_context(session, workspace_id)
    external_ids = context["external_ids"] | _existing_external_ids(session, workspace_id)
    return build_preview(
        provider,
        folder_id=folder_id,
        repository=repository,
        selection=selection,
        existing_dois=context["dois"],
        existing_titles=context["titles"],
        existing_external_ids=external_ids,
    )


def _split(value: Any) -> list[str]:
    if value is None:
        return []
    text = str(value)
    if not text:
        return []
    return [item.strip() for item in text.replace("|", ";").split(";") if item.strip()]


def _paper_from_item(item: dict[str, Any], *, workspace_id: UUID, project_id: UUID | None) -> Paper:
    metadata = item.get("metadata") or {}
    try:
        year = int(metadata.get("year") or 0)
    except (TypeError, ValueError):
        year = 0
    return Paper(
        workspace_id=workspace_id,
        title=str(item.get("title") or ""),
        authors=_split(metadata.get("authors")),
        year=year,
        journal=str(metadata.get("journal") or ""),
        doi=str(metadata.get("doi") or ""),
        abstract="",
        tags=_split(metadata.get("tags")),
        project_id=project_id,
        url=item.get("source_url"),
        citation=str(metadata.get("citation") or "") or None,
        external_id=str(item.get("external_id") or "") or None,
        provenance={
            "source": "zotero",
            "sourceExternalId": item.get("external_id"),
            "metadataOnly": False,
        },
    )


def _file_kind(mime: str) -> str:
    lowered = mime.lower()
    if "pdf" in lowered:
        return "pdf"
    if "csv" in lowered or "spreadsheet" in lowered:
        return "spreadsheet"
    if "image" in lowered:
        return "image"
    if "json" in lowered or "code" in lowered:
        return "code"
    if "zip" in lowered or "archive" in lowered:
        return "archive"
    return "document"


def _file_from_item(
    item: dict[str, Any],
    *,
    workspace_id: UUID,
    project_id: UUID | None,
    sync_job_id: UUID,
) -> ResearchFile:
    metadata = item.get("metadata") or {}
    try:
        size = int(metadata.get("sizeBytes") or 0)
    except (TypeError, ValueError):
        size = 0
    return ResearchFile(
        workspace_id=workspace_id,
        name=str(metadata.get("name") or item.get("title") or "file"),
        kind=_file_kind(str(metadata.get("mimeType") or "")),
        size=size,
        project_id=project_id,
        description=(
            "Metadata imported from Google Drive (simulated). "
            f"MIME type: {metadata.get('mimeType') or 'unknown'}."
        ),
        provenance={
            "source": "google-drive",
            "sourceExternalId": item.get("external_id"),
            "metadataOnly": True,
            "sourceUrl": item.get("source_url"),
            "syncJobId": str(sync_job_id),
        },
    )


def run_sync(
    session: Session,
    principal: Principal,
    provider_id: str,
    *,
    project_id: UUID | None = None,
    selection: list[str] | None = None,
    folder_id: str | None = None,
    repository: str | None = None,
) -> IntegrationSyncJob:
    provider = provider_or_404(provider_id)
    connection = require_connection(session, principal.workspace_id, provider_id)
    if not provider.capabilities:
        raise _invalid(f"{provider.name} does not support sync in this environment.")
    if project_id is not None:
        project = session.execute(
            select(Project.id).where(
                Project.id == project_id,
                Project.workspace_id == principal.workspace_id,
                Project.deleted_at.is_(None),
            )
        ).first()
        if project is None:
            raise _not_found("Project")
    preview = preview_sync(
        session,
        principal.workspace_id,
        provider_id,
        project_id=project_id,
        selection=selection,
        folder_id=folder_id,
        repository=repository,
    )
    items = preview["items"]
    if len(items) > MAX_SYNC_ITEMS:
        raise AppError(ErrorCode.PAYLOAD_TOO_LARGE, "Too many records selected for one sync.")
    if selection:
        selected = set(selection)
        items = [item for item in items if item["external_id"] in selected]
    if not items:
        raise _invalid("Select at least one record to sync.")

    now = datetime.now(UTC)
    summary: dict[str, Any] = {
        "total": len(items),
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
    }
    job = IntegrationSyncJob(
        workspace_id=principal.workspace_id,
        provider_id=provider_id,
        kind=str(preview["kind"]),
        status="completed",
        simulated=True,
        summary=summary,
        external_record_ids=[],
        project_id=project_id,
        completed_at=now,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(job)
    session.flush()

    existing_files = _existing_file_ids(session, principal.workspace_id)
    existing_records = _existing_external_ids(session, principal.workspace_id)
    record_ids: list[str] = []
    for item in items:
        external_id = str(item["external_id"])
        if item["duplicate"] or external_id in existing_records:
            summary["skipped"] += 1
            continue
        if provider_id == "zotero" and item["kind"] == "paper":
            session.add(
                _paper_from_item(item, workspace_id=principal.workspace_id, project_id=project_id)
            )
            summary["created"] += 1
        elif provider_id == "google-drive" and item["kind"] == "file":
            if external_id in existing_files:
                summary["skipped"] += 1
                continue
            session.add(
                _file_from_item(
                    item,
                    workspace_id=principal.workspace_id,
                    project_id=project_id,
                    sync_job_id=job.id,
                )
            )
            existing_files.add(external_id)
            summary["created"] += 1
        existing_records.add(external_id)
        record = IntegrationExternalRecord(
            workspace_id=principal.workspace_id,
            provider_id=provider_id,
            connection_id=connection.id,
            sync_job_id=job.id,
            kind=str(item["kind"]),
            external_id=str(item["external_id"]),
            title=str(item["title"]),
            project_id=project_id,
            metadata_json=item.get("metadata") or {},
            source_url=item.get("source_url"),
            linked_at=now,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(record)
        session.flush()
        record_ids.append(str(record.id))

    job.external_record_ids = record_ids
    # ``summary`` was mutated in place after being passed to the ORM constructor,
    # so SQLAlchemy sees the old and new values as equal. Flag the JSONB column
    # explicitly so the counters persist.
    job.summary = dict(summary)
    flag_modified(job, "summary")
    connection.data = _data(
        provider,
        connection_config(connection),
        connection_last_four(connection),
        connection.data or {},
        last_sync_at=now.isoformat(),
    )
    connection.updated_by = principal.user_id
    session.flush()
    session.refresh(job)
    return job


def list_sync_jobs(
    session: Session, workspace_id: UUID, provider_id: str | None = None
) -> list[IntegrationSyncJob]:
    statement = select(IntegrationSyncJob).where(IntegrationSyncJob.workspace_id == workspace_id)
    if provider_id:
        statement = statement.where(IntegrationSyncJob.provider_id == provider_id)
    return list(
        session.execute(
            statement.order_by(IntegrationSyncJob.created_at.desc(), IntegrationSyncJob.id.desc())
        ).scalars()
    )


def get_sync_job(session: Session, workspace_id: UUID, job_id: UUID) -> IntegrationSyncJob:
    job = session.execute(
        select(IntegrationSyncJob).where(
            IntegrationSyncJob.id == job_id,
            IntegrationSyncJob.workspace_id == workspace_id,
        )
    ).scalar_one_or_none()
    if job is None:
        raise _not_found("Sync job")
    return job


def list_external_records(
    session: Session,
    workspace_id: UUID,
    provider_id: str | None = None,
    project_id: UUID | None = None,
) -> list[IntegrationExternalRecord]:
    statement = select(IntegrationExternalRecord).where(
        IntegrationExternalRecord.workspace_id == workspace_id
    )
    if provider_id:
        statement = statement.where(IntegrationExternalRecord.provider_id == provider_id)
    if project_id is not None:
        statement = statement.where(IntegrationExternalRecord.project_id == project_id)
    return list(
        session.execute(
            statement.order_by(
                IntegrationExternalRecord.linked_at.desc(),
                IntegrationExternalRecord.id.desc(),
            )
        ).scalars()
    )


def unlink_external_record(session: Session, principal: Principal, record_id: UUID) -> None:
    record = session.execute(
        select(IntegrationExternalRecord).where(
            IntegrationExternalRecord.id == record_id,
            IntegrationExternalRecord.workspace_id == principal.workspace_id,
        )
    ).scalar_one_or_none()
    if record is None:
        raise _not_found("External record")
    session.delete(record)
    session.flush()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def list_api_keys(session: Session, workspace_id: UUID) -> list[ApiKey]:
    return list(
        session.execute(
            select(ApiKey)
            .where(ApiKey.workspace_id == workspace_id)
            .order_by(ApiKey.created_at.desc(), ApiKey.id.desc())
        ).scalars()
    )


def create_api_key(
    session: Session,
    principal: Principal,
    *,
    name: str,
    scopes: list[str],
    expires_in_days: int | None,
) -> tuple[ApiKey, str]:
    clean = name.strip()
    if len(clean) < 3:
        raise _invalid("Give the key a name of at least 3 characters.")
    if not scopes:
        raise _invalid("Select at least one scope.")
    unknown = sorted(set(scopes) - set(API_KEY_SCOPES))
    if unknown:
        raise _invalid("Unsupported API key scope: " + ", ".join(unknown))
    token = f"{API_KEY_PREFIX}_{secrets.token_urlsafe(24)}"
    now = datetime.now(UTC)
    expires_at = None
    if expires_in_days is not None:
        if expires_in_days <= 0:
            raise _invalid("expiresInDays must be greater than zero.")
        expires_at = now + timedelta(days=expires_in_days)
    key = ApiKey(
        workspace_id=principal.workspace_id,
        name=clean,
        prefix=API_KEY_PREFIX,
        last_four=token[-4:],
        key_hash=_hash_token(token),
        scopes=list(scopes),
        expires_at=expires_at,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(key)
    session.flush()
    return key, token


def _get_api_key(session: Session, workspace_id: UUID, key_id: UUID) -> ApiKey:
    key = session.execute(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.workspace_id == workspace_id)
    ).scalar_one_or_none()
    if key is None:
        raise _not_found("API key")
    return key


def revoke_api_key(session: Session, principal: Principal, key_id: UUID) -> ApiKey:
    key = _get_api_key(session, principal.workspace_id, key_id)
    if key.revoked_at is not None:
        raise _conflict("This key is already revoked.")
    key.revoked_at = datetime.now(UTC)
    key.updated_by = principal.user_id
    session.flush()
    return key


def use_api_key(session: Session, principal: Principal, key_id: UUID) -> ApiKey:
    key = _get_api_key(session, principal.workspace_id, key_id)
    now = datetime.now(UTC)
    if key.revoked_at is not None:
        raise _conflict("Revoked keys cannot be used.")
    if key.expires_at is not None and key.expires_at < now:
        raise _conflict("This key has expired.")
    key.usage_count += 1
    key.last_used_at = now
    key.updated_by = principal.user_id
    session.flush()
    return key


def list_webhooks(session: Session, workspace_id: UUID) -> list[Webhook]:
    return list(
        session.execute(
            select(Webhook)
            .where(Webhook.workspace_id == workspace_id)
            .order_by(Webhook.created_at.desc(), Webhook.id.desc())
        ).scalars()
    )


def _get_webhook(session: Session, workspace_id: UUID, webhook_id: UUID) -> Webhook:
    webhook = session.execute(
        select(Webhook).where(Webhook.id == webhook_id, Webhook.workspace_id == workspace_id)
    ).scalar_one_or_none()
    if webhook is None:
        raise _not_found("Webhook")
    return webhook


def _validate_events(events: list[str]) -> None:
    if not events:
        raise _invalid("Select at least one event.")
    unknown = sorted(set(events) - set(EVENT_OPTIONS))
    if unknown:
        raise _invalid("Unsupported webhook event: " + ", ".join(unknown))


def create_webhook(
    session: Session,
    principal: Principal,
    *,
    name: str,
    url: str,
    events: list[str],
    enabled: bool,
) -> Webhook:
    clean_name = name.strip()
    if not clean_name:
        raise _invalid("Webhook name is required.")
    error = validate_webhook_url(url)
    if error:
        raise _invalid(error)
    _validate_events(events)
    webhook = Webhook(
        workspace_id=principal.workspace_id,
        name=clean_name,
        url=url.strip(),
        events=list(events),
        enabled=enabled,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(webhook)
    session.flush()
    return webhook


def update_webhook(
    session: Session,
    principal: Principal,
    webhook_id: UUID,
    *,
    name: str | None,
    url: str | None,
    events: list[str] | None,
    enabled: bool | None,
) -> Webhook:
    webhook = _get_webhook(session, principal.workspace_id, webhook_id)
    if name is not None:
        if not name.strip():
            raise _invalid("Webhook name is required.")
        webhook.name = name.strip()
    if url is not None:
        error = validate_webhook_url(url)
        if error:
            raise _invalid(error)
        webhook.url = url.strip()
    if events is not None:
        _validate_events(events)
        webhook.events = list(events)
    if enabled is not None:
        webhook.enabled = enabled
    webhook.updated_by = principal.user_id
    session.flush()
    return webhook


def delete_webhook(session: Session, principal: Principal, webhook_id: UUID) -> None:
    webhook = _get_webhook(session, principal.workspace_id, webhook_id)
    session.execute(
        delete(WebhookDelivery).where(
            WebhookDelivery.workspace_id == principal.workspace_id,
            WebhookDelivery.webhook_id == webhook.id,
        )
    )
    session.delete(webhook)
    session.flush()


def list_deliveries(
    session: Session, workspace_id: UUID, webhook_id: UUID | None = None
) -> list[WebhookDelivery]:
    statement = select(WebhookDelivery).where(WebhookDelivery.workspace_id == workspace_id)
    if webhook_id is not None:
        statement = statement.where(WebhookDelivery.webhook_id == webhook_id)
    return list(
        session.execute(
            statement.order_by(WebhookDelivery.requested_at.desc(), WebhookDelivery.id.desc())
        ).scalars()
    )


def _new_delivery(
    session: Session,
    principal: Principal,
    webhook: Webhook,
    *,
    event_type: str,
    attempt: int,
    status: str,
    response_status: int,
    idempotency_key: str | None,
) -> WebhookDelivery:
    now = datetime.now(UTC)
    delivery = WebhookDelivery(
        workspace_id=principal.workspace_id,
        webhook_id=webhook.id,
        event_type=event_type,
        status=status,
        response_status=response_status,
        attempt=attempt,
        idempotency_key=idempotency_key,
        simulated=True,
        requested_at=now,
        completed_at=now,
        payload_preview=json.dumps(
            {
                "type": event_type,
                "workspaceId": str(principal.workspace_id),
                "actorId": str(principal.user_id),
                "occurredAt": now.isoformat(),
                "payload": {"simulated": True},
            },
            sort_keys=True,
        ),
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(delivery)
    session.flush()
    return delivery


def test_webhook(
    session: Session, principal: Principal, webhook_id: UUID
) -> tuple[Webhook, WebhookDelivery]:
    webhook = _get_webhook(session, principal.workspace_id, webhook_id)
    event_type = webhook.events[0] if webhook.events else EVENT_OPTIONS[0]
    delivery = _new_delivery(
        session,
        principal,
        webhook,
        event_type=event_type,
        attempt=1,
        status="simulated_success",
        response_status=200,
        idempotency_key=f"test:{webhook.id}:{uuid7()}",
    )
    webhook.last_tested_at = delivery.requested_at
    webhook.last_test_result = "success"
    webhook.updated_by = principal.user_id
    session.flush()
    return webhook, delivery


def retry_delivery(
    session: Session,
    principal: Principal,
    delivery_id: UUID,
    *,
    idempotency_key: str | None,
) -> tuple[WebhookDelivery, bool]:
    """Retry one delivery idempotently.

    Returns the delivery and whether this call created it. A replay with the
    same ``Idempotency-Key`` returns the original delivery and ``False``.
    """
    original = session.execute(
        select(WebhookDelivery).where(
            WebhookDelivery.id == delivery_id,
            WebhookDelivery.workspace_id == principal.workspace_id,
        )
    ).scalar_one_or_none()
    if original is None:
        raise _not_found("Webhook delivery")
    webhook = _get_webhook(session, principal.workspace_id, original.webhook_id)
    if not webhook.enabled:
        raise _conflict("Enable the webhook before retrying a delivery.")
    key = (idempotency_key or f"retry:{original.id}").strip()
    if not key:
        raise _invalid("Idempotency-Key must not be blank.")
    existing = session.execute(
        select(WebhookDelivery).where(
            WebhookDelivery.workspace_id == principal.workspace_id,
            WebhookDelivery.idempotency_key == key,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    try:
        with session.begin_nested():
            delivery = _new_delivery(
                session,
                principal,
                webhook,
                event_type=original.event_type,
                attempt=original.attempt + 1,
                status="simulated_success",
                response_status=200,
                idempotency_key=key,
            )
    except IntegrityError:
        existing = session.execute(
            select(WebhookDelivery).where(
                WebhookDelivery.workspace_id == principal.workspace_id,
                WebhookDelivery.idempotency_key == key,
            )
        ).scalar_one_or_none()
        if existing is None:
            raise
        return existing, False
    webhook.last_tested_at = delivery.requested_at
    webhook.last_test_result = "success"
    webhook.updated_by = principal.user_id
    session.flush()
    return delivery, True


def provider_config_complete(
    session: Session,
    workspace_id: UUID,
    vault: SecretVault,
    provider: ProviderDefinition,
    connection: Integration | None,
) -> bool:
    if connection is None:
        return False
    config = connection_config(connection)
    config.pop("__secretLastFour", None)
    has_secret = _has_stored_secret(vault, workspace_id, connection, provider)
    return not validate_config(provider, config, has_secret=has_secret)


PROVIDER_STATUS_LABELS: dict[str, str] = {
    "not_connected": "Not connected",
    "configuration_required": "Configuration required",
    "connected": "Connected (simulated)",
    "syncing": "Syncing (simulated)",
    "error": "Error",
    "disconnected": "Disconnected",
}


def provider_status(connection: Integration | None, *, config_complete: bool) -> str:
    """Derive a user-facing provider status.

    ``connected_demo`` is intentionally not used: simulation is expressed by the
    explicit ``simulated``/``environment`` metadata rather than a demo literal in
    the status value.
    """
    if connection is None:
        return "not_connected"
    if connection.status == "error":
        return "error"
    if connection.status == "disconnected":
        return "disconnected"
    if not config_complete:
        return "configuration_required"
    if (connection.data or {}).get("syncState") == "syncing":
        return "syncing"
    return "connected"


__all__ = [
    "API_KEY_PREFIX",
    "connect",
    "create_api_key",
    "create_webhook",
    "delete_webhook",
    "disconnect",
    "get_connection",
    "get_sync_job",
    "list_api_keys",
    "list_connections",
    "list_deliveries",
    "list_external_records",
    "list_sync_jobs",
    "list_webhooks",
    "preview_sync",
    "provider_config_complete",
    "provider_or_404",
    "provider_status",
    "PROVIDER_STATUS_LABELS",
    "require_connection",
    "retry_delivery",
    "revoke_api_key",
    "run_sync",
    "test_webhook",
    "unlink_external_record",
    "update_connection",
    "update_webhook",
    "use_api_key",
]
