"""Append-only audit emission helpers.

A write calls :func:`record_change` in the same transaction as the domain
change. The helper hashes canonical before/after snapshots, records the field
names that changed, and never stores full values or secrets. Background jobs
use :func:`record_system_change` with a reserved system actor.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.core.logging import current_request_id
from app.identity.principal import Principal
from app.models.audit import AuditEvent

SYSTEM_ACTOR_ID = UUID("00000000-0000-7000-8000-000000000000")
SYSTEM_ACTOR_ROLE = "system"
SYSTEM_PERSON = {
    "id": str(SYSTEM_ACTOR_ID),
    "name": "ResearchOS System",
    "initials": "RS",
}

_SENSITIVE_KEYS = {
    "password",
    "secret",
    "token",
    "apikey",
    "apisecret",
    "clientsecret",
    "authorization",
    "accesstoken",
    "refreshtoken",
}


def _jsonable(value: Any) -> Any:
    """Convert a column value into a deterministic JSON-compatible value."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (UUID, datetime, date)):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return str(value)


def snapshot_record(record: Any) -> dict[str, Any]:
    """Return a JSON-safe snapshot of every mapped column on ``record``."""
    mapper = inspect(record).mapper
    return {attr.key: _jsonable(getattr(record, attr.key, None)) for attr in mapper.column_attrs}


def canonical_json(value: Any) -> str:
    """Canonical JSON used for stable audit hashes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def record_hash(snapshot: dict[str, Any] | None) -> str | None:
    """Return the SHA-256 of a canonical snapshot, or ``None``."""
    if snapshot is None:
        return None
    return hashlib.sha256(canonical_json(snapshot).encode("utf-8")).hexdigest()


def diff_fields(before: dict[str, Any] | None, after: dict[str, Any] | None) -> list[str]:
    """Return the sorted field names whose values differ between snapshots."""
    if before is None:
        return sorted(after or {})
    if after is None:
        return sorted(before)
    keys = set(before) | set(after)
    return sorted(key for key in keys if before.get(key) != after.get(key))


def _normalized_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def is_sensitive_key(key: str) -> bool:
    normalized = _normalized_key(key)
    return (
        normalized in _SENSITIVE_KEYS
        or normalized.endswith("secret")
        or normalized.endswith("password")
        or normalized.endswith("token")
    )


def redact_mapping(value: Any) -> Any:
    """Recursively replace sensitive keys with ``[REDACTED]``."""
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if is_sensitive_key(str(key)) else redact_mapping(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_mapping(item) for item in value]
    return _jsonable(value)


def _person_snapshot(principal: Principal) -> dict[str, Any]:
    words = [word for word in principal.display_name.split() if word]
    initials = "".join(word[0].upper() for word in words[:2]) or "U"
    return {
        "id": str(principal.user_id),
        "name": principal.display_name,
        "initials": initials,
    }


def _insert_event(
    session: Session,
    *,
    workspace_id: UUID,
    actor_id: UUID,
    actor_role: str,
    created_by: UUID | None,
    action: str,
    target_type: str,
    target_id: UUID,
    project_id: UUID | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    changed_fields: list[str] | None,
    source: str,
    request_id: str | None,
    metadata: dict[str, Any] | None,
    person_snapshot: dict[str, Any] | None,
    ip: str | None,
    user_agent: str | None,
) -> AuditEvent:
    event = AuditEvent(
        workspace_id=workspace_id,
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        target_type=target_type,
        target_id=target_id,
        project_id=project_id,
        occurred_at=datetime.now(UTC),
        request_id=(request_id or current_request_id() or "req_unknown")[:120],
        source=source,
        before_hash=record_hash(before),
        after_hash=record_hash(after),
        changed_fields=changed_fields if changed_fields is not None else diff_fields(before, after),
        metadata_json=redact_mapping(metadata or {}),
        person_snapshot=person_snapshot,
        ip=ip,
        user_agent=user_agent[:500] if user_agent else None,
        created_by=created_by,
        updated_by=created_by,
    )
    session.add(event)
    session.flush()
    return event


def record_change(
    session: Session,
    *,
    principal: Principal,
    workspace_id: UUID,
    action: str,
    target_type: str,
    target_id: UUID,
    project_id: UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    changed_fields: list[str] | None = None,
    source: str = "api",
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> AuditEvent:
    """Record one actor-initiated audit event in the current transaction."""
    return _insert_event(
        session,
        workspace_id=workspace_id,
        actor_id=principal.user_id,
        actor_role=principal.role,
        created_by=principal.user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        project_id=project_id,
        before=before,
        after=after,
        changed_fields=changed_fields,
        source=source,
        request_id=request_id,
        metadata=metadata,
        person_snapshot=_person_snapshot(principal),
        ip=ip,
        user_agent=user_agent,
    )


def record_system_change(
    session: Session,
    *,
    workspace_id: UUID,
    action: str,
    target_type: str,
    target_id: UUID,
    project_id: UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    changed_fields: list[str] | None = None,
    source: str = "system",
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Record one system/job audit event in the current transaction."""
    return _insert_event(
        session,
        workspace_id=workspace_id,
        actor_id=SYSTEM_ACTOR_ID,
        actor_role=SYSTEM_ACTOR_ROLE,
        created_by=None,
        action=action,
        target_type=target_type,
        target_id=target_id,
        project_id=project_id,
        before=before,
        after=after,
        changed_fields=changed_fields,
        source=source,
        request_id=request_id or "req_system",
        metadata=metadata,
        person_snapshot=SYSTEM_PERSON,
        ip=None,
        user_agent=None,
    )


__all__ = [
    "SYSTEM_ACTOR_ID",
    "SYSTEM_ACTOR_ROLE",
    "SYSTEM_PERSON",
    "canonical_json",
    "diff_fields",
    "is_sensitive_key",
    "record_change",
    "record_hash",
    "record_system_change",
    "redact_mapping",
    "snapshot_record",
]
