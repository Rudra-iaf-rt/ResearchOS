"""Persist source-linked processing results against the existing file record."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.documents.service import open_document_stream
from app.intelligence.analysis import analyze_run
from app.intelligence.embeddings import embed_run
from app.intelligence.extract_worker import extract_isolated
from app.intelligence.extraction import ExtractionError
from app.intelligence.indexing import index_passages
from app.intelligence.metadata import persist_extracted_metadata
from app.models.intelligence import DocumentPage, DocumentProcessingRun
from app.models.knowledge import ResearchFile
from app.storage.base import StorageError, StorageProvider, StorageUnavailableError


def process_document(
    session: Session,
    document: ResearchFile,
    settings: Settings,
    provider: StorageProvider,
    actor_id: UUID,
) -> DocumentProcessingRun:
    """Run a new version under the caller's lock on the file row."""
    workspace_id = document.workspace_id
    latest = session.scalar(
        select(func.max(DocumentProcessingRun.version_number)).where(
            DocumentProcessingRun.workspace_id == workspace_id,
            DocumentProcessingRun.document_id == document.id,
        )
    )
    run = DocumentProcessingRun(
        workspace_id=workspace_id,
        document_id=document.id,
        version_number=(latest or 0) + 1,
        source_checksum=document.checksum_sha256,
        status="extracting",
        extraction_status="running",
        started_at=datetime.now(UTC),
        created_by=actor_id,
        updated_by=actor_id,
    )
    session.add(run)
    session.flush()
    try:
        with TemporaryDirectory(prefix="researchos-extract-") as directory:
            source = Path(directory) / "source"
            digest = hashlib.sha256()
            count = 0
            with source.open("wb") as output:
                for chunk in open_document_stream(
                    provider, document, chunk_size=settings.document_upload_chunk_bytes
                ):
                    count += len(chunk)
                    if count > document.size or count > settings.document_max_upload_bytes:
                        raise ExtractionError("Stored document exceeds the processing size limit.")
                    digest.update(chunk)
                    output.write(chunk)
            if count != document.size or digest.hexdigest() != document.checksum_sha256:
                raise ExtractionError("Stored binary failed checksum verification.")
            extracted = extract_isolated(source, Path(document.name).suffix, settings)
    except (AppError, StorageError, OSError, ExtractionError) as exc:
        run.status = run.extraction_status = "failed"
        transient = isinstance(exc, StorageUnavailableError) or (
            isinstance(exc, AppError) and exc.code == ErrorCode.UNAVAILABLE
        )
        run.error_code = "STORAGE_UNAVAILABLE" if transient else "EXTRACTION_FAILED"
        run.error_message = (
            str(exc) if isinstance(exc, ExtractionError) else "Stored document could not be read."
        )
        run.completed_at = datetime.now(UTC)
        return run

    run.extraction_status = "succeeded"
    run.extraction_method = extracted.extraction_method
    run.ocr_used = extracted.ocr_used
    run.ocr_provider = extracted.ocr_provider
    run.ocr_failures = list(extracted.ocr_failures)
    run.page_count = extracted.page_count
    for page in extracted.pages:
        session.add(
            DocumentPage(
                workspace_id=workspace_id,
                document_id=document.id,
                run_id=run.id,
                page_number=page.page_number,
                text=page.text,
                native_text=page.native_text,
                ocr_text=page.ocr_text,
                width=page.width,
                height=page.height,
                blocks=list(page.blocks),
                headings=list(page.headings),
                paragraphs=list(page.paragraphs),
                reading_order=list(page.reading_order),
                is_scanned=page.is_scanned,
                ocr_used=page.ocr_used,
                ocr_confidence=page.ocr_confidence,
                ocr_error=page.ocr_error,
                extraction_method=page.extraction_method,
                char_count=len(page.text),
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    session.flush()
    persist_extracted_metadata(
        session,
        workspace_id=workspace_id,
        document=document,
        run=run,
        extracted=extracted,
        settings=settings,
        actor_id=actor_id,
    )
    run.metadata_status = "succeeded"
    passages = index_passages(
        session,
        workspace_id=workspace_id,
        document=document,
        run=run,
        settings=settings,
        actor_id=actor_id,
    )
    run.indexing_status = "succeeded"
    embedding = embed_run(
        session,
        workspace_id=workspace_id,
        document=document,
        run=run,
        settings=settings,
        actor_id=actor_id,
    )
    run.embedding_status = embedding["status"]
    if embedding["status"] in {"failed", "unavailable"}:
        run.stage_errors = {"embedding": embedding.get("code") or "EMBEDDING_UNAVAILABLE"}
    run.analysis_status = analyze_run(session, document, run, passages, settings, actor_id)
    if run.analysis_status == "failed":
        run.stage_errors = {**run.stage_errors, "analysis": "ANALYSIS_UNAVAILABLE"}
    previous = session.scalar(
        select(DocumentProcessingRun).where(
            DocumentProcessingRun.workspace_id == workspace_id,
            DocumentProcessingRun.document_id == document.id,
            DocumentProcessingRun.is_current.is_(True),
        )
    )
    if previous is not None:
        previous.is_current = False
        session.flush()
    run.is_current = True
    run.status = (
        "partially_completed" if extracted.ocr_failures or run.stage_errors else "completed"
    )
    run.completed_at = datetime.now(UTC)
    return run
