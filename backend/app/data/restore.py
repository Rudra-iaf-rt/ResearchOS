"""Validate-first, atomic backup restore (WP-8).

Restore never trusts a file blindly: the payload is parsed, its checksum and
HMAC signature are verified, every record is coerced and relationship-checked,
and only then is anything written. Clean restore replaces the submitted
collections; merge inserts rows whose ids do not already exist and skips
collisions. Every write happens inside one savepoint, so a failure leaves the
workspace exactly as it was.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import DateTime, delete, select, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, FieldError
from app.data.envelope import parse_envelope, verify_payload
from app.data.imports import duplicate_keys, existing_keys
from app.data.registry import (
    BACKUP_SCHEMA_VERSION,
    COLLECTION_BY_NAME,
    CORE_COLLECTION_NAMES,
    CollectionSpec,
    column_types,
)
from app.identity.principal import Principal
from app.models.collaboration import ShareLink
from app.models.data_jobs import BackupManifest
from app.models.knowledge import Paper

PROTECTED_COLUMNS = frozenset(
    {"workspace_id", "created_by", "updated_by", "deleted_at", "deleted_by", "version"}
)
MAX_RESTORE_RECORDS = 100_000
# Collections carrying a random credential column that must not collide with an
# existing row when records move between workspaces.
_REGENERATED_UNIQUE = {"shareLinks": "token_hash"}


@dataclass(slots=True)
class RestorePreview:
    schema_version: int
    app_version: str
    checksum_verified: bool
    collections: list[dict[str, Any]]
    counts: dict[str, int]
    total_records: int
    collision_count: int
    duplicate_papers: int
    warnings: list[str]
    complete: bool
    workspace_match: bool


@dataclass(slots=True)
class RestoreResult:
    strategy: str
    imported: int
    skipped: int
    collections: list[str]
    warnings: list[str]
    remapped_workspace: bool


def _invalid(detail: str, field: str = "body") -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        detail,
        errors=[FieldError(field=field, code="INVALID", message=detail)],
    )


def _conflict(detail: str) -> AppError:
    return AppError(ErrorCode.CONFLICT, detail)


def _coerce_uuid(value: Any, field_name: str) -> UUID:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise _invalid(f"Record field {field_name} is not a valid id.", field_name) from exc


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid("Record field is not a valid timestamp.") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _coerce_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise _invalid("Record field is not a valid date.") from exc


def _coerce_boolean(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _coerce_value(column: Any, value: Any) -> Any:
    if value is None:
        return None
    column_type = column.type
    if isinstance(column_type, PGUUID):
        return _coerce_uuid(value, column.name)
    if isinstance(column_type, JSONB):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise _invalid(f"Record field {column.name} is not valid JSON.") from exc
        return value
    if isinstance(column_type, ARRAY):
        return list(value) if isinstance(value, tuple) else value
    if isinstance(column_type, DateTime):
        return _coerce_datetime(value)
    if column_type.__class__.__name__ == "Date":
        return _coerce_date(value)
    if column_type.__class__.__name__ == "Boolean" or isinstance(column_type, bool):
        return _coerce_boolean(value)
    if column_type.__class__.__name__ in {"Integer", "BigInteger", "SmallInteger"}:
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise _invalid(f"Record field {column.name} must be an integer.") from exc
    if column_type.__class__.__name__ in {"Float", "Numeric", "DECIMAL"}:
        return value
    if isinstance(value, (dict, list)):
        return value
    return str(value)


def _supported_collections(
    payload: dict[str, list[dict[str, Any]]],
) -> tuple[list[str], list[str]]:
    supported = [name for name in CORE_COLLECTION_NAMES if name in payload]
    ignored = sorted(name for name in payload if name not in COLLECTION_BY_NAME)
    return supported, ignored


def _prepare_rows(
    spec: CollectionSpec,
    rows: list[dict[str, Any]],
    *,
    principal: Principal,
    workspace_id: UUID,
    remap_workspace: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Coerce incoming rows to database columns and force tenant/audit values."""
    columns = column_types(spec.model)
    prepared: list[dict[str, Any]] = []
    warnings: list[str] = []
    now = datetime.now(UTC)
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            raise _invalid(f"{spec.name}[{index}] is not an object.", spec.name)
        record_id = raw.get("id")
        if record_id is None:
            raise _invalid(f"{spec.name}[{index}] is missing its id.", spec.name)
        row: dict[str, Any] = {"id": _coerce_uuid(record_id, "id")}
        incoming_workspace = raw.get("workspace_id")
        if incoming_workspace:
            incoming_uuid = _coerce_uuid(incoming_workspace, "workspace_id")
            if incoming_uuid != workspace_id and not remap_workspace:
                raise _invalid(
                    f"{spec.name} contains records from another workspace. "
                    "Enable workspace remapping to restore it here.",
                    spec.name,
                )
        for key, value in raw.items():
            if key in {"id", "workspace_id"}:
                continue
            if key in PROTECTED_COLUMNS:
                continue
            if key not in columns:
                warnings.append(f"{spec.name}[{index}].{key}: unknown column ignored.")
                continue
            row[key] = _coerce_value(columns[key], value)
        if remap_workspace and spec.name in _REGENERATED_UNIQUE:
            row[_REGENERATED_UNIQUE[spec.name]] = _new_token_hash()
        row["workspace_id"] = workspace_id
        row["created_by"] = principal.user_id
        row["updated_by"] = principal.user_id
        row["deleted_at"] = None
        row["deleted_by"] = None
        row["version"] = 1
        row.setdefault("created_at", now)
        row.setdefault("updated_at", now)
        prepared.append(row)
    return prepared, warnings


def _new_token_hash() -> str:
    return hashlib.sha256(secrets.token_hex(32).encode("utf-8")).hexdigest()


def _existing_ids(session: Session, spec: CollectionSpec, ids: set[UUID]) -> set[UUID]:
    if not ids:
        return set()
    table = spec.model.__table__
    return set(session.execute(select(table.c.id).where(table.c.id.in_(ids))).scalars())


def _workspace_ids(session: Session, spec: CollectionSpec, workspace_id: UUID) -> set[UUID]:
    table = spec.model.__table__
    return set(
        session.execute(select(table.c.id).where(table.c.workspace_id == workspace_id)).scalars()
    )


def _reference_errors(
    prepared: dict[str, list[dict[str, Any]]],
    selected: list[str],
    *,
    session: Session,
    workspace_id: UUID,
    strategy: str,
) -> list[str]:
    incoming = {
        name: {_coerce_uuid(row["id"], "id") for row in prepared[name]} for name in selected
    }
    existing_cache: dict[str, set[UUID]] = {}
    errors: list[str] = []

    def existing(name: str) -> set[UUID]:
        if name not in existing_cache:
            existing_cache[name] = _workspace_ids(session, COLLECTION_BY_NAME[name], workspace_id)
        return existing_cache[name]

    for name in selected:
        spec = COLLECTION_BY_NAME[name]
        for row in prepared[name]:
            for reference in spec.references:
                value = row.get(reference.field)
                if value is None:
                    continue
                target = reference.target
                if target in selected and strategy == "clean":
                    found = value in incoming.get(target, set())
                else:
                    found = value in incoming.get(target, set()) or value in existing(target)
                if found:
                    continue
                if reference.required:
                    errors.append(
                        f"{name}.{row['id']}.{reference.field}: missing referenced "
                        f'{target} record "{value}"'
                    )
                else:
                    row[reference.field] = None
    return errors


def _insert_prepared(
    session: Session,
    spec: CollectionSpec,
    rows: list[dict[str, Any]],
) -> int:
    table = spec.model.__table__
    deferred: list[tuple[UUID, Any]] = []
    for row in rows:
        values = dict(row)
        self_value = None
        if spec.self_reference:
            self_value = values.pop(spec.self_reference, None)
        session.execute(pg_insert(table).values(**values))
        if self_value is not None:
            deferred.append((_coerce_uuid(values["id"], "id"), self_value))
    for record_id, parent_id in deferred:
        session.execute(
            update(table).where(table.c.id == record_id).values({spec.self_reference: parent_id})
        )
    return len(rows)


def _dedupe_share_tokens(
    session: Session,
    principal: Principal,
    prepared: dict[str, list[dict[str, Any]]],
    selected: list[str],
    *,
    strategy: str,
) -> None:
    """Keep share-link token hashes unique when merging into a workspace."""
    if "shareLinks" not in selected or strategy != "merge":
        return
    rows = prepared["shareLinks"]
    if not rows:
        return
    existing = set(
        session.execute(
            select(ShareLink.token_hash).where(ShareLink.workspace_id == principal.workspace_id)
        ).scalars()
    )
    seen: set[str] = set()
    for row in rows:
        token = row.get("token_hash")
        if not token:
            row["token_hash"] = _new_token_hash()
            continue
        if token in existing or token in seen:
            row["token_hash"] = _new_token_hash()
        seen.add(str(row["token_hash"]))


def apply_restore(
    session: Session,
    principal: Principal,
    payload: dict[str, list[dict[str, Any]]],
    *,
    strategy: str,
    remap_workspace: bool = False,
) -> RestoreResult:
    """Apply a verified payload atomically. Callers must verify signature first."""
    if strategy not in {"merge", "clean"}:
        raise _invalid("Restore strategy must be merge or clean.", "strategy")
    selected, ignored = _supported_collections(payload)
    if not selected:
        raise _invalid("Backup payload contains no supported collections.")
    total = sum(len(payload[name]) for name in selected)
    if total > MAX_RESTORE_RECORDS:
        raise AppError(ErrorCode.PAYLOAD_TOO_LARGE, "Backup contains too many records.")

    warnings = [f"Collection {name} is not supported and was ignored." for name in ignored]
    prepared: dict[str, list[dict[str, Any]]] = {}
    for name in CORE_COLLECTION_NAMES:
        if name not in selected:
            continue
        rows, row_warnings = _prepare_rows(
            COLLECTION_BY_NAME[name],
            payload[name],
            principal=principal,
            workspace_id=principal.workspace_id,
            remap_workspace=remap_workspace,
        )
        prepared[name] = rows
        warnings.extend(row_warnings)

    errors = _reference_errors(
        prepared,
        selected,
        session=session,
        workspace_id=principal.workspace_id,
        strategy=strategy,
    )
    if errors:
        raise _invalid("Backup validation failed: " + errors[0])

    _dedupe_share_tokens(session, principal, prepared, selected, strategy=strategy)

    ordered = [name for name in CORE_COLLECTION_NAMES if name in selected]
    imported = 0
    skipped = 0
    try:
        with session.begin_nested():
            if strategy == "clean":
                for name in reversed(ordered):
                    table = COLLECTION_BY_NAME[name].model.__table__
                    session.execute(
                        delete(table).where(table.c.workspace_id == principal.workspace_id)
                    )
                for name in ordered:
                    imported += _insert_prepared(session, COLLECTION_BY_NAME[name], prepared[name])
            else:
                for name in ordered:
                    spec = COLLECTION_BY_NAME[name]
                    rows = prepared[name]
                    if not rows:
                        continue
                    ids = {_coerce_uuid(row["id"], "id") for row in rows}
                    existing = _existing_ids(session, spec, ids)
                    keep = [row for row in rows if _coerce_uuid(row["id"], "id") not in existing]
                    skipped += len(rows) - len(keep)
                    imported += _insert_prepared(session, spec, keep)
    except AppError:
        session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 - restore maps every failure to a 422
        session.rollback()
        raise _invalid(
            "The backup payload could not be restored; the workspace was left unchanged. "
            f"({type(exc).__name__})"
        ) from exc

    return RestoreResult(
        strategy=strategy,
        imported=imported,
        skipped=skipped,
        collections=ordered,
        warnings=warnings,
        remapped_workspace=remap_workspace,
    )


def _preview_collisions(
    session: Session,
    payload: dict[str, list[dict[str, Any]]],
    selected: list[str],
    workspace_id: UUID,
) -> tuple[list[dict[str, Any]], int]:
    collections: list[dict[str, Any]] = []
    total_collisions = 0
    for name in selected:
        spec = COLLECTION_BY_NAME[name]
        rows = payload[name]
        ids: set[UUID] = set()
        for row in rows:
            if isinstance(row, dict) and row.get("id") is not None:
                try:
                    ids.add(_coerce_uuid(row["id"], "id"))
                except AppError:
                    continue
        collisions = len(_existing_ids(session, spec, ids))
        total_collisions += collisions
        collections.append({"name": name, "incoming": len(rows), "collisions": collisions})
    return collections, total_collisions


def _duplicate_papers(
    session: Session, payload: dict[str, list[dict[str, Any]]], workspace_id: UUID
) -> int:
    incoming = payload.get("papers") or []
    if not incoming:
        return 0
    papers = list(
        session.execute(
            select(Paper).where(Paper.workspace_id == workspace_id, Paper.deleted_at.is_(None))
        ).scalars()
    )
    keys = existing_keys(papers)
    duplicates = 0
    for row in incoming:
        mapped = {
            "doi": row.get("doi") or "",
            "externalId": row.get("external_id") or "",
            "title": row.get("title") or "",
            "year": row.get("year"),
        }
        if keys.intersection(duplicate_keys(mapped)):
            duplicates += 1
    return duplicates


def preview_restore(
    session: Session,
    principal: Principal,
    settings: Settings,
    *,
    payload: dict[str, list[dict[str, Any]]],
    manifest: dict[str, Any],
    remap_workspace: bool = False,
) -> RestorePreview:
    verify_payload(
        payload,
        checksum=manifest.get("checksum"),
        signature=manifest.get("signature"),
        signing_key=settings.backup_signing_key,
    )
    selected, ignored = _supported_collections(payload)
    if not selected:
        raise _invalid("Backup payload contains no supported collections.")
    counts = {name: len(payload[name]) for name in selected}
    collections, collision_count = _preview_collisions(
        session, payload, selected, principal.workspace_id
    )
    duplicate_papers = _duplicate_papers(session, payload, principal.workspace_id)
    warnings = [f"Collection {name} is not supported and will be ignored." for name in ignored]
    if collision_count:
        warnings.append(
            f"{collision_count} incoming record(s) share an id with existing data. "
            "Merge keeps the existing row; clean restore replaces the collection."
        )
    if duplicate_papers:
        warnings.append(
            f"{duplicate_papers} incoming paper(s) may duplicate existing library entries "
            "by DOI or title."
        )
    schema_version = manifest.get("schemaVersion") or BACKUP_SCHEMA_VERSION
    if schema_version < BACKUP_SCHEMA_VERSION:
        warnings.append(
            f"Backup schema v{schema_version} predates v{BACKUP_SCHEMA_VERSION}; "
            "collections missing from the backup stay unchanged."
        )
    manifest_workspace = str(manifest.get("workspaceId") or "")
    workspace_match = manifest_workspace == str(principal.workspace_id)
    if manifest_workspace and not workspace_match:
        if remap_workspace:
            warnings.append(
                f"Records from workspace {manifest_workspace} will be imported into the "
                "active workspace."
            )
        else:
            warnings.append(
                f"This backup belongs to workspace {manifest_workspace}. "
                "Enable workspace remapping to restore it here."
            )
    return RestorePreview(
        schema_version=int(schema_version),
        app_version=str(manifest.get("appVersion") or ""),
        checksum_verified=True,
        collections=collections,
        counts=counts,
        total_records=sum(counts.values()),
        collision_count=collision_count,
        duplicate_papers=duplicate_papers,
        warnings=warnings,
        complete=bool(manifest.get("complete")),
        workspace_match=workspace_match,
    )


def preview_from_envelope(
    session: Session,
    principal: Principal,
    settings: Settings,
    *,
    content: Any,
    remap_workspace: bool = False,
) -> RestorePreview:
    envelope = parse_envelope(content)
    return preview_restore(
        session,
        principal,
        settings,
        payload=envelope["payload"],
        manifest=envelope["manifest"],
        remap_workspace=remap_workspace,
    )


def preview_from_manifest(
    session: Session,
    principal: Principal,
    settings: Settings,
    manifest_row: BackupManifest,
    *,
    remap_workspace: bool = False,
) -> RestorePreview:
    return preview_restore(
        session,
        principal,
        settings,
        payload=_payload_for_manifest(manifest_row),
        manifest=manifest_wire_for_restore(manifest_row),
        remap_workspace=remap_workspace,
    )


def manifest_wire_for_restore(manifest: BackupManifest) -> dict[str, Any]:
    return {
        "id": str(manifest.id),
        "workspaceId": str(manifest.workspace_id),
        "schemaVersion": manifest.schema_version,
        "appVersion": manifest.app_version,
        "checksum": manifest.checksum,
        "signature": manifest.signature,
        "complete": bool(manifest.complete),
        "scope": manifest.scope,
        "fileName": manifest.file_name,
    }


def _payload_for_manifest(manifest: BackupManifest) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(manifest.payload, dict):
        raise _conflict("This backup does not contain a restorable payload.")
    return cast(dict[str, list[dict[str, Any]]], manifest.payload)


def restore_from_manifest(
    session: Session,
    principal: Principal,
    settings: Settings,
    manifest_row: BackupManifest,
    *,
    strategy: str,
    confirm: bool,
    remap_workspace: bool = False,
) -> RestoreResult:
    if not confirm:
        raise _invalid("Restoring a backup requires confirm=true.", "confirm")
    payload = _payload_for_manifest(manifest_row)
    verify_payload(
        payload,
        checksum=manifest_row.checksum,
        signature=manifest_row.signature,
        signing_key=settings.backup_signing_key,
    )
    if manifest_row.schema_version > BACKUP_SCHEMA_VERSION:
        raise _invalid(
            f"Unsupported backup schema version {manifest_row.schema_version}. "
            f"This build supports up to v{BACKUP_SCHEMA_VERSION}."
        )
    if strategy == "clean" and not manifest_row.complete:
        raise _invalid("A clean restore requires a complete workspace backup.", "strategy")
    return apply_restore(
        session,
        principal,
        payload,
        strategy=strategy,
        remap_workspace=remap_workspace,
    )


__all__ = [
    "MAX_RESTORE_RECORDS",
    "RestorePreview",
    "RestoreResult",
    "apply_restore",
    "manifest_wire_for_restore",
    "preview_from_envelope",
    "preview_from_manifest",
    "preview_restore",
    "restore_from_manifest",
]
