"""Document binary orchestration behind the WP-9.1 endpoints.

The service owns the ordering that keeps storage and metadata consistent:

1. the upload has already been streamed to a staging file by
   :mod:`app.storage.multipart`;
2. file type, declared MIME type, size, and binary signatures are validated
   without executing or interpreting the document;
3. the binary is written to the configured provider and verified with SHA-256;
4. only then is the workspace-scoped metadata row inserted.

The route commits metadata and the idempotency receipt in one transaction. If
anything fails after the object was written, the route deletes the object as a
compensating action, so a failed upload never leaves a completed record.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode, FieldError
from app.identity.principal import Principal
from app.models.common import uuid7
from app.models.knowledge import Folder, ResearchFile
from app.models.projects import Project
from app.storage.base import (
    StorageIntegrityError,
    StorageObjectNotFoundError,
    StorageProvider,
    StorageSecurityError,
    StorageUnavailableError,
    StoredObject,
)
from app.storage.paths import build_storage_key, sanitize_display_filename
from app.storage.validation import SupportedDocumentSpec, normalize_mime_type

MAX_DESCRIPTION_LENGTH = 2000


@dataclass(frozen=True, slots=True)
class StoredDocument:
    """A persisted metadata row and the object written for it."""

    record: ResearchFile
    stored: StoredObject


def _storage_error(exc: Exception) -> AppError:
    """Map an internal storage failure to a safe, non-leaking API error."""
    if isinstance(exc, StorageSecurityError):
        return AppError(
            ErrorCode.BAD_REQUEST,
            "The document could not be stored because its name or workspace scope is invalid.",
        )
    if isinstance(exc, StorageIntegrityError):
        return AppError(
            ErrorCode.INTERNAL,
            "The uploaded document failed an integrity check and was not saved.",
        )
    return AppError(
        ErrorCode.UNAVAILABLE,
        "Document storage is temporarily unavailable. The upload was not saved.",
    )


def parse_optional_uuid(raw: str | None, field: str) -> UUID | None:
    """Parse a multipart UUID field, treating blank values as absent."""
    if raw is None or raw.strip() == "":
        return None
    try:
        return UUID(raw.strip())
    except ValueError as exc:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"{field} must be a valid UUID.",
            errors=[
                FieldError(
                    field=field,
                    code="INVALID_UUID",
                    message=f"'{raw}' is not a valid UUID.",
                )
            ],
        ) from exc


def _existing_reference(session: Session, model: Any, workspace_id: UUID, record_id: UUID) -> bool:
    return (
        session.execute(
            select(model.id).where(
                model.id == record_id,
                model.workspace_id == workspace_id,
                model.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        is not None
    )


def validate_upload_references(
    session: Session,
    *,
    workspace_id: UUID,
    folder_id: UUID | None,
    project_id: UUID | None,
) -> None:
    """Reject folder/project references outside the principal's workspace."""
    if folder_id is not None and not _existing_reference(
        session, Folder, workspace_id, folder_id
    ):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Choose a folder in this workspace.",
            errors=[
                FieldError(
                    field="folderId",
                    code="FOLDER_NOT_FOUND",
                    message="The destination folder does not exist in this workspace.",
                )
            ],
        )
    if project_id is not None and not _existing_reference(
        session, Project, workspace_id, project_id
    ):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Choose a project in this workspace.",
            errors=[
                FieldError(
                    field="projectId",
                    code="PROJECT_NOT_FOUND",
                    message="The associated project does not exist in this workspace.",
                )
            ],
        )


def normalize_description(raw: str | None) -> str | None:
    """Trim an optional multipart description and enforce a sane bound."""
    if raw is None:
        return None
    description = raw.strip()
    if not description:
        return None
    if len(description) > MAX_DESCRIPTION_LENGTH:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"Description must not exceed {MAX_DESCRIPTION_LENGTH} characters.",
            errors=[
                FieldError(
                    field="description",
                    code="TOO_LONG",
                    message=f"Maximum length is {MAX_DESCRIPTION_LENGTH} characters.",
                )
            ],
        )
    return description


def find_duplicate_document(
    session: Session, workspace_id: UUID, checksum_sha256: str
) -> ResearchFile | None:
    """Return a live completed record with the same content digest, if any."""
    return session.execute(
        select(ResearchFile).where(
            ResearchFile.workspace_id == workspace_id,
            ResearchFile.checksum_sha256 == checksum_sha256,
            ResearchFile.upload_status == "completed",
            ResearchFile.deleted_at.is_(None),
        )
    ).scalars().first()


def persist_document(
    session: Session,
    provider: StorageProvider,
    principal: Principal,
    *,
    workspace_id: UUID,
    staged_path: Path,
    display_name: str,
    content_type: str | None,
    spec: SupportedDocumentSpec,
    size: int,
    checksum_sha256: str,
    folder_id: UUID | None,
    project_id: UUID | None,
    description: str | None,
) -> StoredDocument:
    """Store already-validated staged bytes and flush one metadata row."""
    storage_id = uuid7()
    storage_key = build_storage_key(workspace_id, storage_id, display_name)
    canonical_type = normalize_mime_type(content_type) or spec.canonical_mime

    try:
        stored = provider.put_file(
            storage_key=storage_key,
            file_path=staged_path,
            size=size,
            checksum_sha256=checksum_sha256,
            content_type=canonical_type,
        )
    except (
        StorageIntegrityError,
        StorageObjectNotFoundError,
        StorageSecurityError,
        StorageUnavailableError,
    ) as exc:
        raise _storage_error(exc) from exc

    person = {
        "id": str(principal.user_id),
        "name": principal.display_name,
        "initials": "".join(
            word[0].upper() for word in principal.display_name.split() if word
        )[:2]
        or "U",
        "role": principal.role,
        "color": "#0D9488",
    }
    record = ResearchFile(
        workspace_id=workspace_id,
        created_by=principal.user_id,
        updated_by=principal.user_id,
        name=sanitize_display_filename(display_name),
        kind=spec.kind,
        size=stored.size,
        folder_id=folder_id,
        project_id=project_id,
        uploaded_at=datetime.now(UTC),
        uploaded_by_id=principal.user_id,
        uploaded_by_person=person,
        starred=False,
        description=description,
        storage_id=storage_id,
        storage_key=storage_key,
        storage_provider=provider.provider_name,
        content_type=spec.canonical_mime,
        checksum_sha256=stored.checksum_sha256,
        upload_status="completed",
    )
    session.add(record)
    session.flush()
    session.refresh(record)
    return StoredDocument(record=record, stored=stored)


def open_document_stream(
    provider: StorageProvider,
    record: ResearchFile,
    *,
    chunk_size: int,
) -> Iterator[bytes]:
    """Return a verified storage stream for a completed document record."""
    if record.upload_status != "completed" or not record.storage_key:
        raise AppError(
            ErrorCode.CONFLICT,
            "This file record was imported as metadata only and has no stored binary.",
        )

    try:
        head = provider.head(record.storage_key)
    except (StorageObjectNotFoundError, StorageSecurityError) as exc:
        raise AppError(ErrorCode.NOT_FOUND, "Stored document binary was not found.") from exc
    except StorageUnavailableError as exc:
        raise _storage_error(exc) from exc

    if head is None:
        raise AppError(ErrorCode.NOT_FOUND, "Stored document binary was not found.")
    if head.size != record.size:
        raise AppError(
            ErrorCode.UNAVAILABLE,
            "Stored document failed a size integrity check and was not served.",
        )

    try:
        stream = provider.open_stream(record.storage_key, chunk_size=chunk_size)
    except (StorageObjectNotFoundError, StorageSecurityError) as exc:
        raise AppError(ErrorCode.NOT_FOUND, "Stored document binary was not found.") from exc
    except StorageUnavailableError as exc:
        raise _storage_error(exc) from exc
    return stream


__all__ = [
    "MAX_DESCRIPTION_LENGTH",
    "StoredDocument",
    "find_duplicate_document",
    "normalize_description",
    "open_document_stream",
    "parse_optional_uuid",
    "persist_document",
    "validate_upload_references",
]
