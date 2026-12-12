"""Durable import, export, backup, and restore endpoints (WP-8).

Every route is workspace-scoped and server-authoritative:

* import validation and execution rederive record status, mapped values, and
  duplicates from the stored source rows and mapping;
* export and backup manifests carry a SHA-256 payload checksum and an
  HMAC-SHA256 signature;
* restore verifies the envelope, validates every relationship, and applies the
  payload inside one savepoint so a failure leaves the workspace unchanged;
* every successful write emits exactly one audit event.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import record_change
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.data.export import create_export
from app.data.imports import (
    cancel_import,
    create_import_job,
    execute_import,
    validate_import,
)
from app.data.restore import (
    preview_from_envelope,
    preview_from_manifest,
    restore_from_manifest,
)
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.models.data_jobs import BackupManifest, ExportJob, ImportJob
from app.permissions import Permission
from app.permissions.artifacts import require_workspace_permission
from app.schemas import data_jobs as schemas

router = APIRouter(tags=["data"])


def _not_found(what: str) -> AppError:
    return AppError(ErrorCode.NOT_FOUND, f"{what} not found.")


def _get_import(session: Session, workspace_id: UUID, import_id: UUID) -> ImportJob:
    job = session.execute(
        select(ImportJob).where(
            ImportJob.id == import_id,
            ImportJob.workspace_id == workspace_id,
        )
    ).scalar_one_or_none()
    if job is None:
        raise _not_found("Import job")
    return job


def _get_manifest(session: Session, workspace_id: UUID, backup_id: UUID) -> BackupManifest:
    manifest = session.execute(
        select(BackupManifest).where(
            BackupManifest.id == backup_id,
            BackupManifest.workspace_id == workspace_id,
        )
    ).scalar_one_or_none()
    if manifest is None:
        raise _not_found("Backup")
    return manifest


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


def _summary_int(value: object, key: str) -> int:
    if isinstance(value, dict):
        item = value.get(key, 0)
        if isinstance(item, int) and not isinstance(item, bool):
            return item
    return 0


# --- imports ---------------------------------------------------------------


@router.post(
    "/workspaces/{workspace_id}/imports/validate",
    response_model=schemas.ImportValidationResponse,
    summary="Validate parsed import rows without persisting a job",
)
def validate_import_route(
    payload: schemas.ValidateImportRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> schemas.ImportValidationResponse:
    require_workspace_permission(principal, Permission.ARTIFACT_WRITE)
    result = validate_import(
        session,
        principal,
        mapping=payload.mapping,
        records=[record.model_dump() for record in payload.records],
        project_id=payload.project_id,
    )
    return schemas.ImportValidationResponse(
        records=result.records,
        summary=result.summary,
        warnings=result.warnings,
    )


@router.post(
    "/workspaces/{workspace_id}/imports",
    response_model=schemas.ImportJobResponse,
    status_code=201,
    summary="Create a durable import job from server-validated rows",
)
def create_import_route(
    request: Request,
    response: Response,
    payload: schemas.CreateImportRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ImportJob:
    require_workspace_permission(principal, Permission.ARTIFACT_WRITE)
    job = create_import_job(
        session,
        principal,
        source=payload.source,
        file_name=payload.file_name,
        mapping=payload.mapping,
        records=[record.model_dump() for record in payload.records],
        project_id=payload.project_id,
    )
    _audit(
        session,
        request,
        principal,
        action="import.create",
        target_type="import_job",
        target_id=job.id,
        project_id=job.project_id,
        metadata={
            "source": job.source,
            "fileName": job.file_name,
            "recordCount": _summary_int(job.summary, "total"),
        },
    )
    session.commit()
    session.refresh(job)
    response.headers["Location"] = f"{request.url.path}/{job.id}"
    return job


@router.get(
    "/workspaces/{workspace_id}/imports",
    response_model=list[schemas.ImportJobResponse],
    summary="List import jobs for the workspace",
)
def list_imports_route(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[ImportJob]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return list(
        session.execute(
            select(ImportJob)
            .where(ImportJob.workspace_id == workspace_id)
            .order_by(ImportJob.created_at.desc(), ImportJob.id.desc())
        ).scalars()
    )


@router.get(
    "/workspaces/{workspace_id}/imports/{import_id}",
    response_model=schemas.ImportJobResponse,
    summary="Read one import job",
)
def get_import_route(
    import_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ImportJob:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    return _get_import(session, workspace_id, import_id)


@router.post(
    "/workspaces/{workspace_id}/imports/{import_id}/execute",
    response_model=schemas.ImportJobResponse,
    summary="Execute an import job with server-side revalidation",
)
def execute_import_route(
    request: Request,
    import_id: UUID,
    payload: schemas.ExecuteImportRequest | None = None,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ImportJob:
    require_workspace_permission(principal, Permission.ARTIFACT_WRITE)
    job = _get_import(session, workspace_id, import_id)
    summary = execute_import(
        session,
        principal,
        job,
        overwrite_duplicates=bool(payload and payload.overwrite_duplicates),
    )
    _audit(
        session,
        request,
        principal,
        action="import.execute",
        target_type="import_job",
        target_id=job.id,
        project_id=job.project_id,
        metadata={
            "imported": int(summary.get("imported", 0)),
            "skipped": int(summary.get("skipped", 0)),
            "overwriteDuplicates": bool(job.overwrite_duplicates),
        },
    )
    session.commit()
    session.refresh(job)
    return job


@router.post(
    "/workspaces/{workspace_id}/imports/{import_id}/cancel",
    response_model=schemas.ImportJobResponse,
    summary="Cancel an import job and persist the cancellation",
)
def cancel_import_route(
    request: Request,
    import_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ImportJob:
    require_workspace_permission(principal, Permission.ARTIFACT_WRITE)
    job = _get_import(session, workspace_id, import_id)
    changed = cancel_import(session, job)
    if changed:
        _audit(
            session,
            request,
            principal,
            action="import.cancel",
            target_type="import_job",
            target_id=job.id,
            project_id=job.project_id,
        )
    session.commit()
    session.refresh(job)
    return job


# --- exports and backups ---------------------------------------------------


def _create_export_response(
    request: Request,
    response: Response,
    payload: schemas.CreateExportRequest,
    *,
    workspace_id: UUID,
    principal: Principal,
    settings: Settings,
    session: Session,
    backup: bool,
) -> schemas.ExportResponse:
    require_workspace_permission(principal, Permission.DATA_EXPORT)
    result = create_export(
        session,
        principal,
        settings,
        scope=payload.scope,
        format=payload.format,
        project_id=payload.project_id,
    )
    _audit(
        session,
        request,
        principal,
        action="backup.create" if backup else "export.create",
        target_type="export_job",
        target_id=result.job.id,
        project_id=payload.project_id,
        metadata={
            "scope": result.job.scope,
            "format": result.job.format,
            "fileName": result.job.file_name,
            "bytes": result.job.bytes,
            "checksum": result.job.checksum,
        },
    )
    session.commit()
    session.refresh(result.job)
    if result.manifest is not None:
        session.refresh(result.manifest)
    response.headers["Content-Disposition"] = f'attachment; filename="{result.file_name}"'
    response.headers["X-Checksum-SHA256"] = result.job.checksum
    return schemas.ExportResponse(
        job=schemas.ExportJobResponse.model_validate(result.job),
        manifest=(
            schemas.BackupManifestResponse.model_validate(result.manifest)
            if result.manifest is not None
            else None
        ),
        content=result.content,
        mime_type=result.mime_type,
        file_name=result.file_name,
    )


@router.post(
    "/workspaces/{workspace_id}/exports",
    response_model=schemas.ExportResponse,
    status_code=201,
    summary="Create an export artifact",
)
def create_export_route(
    request: Request,
    response: Response,
    payload: schemas.CreateExportRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> schemas.ExportResponse:
    return _create_export_response(
        request,
        response,
        payload,
        workspace_id=workspace_id,
        principal=principal,
        settings=settings,
        session=session,
        backup=False,
    )


@router.get(
    "/workspaces/{workspace_id}/exports",
    response_model=list[schemas.ExportJobResponse],
    summary="List export jobs for the workspace",
)
def list_exports_route(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[ExportJob]:
    require_workspace_permission(principal, Permission.DATA_EXPORT)
    return list(
        session.execute(
            select(ExportJob)
            .where(ExportJob.workspace_id == workspace_id)
            .order_by(ExportJob.created_at.desc(), ExportJob.id.desc())
        ).scalars()
    )


@router.post(
    "/workspaces/{workspace_id}/backups",
    response_model=schemas.ExportResponse,
    status_code=201,
    summary="Create a signed full workspace backup",
)
def create_backup_route(
    request: Request,
    response: Response,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> schemas.ExportResponse:
    return _create_export_response(
        request,
        response,
        schemas.CreateExportRequest(scope="workspace", format="json"),
        workspace_id=workspace_id,
        principal=principal,
        settings=settings,
        session=session,
        backup=True,
    )


@router.get(
    "/workspaces/{workspace_id}/backups",
    response_model=list[schemas.BackupManifestResponse],
    summary="List backup manifests for the workspace",
)
def list_backups_route(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[BackupManifest]:
    require_workspace_permission(principal, Permission.DATA_EXPORT)
    return list(
        session.execute(
            select(BackupManifest)
            .where(BackupManifest.workspace_id == workspace_id)
            .order_by(BackupManifest.created_at.desc(), BackupManifest.id.desc())
        ).scalars()
    )


@router.post(
    "/workspaces/{workspace_id}/backups/preview",
    response_model=schemas.RestorePreviewResponse,
    summary="Validate and preview a backup before restoring",
)
def preview_restore_route(
    payload: schemas.PreviewRestoreRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> schemas.RestorePreviewResponse:
    require_workspace_permission(principal, Permission.DATA_EXPORT)
    if payload.content is not None:
        preview = preview_from_envelope(
            session,
            principal,
            settings,
            content=payload.content,
            remap_workspace=payload.remap_workspace,
        )
    else:
        manifest = _get_manifest(session, workspace_id, payload.backup_id)  # type: ignore[arg-type]
        preview = preview_from_manifest(
            session,
            principal,
            settings,
            manifest,
            remap_workspace=payload.remap_workspace,
        )
    return schemas.RestorePreviewResponse(
        schema_version=preview.schema_version,
        app_version=preview.app_version,
        checksum_verified=preview.checksum_verified,
        collections=preview.collections,
        counts=preview.counts,
        total_records=preview.total_records,
        collision_count=preview.collision_count,
        duplicate_papers=preview.duplicate_papers,
        warnings=preview.warnings,
        complete=preview.complete,
        workspace_match=preview.workspace_match,
    )


@router.post(
    "/workspaces/{workspace_id}/backups/{backup_id}/restore",
    response_model=schemas.RestoreResultResponse,
    summary="Restore a signed backup atomically",
)
def restore_backup_route(
    request: Request,
    backup_id: UUID,
    payload: schemas.RestoreRequest,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> schemas.RestoreResultResponse:
    require_workspace_permission(principal, Permission.DATA_RESTORE)
    manifest = _get_manifest(session, workspace_id, backup_id)
    result = restore_from_manifest(
        session,
        principal,
        settings,
        manifest,
        strategy=payload.strategy,
        confirm=payload.confirm,
        remap_workspace=payload.remap_workspace,
    )
    _audit(
        session,
        request,
        principal,
        action="data.restore",
        target_type="workspace",
        target_id=workspace_id,
        metadata={
            "backupId": str(manifest.id),
            "fileName": manifest.file_name,
            "strategy": result.strategy,
            "imported": result.imported,
            "skipped": result.skipped,
            "collections": result.collections,
            "remappedWorkspace": result.remapped_workspace,
        },
    )
    session.commit()
    return schemas.RestoreResultResponse(
        strategy=result.strategy,
        imported=result.imported,
        skipped=result.skipped,
        collections=result.collections,
        warnings=result.warnings,
        remapped_workspace=result.remapped_workspace,
    )


__all__ = ["router"]
