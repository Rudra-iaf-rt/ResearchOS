"""Workspace document processing and source inspection."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, literal_column, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.intelligence.datasets import summarize_dataset
from app.intelligence.embeddings import semantic_rank
from app.intelligence.metadata import enrich_document_metadata, update_manual_fields
from app.intelligence.processing import process_document
from app.intelligence.providers import build_enricher
from app.intelligence.worker import enqueue_processing
from app.models.intelligence import (
    Dataset,
    DatasetVersion,
    DocumentAnalysis,
    DocumentAnalysisField,
    DocumentMetadata,
    DocumentPage,
    DocumentPassage,
    DocumentProcessingRun,
    DocumentReference,
    ProcessingJob,
)
from app.models.knowledge import ResearchFile
from app.models.projects import Project
from app.models.reasoning import Experiment
from app.permissions import Permission
from app.permissions.artifacts import require_workspace_permission
from app.storage.base import StorageProvider
from app.storage.factory import get_storage_provider

router = APIRouter(
    prefix="/workspaces/{workspace_id}/document-intelligence", tags=["Document intelligence"]
)


def _document(workspace_id: UUID, file_id: UUID) -> Select[tuple[ResearchFile]]:
    return select(ResearchFile).where(
        ResearchFile.workspace_id == workspace_id,
        ResearchFile.id == file_id,
        ResearchFile.deleted_at.is_(None),
    )


@router.post("/files/{file_id}/runs", status_code=201)
def start_run(
    request: Request,
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    provider: StorageProvider = Depends(get_storage_provider),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    settings: Settings = request.app.state.settings
    if not settings.processing_enabled:
        raise AppError(ErrorCode.UNAVAILABLE, "Document processing is disabled.")
    document = session.scalar(_document(workspace_id, file_id).with_for_update())
    if document is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    if not document.has_content:
        raise AppError(ErrorCode.CONFLICT, "This file has no stored binary.")
    run = process_document(session, document, settings, provider, principal.user_id)
    session.commit()
    return _run_response(run)


def _run_response(run: DocumentProcessingRun) -> dict[str, object]:
    return {
        "id": run.id,
        "version": run.version_number,
        "current": run.is_current,
        "status": run.status,
        "extraction": run.extraction_status,
        "metadata": run.metadata_status,
        "indexing": run.indexing_status,
        "embedding": run.embedding_status,
        "analysis": run.analysis_status,
        "pageCount": run.page_count,
        "ocrFailures": run.ocr_failures,
        "startedAt": run.started_at,
        "completedAt": run.completed_at,
        "errorCode": run.error_code,
        "errorMessage": run.error_message,
    }


@router.get("/files/{file_id}/runs")
def list_runs(
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> list[dict[str, object]]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    runs = session.scalars(
        select(DocumentProcessingRun)
        .where(
            DocumentProcessingRun.workspace_id == workspace_id,
            DocumentProcessingRun.document_id == file_id,
            DocumentProcessingRun.deleted_at.is_(None),
        )
        .order_by(DocumentProcessingRun.version_number.desc())
        .offset(offset)
        .limit(limit)
    )
    return [_run_response(run) for run in runs]


@router.get("/files/{file_id}/runs/{run_id}/pages/{page_number}")
def get_page(
    file_id: UUID,
    run_id: UUID,
    page_number: int,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    page = session.scalar(
        select(DocumentPage)
        .join(DocumentProcessingRun, DocumentProcessingRun.id == DocumentPage.run_id)
        .where(
            DocumentPage.workspace_id == workspace_id,
            DocumentPage.document_id == file_id,
            DocumentPage.run_id == run_id,
            DocumentPage.page_number == page_number,
            DocumentPage.deleted_at.is_(None),
            DocumentProcessingRun.workspace_id == workspace_id,
            DocumentProcessingRun.document_id == file_id,
            DocumentProcessingRun.deleted_at.is_(None),
        )
    )
    if page is None:
        raise AppError(ErrorCode.NOT_FOUND, "Extracted page not found.")
    return {
        "documentId": file_id,
        "runId": run_id,
        "page": page.page_number,
        "text": page.text,
        "nativeText": page.native_text,
        "ocrText": page.ocr_text,
        "width": page.width,
        "height": page.height,
        "blocks": page.blocks,
        "headings": page.headings,
        "paragraphs": page.paragraphs,
        "readingOrder": page.reading_order,
        "extractionMethod": page.extraction_method,
        "scanned": page.is_scanned,
        "ocrUsed": page.ocr_used,
        "ocrConfidence": page.ocr_confidence,
        "ocrError": page.ocr_error,
    }


@router.get("/files/{file_id}/metadata")
def get_metadata(
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    metadata = session.scalar(
        select(DocumentMetadata).where(
            DocumentMetadata.workspace_id == workspace_id,
            DocumentMetadata.document_id == file_id,
            DocumentMetadata.deleted_at.is_(None),
        )
    )
    if metadata is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document metadata has not been extracted.")
    return _metadata_response(metadata)


def _metadata_response(metadata: DocumentMetadata) -> dict[str, object]:
    return {
        "duplicateCandidates": metadata.duplicate_candidates,
        "title": metadata.title,
        "authors": metadata.authors,
        "doi": metadata.doi,
        "year": metadata.year,
        "abstract": metadata.abstract,
        "keywords": metadata.keywords,
        "venue": metadata.venue,
        "publisher": metadata.publisher,
        "isbn": metadata.isbn,
        "extracted": metadata.extracted_fields,
        "enriched": metadata.enriched_fields,
        "manual": metadata.manual_fields,
        "confidence": metadata.confidence,
        "provenance": metadata.provenance,
    }


@router.patch("/files/{file_id}/metadata")
def correct_metadata(
    file_id: UUID,
    changes: dict[str, object],
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    metadata = update_manual_fields(
        session,
        workspace_id=workspace_id,
        document_id=file_id,
        changes=changes,
        actor_id=principal.user_id,
    )
    session.commit()
    return _metadata_response(metadata)


@router.post("/files/{file_id}/metadata/enrich")
def enrich_metadata(
    request: Request,
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    document = session.scalar(_document(workspace_id, file_id).with_for_update())
    if document is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    metadata = session.scalar(
        select(DocumentMetadata)
        .where(
            DocumentMetadata.workspace_id == workspace_id,
            DocumentMetadata.document_id == file_id,
            DocumentMetadata.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if metadata is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document metadata has not been extracted.")
    settings: Settings = request.app.state.settings
    enrich_document_metadata(
        session,
        workspace_id=workspace_id,
        document=document,
        metadata=metadata,
        enricher=build_enricher(settings),
        actor_id=principal.user_id,
    )
    session.commit()
    return _metadata_response(metadata)


@router.get("/files/{file_id}/runs/{run_id}/references")
def list_references(
    file_id: UUID,
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> list[dict[str, object]]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    rows = session.scalars(
        select(DocumentReference)
        .join(DocumentProcessingRun, DocumentProcessingRun.id == DocumentReference.run_id)
        .where(
            DocumentReference.workspace_id == workspace_id,
            DocumentReference.document_id == file_id,
            DocumentReference.run_id == run_id,
            DocumentReference.deleted_at.is_(None),
            DocumentProcessingRun.workspace_id == workspace_id,
            DocumentProcessingRun.document_id == file_id,
            DocumentProcessingRun.deleted_at.is_(None),
        )
        .order_by(DocumentReference.order_index, DocumentReference.id)
        .offset(offset)
        .limit(limit)
    )
    return [
        {
            "id": row.id,
            "text": row.raw_text,
            "doi": row.doi,
            "page": row.page_number,
            "title": row.title,
            "authors": row.authors,
            "year": row.year,
            "provenance": row.provenance,
            "confidence": row.confidence,
        }
        for row in rows
    ]


@router.get("/search")
def search_documents(
    q: str = Query(min_length=1, max_length=300),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    project_id: UUID | None = None,
    folder_id: UUID | None = None,
    publication_year: int | None = None,
    document_type: str | None = Query(None, max_length=40),
    status: str | None = Query(None, max_length=32),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    sort: Literal["relevance", "recent"] = "relevance",
    document_ids: list[UUID] | None = Query(default=None, max_length=100),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    terms = func.websearch_to_tsquery(literal_column("'simple'::regconfig"), q)
    content = func.to_tsvector(literal_column("'simple'::regconfig"), DocumentPassage.text)
    description = func.to_tsvector(
        literal_column("'simple'::regconfig"),
        func.concat_ws(
            " ",
            ResearchFile.name,
            DocumentMetadata.title,
            DocumentMetadata.doi,
            func.array_to_string(DocumentMetadata.authors, " "),
            func.array_to_string(DocumentMetadata.keywords, " "),
        ),
    )
    score = func.ts_rank(content, terms) + func.ts_rank(description, terms)
    excerpt = func.ts_headline(
        literal_column("'simple'::regconfig"),
        DocumentPassage.text,
        terms,
        "StartSel=,StopSel=,MaxWords=45,MinWords=12,MaxFragments=1",
    )
    query_words = set(re.findall(r"\w+", q.casefold()))
    statement = (
        select(DocumentPassage, ResearchFile, DocumentMetadata, score, excerpt)
        .join(ResearchFile, ResearchFile.id == DocumentPassage.document_id)
        .join(DocumentProcessingRun, DocumentProcessingRun.id == DocumentPassage.run_id)
        .outerjoin(
            DocumentMetadata,
            (DocumentMetadata.document_id == ResearchFile.id)
            & (DocumentMetadata.workspace_id == workspace_id)
            & DocumentMetadata.deleted_at.is_(None),
        )
        .where(
            ResearchFile.workspace_id == workspace_id,
            ResearchFile.deleted_at.is_(None),
            DocumentPassage.workspace_id == workspace_id,
            DocumentPassage.deleted_at.is_(None),
            DocumentProcessingRun.workspace_id == workspace_id,
            DocumentProcessingRun.document_id == ResearchFile.id,
            DocumentProcessingRun.is_current.is_(True),
            DocumentProcessingRun.deleted_at.is_(None),
            content.bool_op("@@")(terms) | description.bool_op("@@")(terms),
        )
    )
    for column, value in (
        (ResearchFile.project_id, project_id),
        (ResearchFile.folder_id, folder_id),
        (DocumentMetadata.year, publication_year),
        (DocumentMetadata.document_type, document_type),
        (DocumentProcessingRun.status, status),
    ):
        if value is not None:
            statement = statement.where(column == value)
    if isinstance(document_ids, list):
        statement = statement.where(ResearchFile.id.in_(document_ids))
    ordering = ResearchFile.uploaded_at.desc() if sort == "recent" else score.desc()
    rows = session.execute(
        statement.order_by(ordering, DocumentPassage.id).offset(offset).limit(limit + 1)
    ).all()
    return {
        "items": [
            {
                "documentId": document.id,
                "title": metadata.title if metadata and metadata.title else document.name,
                "doi": metadata.doi if metadata else None,
                "authors": metadata.authors if metadata else [],
                "year": metadata.year if metadata else None,
                "runId": passage.run_id,
                "passageId": passage.id,
                "page": passage.page_number,
                "section": passage.section,
                "snippet": snippet[:600],
                "matchedTerms": sorted(
                    query_words
                    & set(
                        re.findall(
                            r"\w+",
                            (
                                f"{snippet} {document.name} "
                                + (metadata.title or "" if metadata else "")
                            ).casefold(),
                        )
                    )
                ),
                "provenance": passage.provenance,
                "score": relevance,
            }
            for passage, document, metadata, relevance, snippet in rows[:limit]
        ],
        "nextOffset": offset + limit if len(rows) > limit else None,
    }


@router.get("/semantic-search")
def search_semantic(
    request: Request,
    q: str = Query(min_length=1, max_length=300),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    limit: int = Query(25, ge=1, le=100),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    settings: Settings = request.app.state.settings
    outcome = semantic_rank(
        session, workspace_id=workspace_id, query=q, settings=settings, limit=limit
    )
    return {
        "status": outcome["status"],
        "items": [
            {
                "documentId": item["documentId"],
                "title": item["file"].name,
                "runId": item["runId"],
                "passageId": item["passageId"],
                "page": item["pageNumber"],
                "section": item["section"],
                "snippet": item["text"][:600],
                "score": item["score"],
            }
            for item in outcome["results"]
        ],
    }


class FieldReview(BaseModel):
    status: Literal["approved", "rejected", "edited"]
    value: str | None = Field(default=None, max_length=4000)


@router.get("/files/{file_id}/analyses")
def list_analyses(
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
) -> list[dict[str, object]]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    analyses = list(
        session.scalars(
            select(DocumentAnalysis)
            .where(
                DocumentAnalysis.workspace_id == workspace_id,
                DocumentAnalysis.document_id == file_id,
                DocumentAnalysis.deleted_at.is_(None),
            )
            .order_by(DocumentAnalysis.version_number.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    fields = session.scalars(
        select(DocumentAnalysisField)
        .where(
            DocumentAnalysisField.workspace_id == workspace_id,
            DocumentAnalysisField.analysis_id.in_([row.id for row in analyses]),
            DocumentAnalysisField.deleted_at.is_(None),
        )
        .order_by(DocumentAnalysisField.field_name)
    )
    by_analysis: dict[UUID, list[dict[str, object]]] = defaultdict(list)
    for row in fields:
        by_analysis[row.analysis_id].append(_review_response(row))
    return [
        {
            "id": row.id,
            "runId": row.run_id,
            "version": row.version_number,
            "status": row.status,
            "model": row.model,
            "provider": row.provider,
            "current": row.is_current,
            "fields": by_analysis[row.id],
        }
        for row in analyses
    ]


def _review_response(field: DocumentAnalysisField) -> dict[str, object]:
    return {
        "id": field.id,
        "field": field.field_name,
        "value": field.value,
        "machineValue": field.machine_value,
        "page": field.source_page,
        "passageId": field.source_passage_id,
        "source": field.source_text,
        "method": field.method,
        "status": field.status,
        "confidence": field.confidence,
    }


@router.patch("/files/{file_id}/analyses/{analysis_id}/fields/{field_id}")
def review_analysis_field(
    file_id: UUID,
    analysis_id: UUID,
    field_id: UUID,
    review: FieldReview,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    if session.scalar(_document(workspace_id, file_id)) is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    field = session.scalar(
        select(DocumentAnalysisField)
        .join(
            DocumentAnalysis,
            DocumentAnalysis.id == DocumentAnalysisField.analysis_id,
        )
        .where(
            DocumentAnalysisField.workspace_id == workspace_id,
            DocumentAnalysisField.id == field_id,
            DocumentAnalysisField.analysis_id == analysis_id,
            DocumentAnalysisField.deleted_at.is_(None),
            DocumentAnalysis.workspace_id == workspace_id,
            DocumentAnalysis.document_id == file_id,
            DocumentAnalysis.deleted_at.is_(None),
        )
        .with_for_update(of=DocumentAnalysisField)
    )
    if field is None:
        raise AppError(ErrorCode.NOT_FOUND, "Analysis field not found.")
    if review.status == "edited":
        if not review.value or not review.value.strip():
            raise AppError(ErrorCode.VALIDATION_ERROR, "An edited value is required.")
        field.value = review.value.strip()
    field.status = review.status
    field.updated_by = principal.user_id
    field.version += 1
    session.commit()
    return _review_response(field)


class DatasetInput(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=4000)
    source: str = Field(default="", max_length=200)
    project_id: UUID | None = None
    experiment_id: UUID | None = None


class VersionInput(BaseModel):
    file_id: UUID


def _dataset(
    session: Session,
    workspace_id: UUID,
    dataset_id: UUID,
    *,
    lock: bool = False,
) -> Dataset:
    stmt = select(Dataset).where(
        Dataset.workspace_id == workspace_id, Dataset.id == dataset_id, Dataset.deleted_at.is_(None)
    )
    row = session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Dataset not found.")
    return row


def _dataset_output(row: Dataset) -> dict[str, object]:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "source": row.source,
        "format": row.format,
        "projectId": row.project_id,
        "experimentId": row.experiment_id,
        "currentVersion": row.current_version,
        "createdAt": row.created_at,
    }


def _apply_dataset_input(
    session: Session,
    row: Dataset,
    payload: DatasetInput,
    workspace_id: UUID,
) -> None:
    name = payload.name.strip()
    if not name:
        raise AppError(ErrorCode.VALIDATION_ERROR, "A dataset name is required.")
    if (
        payload.project_id is not None
        and session.scalar(
            select(Project.id).where(
                Project.workspace_id == workspace_id,
                Project.id == payload.project_id,
                Project.deleted_at.is_(None),
            )
        )
        is None
    ):
        raise AppError(ErrorCode.NOT_FOUND, "Project not found.")
    if payload.experiment_id is not None:
        experiment = session.scalar(
            select(Experiment).where(
                Experiment.workspace_id == workspace_id,
                Experiment.id == payload.experiment_id,
                Experiment.deleted_at.is_(None),
            )
        )
        if experiment is None or (
            payload.project_id is not None and experiment.project_id != payload.project_id
        ):
            raise AppError(ErrorCode.NOT_FOUND, "Experiment not found in the selected project.")
    row.name, row.description, row.source = name, payload.description, payload.source
    row.project_id, row.experiment_id = payload.project_id, payload.experiment_id


@router.post("/datasets", status_code=201)
def create_dataset(
    payload: DatasetInput,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    row = Dataset(
        workspace_id=workspace_id, created_by=principal.user_id, updated_by=principal.user_id
    )
    _apply_dataset_input(session, row, payload, workspace_id)
    session.add(row)
    session.commit()
    return _dataset_output(row)


@router.put("/datasets/{dataset_id}")
def edit_dataset(
    dataset_id: UUID,
    payload: DatasetInput,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    row = _dataset(session, workspace_id, dataset_id, lock=True)
    _apply_dataset_input(session, row, payload, workspace_id)
    row.updated_by = principal.user_id
    row.version += 1
    session.commit()
    return _dataset_output(row)


def _version_output(row: DatasetVersion) -> dict[str, object]:
    return {
        "id": row.id,
        "version": row.version_number,
        "fileId": row.file_id,
        "filename": row.original_filename,
        "source": row.source,
        "format": row.format,
        "size": row.size,
        "sha256": row.checksum_sha256,
        "createdAt": row.created_at,
        "schema": row.schema_overview,
        "stats": row.stats,
        "preview": row.preview,
    }


@router.post("/datasets/{dataset_id}/versions", status_code=201)
def add_dataset_version(
    request: Request,
    dataset_id: UUID,
    payload: VersionInput,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    provider: StorageProvider = Depends(get_storage_provider),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    row = _dataset(session, workspace_id, dataset_id, lock=True)
    document = session.scalar(_document(workspace_id, payload.file_id).with_for_update())
    if document is None or not document.has_content or not document.checksum_sha256:
        raise AppError(ErrorCode.NOT_FOUND, "Stored dataset source file not found.")
    existing = session.scalar(
        select(DatasetVersion).where(
            DatasetVersion.workspace_id == workspace_id,
            DatasetVersion.file_id == document.id,
        )
    )
    if existing is not None:
        if existing.dataset_id == dataset_id and existing.deleted_at is None:
            return _version_output(existing)
        raise AppError(
            ErrorCode.CONFLICT, "This stored file is already linked to a dataset version."
        )
    extension = document.name.rpartition(".")[2].lower()
    if extension not in {"csv", "txt", "json"}:
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Dataset versions support CSV, TXT and JSON."
        )
    settings: Settings = request.app.state.settings
    schema, stats, preview = summarize_dataset(document, extension, settings, provider)
    row.current_version += 1
    row.format = extension
    row.updated_by = principal.user_id
    row.version += 1
    version = DatasetVersion(
        workspace_id=workspace_id,
        dataset_id=row.id,
        file_id=document.id,
        version_number=row.current_version,
        format=extension,
        original_filename=document.name,
        source=row.source,
        size=document.size,
        checksum_sha256=document.checksum_sha256,
        schema_overview=schema,
        stats=stats,
        preview=preview,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(version)
    session.commit()
    return _version_output(version)


@router.get("/datasets/{dataset_id}/versions")
def list_dataset_versions(
    dataset_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> list[dict[str, object]]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    _dataset(session, workspace_id, dataset_id)
    versions = session.scalars(
        select(DatasetVersion)
        .where(
            DatasetVersion.workspace_id == workspace_id,
            DatasetVersion.dataset_id == dataset_id,
            DatasetVersion.deleted_at.is_(None),
        )
        .order_by(DatasetVersion.version_number.desc())
        .offset(offset)
        .limit(limit)
    )
    return [_version_output(row) for row in versions]


def _job_response(job: ProcessingJob) -> dict[str, object]:
    return {
        "id": job.id,
        "documentId": job.document_id,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "attempts": job.attempts,
        "maxAttempts": job.max_attempts,
        "errorCode": job.error_code,
        "errorMessage": job.error_message,
        "result": job.result,
    }


@router.post("/files/{file_id}/jobs", status_code=202)
def queue_document(
    request: Request,
    file_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    key: str | None = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=200),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    settings: Settings = request.app.state.settings
    if not settings.processing_enabled:
        raise AppError(ErrorCode.UNAVAILABLE, "Document processing is disabled.")
    document = session.scalar(_document(workspace_id, file_id).with_for_update())
    if document is None:
        raise AppError(ErrorCode.NOT_FOUND, "File not found.")
    if not document.has_content:
        raise AppError(ErrorCode.CONFLICT, "This file has no stored binary.")
    job = enqueue_processing(session, document, settings, principal.user_id, key)
    session.commit()
    return _job_response(job)


@router.get("/jobs")
def list_processing_jobs(
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> list[dict[str, object]]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    jobs = session.scalars(
        select(ProcessingJob)
        .join(
            ResearchFile,
            ResearchFile.id == ProcessingJob.document_id,
        )
        .where(
            ProcessingJob.workspace_id == workspace_id,
            ProcessingJob.deleted_at.is_(None),
            ResearchFile.workspace_id == workspace_id,
            ResearchFile.deleted_at.is_(None),
        )
        .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [_job_response(job) for job in jobs]


@router.post("/jobs/{job_id}/cancel")
def cancel_processing_job(
    job_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.FILE_UPLOAD)
    job = session.scalar(
        select(ProcessingJob)
        .where(
            ProcessingJob.workspace_id == workspace_id,
            ProcessingJob.id == job_id,
            ProcessingJob.deleted_at.is_(None),
        )
        .with_for_update(skip_locked=True)
    )
    if job is None:
        raise AppError(ErrorCode.NOT_FOUND, "Processing job is missing or busy.")
    if job.status != "queued":
        raise AppError(ErrorCode.CONFLICT, "Only queued processing jobs can be cancelled.")
    job.status, job.stage = "cancelled", "cancelled"
    job.updated_by = principal.user_id
    session.commit()
    return _job_response(job)


@router.get("/hybrid-search")
def search_hybrid(
    request: Request,
    q: str = Query(min_length=1, max_length=300),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    limit: int = Query(25, ge=1, le=50),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    keyword = _rankable_items(
        search_documents(
            q=q,
            workspace_id=workspace_id,
            principal=principal,
            session=session,
            document_type=None,
            status=None,
            offset=0,
            limit=100,
        )["items"]
    )
    semantic = search_semantic(
        request=request,
        q=q,
        workspace_id=workspace_id,
        principal=principal,
        session=session,
        limit=100,
    )
    results: dict[str, dict[str, object]] = {}
    scores: dict[str, float] = defaultdict(float)
    for group in (keyword, _rankable_items(semantic["items"])):
        for rank, item in enumerate(group, 1):
            identifier = str(item["passageId"])
            results.setdefault(identifier, item)
            scores[identifier] += 1 / (60 + rank)
    best = sorted(scores, key=lambda identifier: (-scores[identifier], identifier))[:limit]
    return {
        "items": [{**results[identifier], "score": scores[identifier]} for identifier in best],
        "semanticStatus": semantic["status"],
    }


def _rankable_items(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict) and "passageId" in item]


@router.get("/datasets/{dataset_id}/compare")
def compare_dataset_versions(
    dataset_id: UUID,
    left: int = Query(ge=1),
    right: int = Query(ge=1),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)
    _dataset(session, workspace_id, dataset_id)
    versions = {
        row.version_number: row
        for row in session.scalars(
            select(DatasetVersion).where(
                DatasetVersion.workspace_id == workspace_id,
                DatasetVersion.dataset_id == dataset_id,
                DatasetVersion.version_number.in_((left, right)),
                DatasetVersion.deleted_at.is_(None),
            )
        )
    }
    if left not in versions or right not in versions:
        raise AppError(ErrorCode.NOT_FOUND, "One or both dataset versions were not found.")
    previous, next_version = versions[left], versions[right]
    return {
        "left": _version_output(previous),
        "right": _version_output(next_version),
        "checksumChanged": previous.checksum_sha256 != next_version.checksum_sha256,
        "schemaChanged": previous.schema_overview != next_version.schema_overview,
        "statsChanged": previous.stats != next_version.stats,
        "sizeDelta": next_version.size - previous.size,
    }
