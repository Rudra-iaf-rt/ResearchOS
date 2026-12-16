"""Streaming document upload and download endpoints (WP-9.1).

Uploads are parsed chunk-by-chunk from the request stream into a staging file,
validated without executing their contents, written to the configured object
storage provider, and only then recorded in PostgreSQL. Metadata create and the
idempotency receipt commit together; a failure after the object write deletes
the object so no incomplete upload can appear as completed.

Downloads always resolve the row inside the principal's workspace and return
the stored bytes with a checksum header. The internal storage key is never
included in a response.
"""

from __future__ import annotations

from contextlib import suppress
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.concurrency import IdempotentReplay, begin_idempotent, complete_idempotent
from app.api.resources import _etag
from app.audit.events import record_change, snapshot_record
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, FieldError
from app.db.session import get_session
from app.documents.service import (
    find_duplicate_document,
    normalize_description,
    open_document_stream,
    parse_optional_uuid,
    persist_document,
    validate_upload_references,
)
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.intelligence.worker import enqueue_processing
from app.models.knowledge import ResearchFile
from app.permissions import Permission
from app.permissions.artifacts import require_workspace_permission
from app.schemas import resources as schemas
from app.storage.base import StorageProvider
from app.storage.factory import get_storage_provider
from app.storage.multipart import StagedMultipartUpload, parse_streaming_multipart
from app.storage.paths import safe_content_disposition, sanitize_display_filename
from app.storage.validation import (
    validate_document_content,
    validate_document_declaration,
)

router = APIRouter(tags=["Documents"])


def _get_file(session: Session, workspace_id: UUID, file_id: UUID) -> ResearchFile:
    statement = select(ResearchFile).where(
        ResearchFile.id == file_id,
        ResearchFile.workspace_id == workspace_id,
        ResearchFile.deleted_at.is_(None),
    )
    record = session.execute(statement).scalar_one_or_none()
    if record is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    return record


def _file_body(record: ResearchFile) -> dict[str, Any]:
    return schemas.ResearchFileResponse.model_validate(record).model_dump(
        by_alias=True, mode="json"
    )


def _replay(replay: IdempotentReplay) -> JSONResponse:
    """Return a stored upload response tagged as an idempotent replay."""
    headers = dict(replay.headers)
    headers["Idempotency-Replayed"] = "true"
    return JSONResponse(status_code=replay.status_code, content=replay.body, headers=headers)


def _form_field(staged: StagedMultipartUpload, *names: str) -> str | None:
    for name in names:
        value = staged.fields.get(name)
        if value is not None:
            return value
    return None


@router.post(
    "/workspaces/{workspace_id}/files/upload",
    response_model=schemas.ResearchFileResponse,
    status_code=201,
    summary="Upload one document binary",
    description=(
        "Streams one multipart file into workspace-scoped object storage, validates "
        "type and content, records a SHA-256 checksum, and creates the metadata row. "
        "Supported formats: PDF, DOCX, TXT, CSV, JSON."
    ),
)
async def upload_document(
    request: Request,
    response: Response,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    provider: StorageProvider = Depends(get_storage_provider),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    # Use the app's resolved settings (not the process-global cache) so an
    # injected test/deployment configuration governs the upload limit and
    # staging directory.
    settings: Settings = request.app.state.settings

    staged = await parse_streaming_multipart(
        request,
        max_file_bytes=settings.document_max_upload_bytes,
        staging_dir=settings.document_staging_dir,
    )
    try:
        display_name = sanitize_display_filename(staged.filename)
        spec = validate_document_declaration(display_name, staged.content_type)
        validate_document_content(
            staged.staging_path,
            spec,
            staged.size,
            max_bytes=settings.document_max_upload_bytes,
        )

        folder_id = parse_optional_uuid(_form_field(staged, "folderId", "folder_id"), "folderId")
        project_id = parse_optional_uuid(
            _form_field(staged, "projectId", "project_id"), "projectId"
        )
        description = normalize_description(_form_field(staged, "description"))
        validate_upload_references(
            session,
            workspace_id=workspace_id,
            folder_id=folder_id,
            project_id=project_id,
        )

        idempotent_payload = {
            "filename": display_name,
            "size": staged.size,
            "checksumSha256": staged.checksum_sha256,
            "folderId": str(folder_id) if folder_id else None,
            "projectId": str(project_id) if project_id else None,
            "description": description,
        }
        key_row, replay = begin_idempotent(
            session,
            principal,
            idempotency_key,
            request.method,
            request.url.path,
            idempotent_payload,
        )
        if replay is not None:
            return _replay(replay)

        duplicate = find_duplicate_document(session, workspace_id, staged.checksum_sha256)
        if duplicate is not None:
            raise AppError(
                ErrorCode.CONFLICT,
                "A document with identical content already exists in this workspace.",
                errors=[
                    FieldError(
                        field="file",
                        code="DUPLICATE_CHECKSUM",
                        message=(
                            f"The same SHA-256 digest is already stored as file {duplicate.id}."
                        ),
                    )
                ],
                extra={"existingFileId": str(duplicate.id)},
            )

        record: ResearchFile | None = None
        storage_key: str | None = None
        headers: dict[str, str] = {}
        try:
            stored_document = persist_document(
                session,
                provider,
                principal,
                workspace_id=workspace_id,
                staged_path=staged.staging_path,
                display_name=display_name,
                content_type=staged.content_type,
                spec=spec,
                size=staged.size,
                checksum_sha256=staged.checksum_sha256,
                folder_id=folder_id,
                project_id=project_id,
                description=description,
            )
            record = stored_document.record
            storage_key = record.storage_key
            if (
                settings.processing_enabled
                and settings.processing_worker_enabled
                and settings.processing_auto_enqueue
            ):
                enqueue_processing(session, record, settings, principal.user_id)

            record_change(
                session,
                principal=principal,
                workspace_id=workspace_id,
                action="file.create",
                target_type="file",
                target_id=record.id,
                project_id=record.project_id,
                after=snapshot_record(record),
                changed_fields=sorted(snapshot_record(record)),
                metadata={"source": "document_upload"},
                ip=request.client.host if request.client else None,
                user_agent=request.headers.get("user-agent"),
            )

            body = _file_body(record)
            location = f"{request.url.path.rsplit('/', 1)[0]}/{record.id}"
            headers = {
                "ETag": _etag(record),
                "Location": location,
                "X-Checksum-Sha256": record.checksum_sha256 or "",
            }
            if key_row is not None:
                complete_idempotent(
                    key_row,
                    201,
                    body,
                    headers,
                    result_id=record.id,
                )

            session.commit()
        except BaseException:
            session.rollback()
            if storage_key is not None:
                with suppress(Exception):
                    provider.delete(storage_key)
            raise

        response.headers.update(headers)
        return record
    finally:
        staged.cleanup()


@router.get(
    "/workspaces/{workspace_id}/files/{file_id}/download",
    summary="Download one stored document",
    description=(
        "Streams a stored binary for the principal's workspace. Metadata-only "
        "legacy records return 409 because no binary exists."
    ),
)
def download_document(
    request: Request,
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    provider: StorageProvider = Depends(get_storage_provider),
) -> StreamingResponse:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    settings: Settings = request.app.state.settings
    record = _get_file(session, workspace_id, file_id)
    stream = open_document_stream(provider, record, chunk_size=settings.document_upload_chunk_bytes)

    headers = {
        "Content-Disposition": safe_content_disposition(record.name),
        "Content-Length": str(record.size),
        "X-Checksum-Sha256": record.checksum_sha256 or "",
        "Cache-Control": "private, no-store",
        "ETag": f'"{record.checksum_sha256 or record.version}"',
    }
    return StreamingResponse(
        stream,
        media_type=record.content_type or "application/octet-stream",
        headers=headers,
    )


__all__ = ["router"]
