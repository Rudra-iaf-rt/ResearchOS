"""PostgreSQL document-processing queue and crash recovery."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.session import WORKSPACE_SETTING, SessionFactory
from app.intelligence.processing import process_document
from app.models.identity import Workspace
from app.models.intelligence import ProcessingJob
from app.models.knowledge import ResearchFile
from app.storage.base import StorageProvider

logger = logging.getLogger(__name__)


def enqueue_processing(
    session: Session,
    file: ResearchFile,
    settings: Settings,
    actor_id: UUID,
    key: str | None = None,
) -> ProcessingJob:
    """Reuse queued work and replay explicit idempotency keys under a file lock."""
    condition: ColumnElement[bool] = ProcessingJob.status.in_(("queued", "running"))
    if key is not None:
        condition = condition | (ProcessingJob.idempotency_key == key)
    existing = session.scalar(
        select(ProcessingJob)
        .where(
            ProcessingJob.workspace_id == file.workspace_id,
            ProcessingJob.document_id == file.id,
            ProcessingJob.deleted_at.is_(None),
            condition,
        )
        .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .limit(1)
    )
    if existing is not None:
        if key is not None and existing.idempotency_key != key:
            raise AppError(
                ErrorCode.CONFLICT, "This document already has an active processing job."
            )
        return existing
    job = ProcessingJob(
        workspace_id=file.workspace_id,
        document_id=file.id,
        requested_by=actor_id,
        created_by=actor_id,
        updated_by=actor_id,
        idempotency_key=key,
        max_attempts=settings.processing_max_attempts,
    )
    session.add(job)
    session.flush()
    return job


def _scope(session: Session, workspace_id: UUID) -> None:
    session.execute(
        text("SELECT set_config(:name, :workspace, true)"),
        {"name": WORKSPACE_SETTING, "workspace": str(workspace_id)},
    )


def _claim(
    factory: SessionFactory,
    workspace_id: UUID,
    settings: Settings,
    owner: str,
) -> UUID | None:
    now = datetime.now(UTC)
    with factory.begin() as session:
        _scope(session, workspace_id)
        job = session.scalar(
            select(ProcessingJob)
            .where(
                ProcessingJob.workspace_id == workspace_id,
                ProcessingJob.deleted_at.is_(None),
                or_(
                    and_(ProcessingJob.status == "queued", ProcessingJob.available_at <= now),
                    and_(ProcessingJob.status == "running", ProcessingJob.lease_expires_at <= now),
                ),
            )
            .order_by(ProcessingJob.available_at, ProcessingJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        if job.attempts >= job.max_attempts:
            job.status, job.stage = "failed", "failed"
            job.error_code = "ATTEMPTS_EXHAUSTED"
            job.finished_at = now
            return None
        job.attempts += 1
        job.status, job.stage, job.progress = "running", "extracting", 10
        job.lease_owner = owner
        job.lease_expires_at = now + timedelta(seconds=settings.processing_lease_seconds)
        job.started_at = job.started_at or now
        return job.id


def process_workspace_job(
    factory: SessionFactory,
    workspace_id: UUID,
    settings: Settings,
    provider: StorageProvider,
    owner: str,
) -> bool:
    job_id = _claim(factory, workspace_id, settings, owner)
    if job_id is None:
        return False
    with factory.begin() as session:
        _scope(session, workspace_id)
        job = session.scalar(
            select(ProcessingJob)
            .where(
                ProcessingJob.workspace_id == workspace_id,
                ProcessingJob.id == job_id,
                ProcessingJob.status == "running",
                ProcessingJob.lease_owner == owner,
            )
            .with_for_update()
        )
        if job is None:
            return True
        file = session.scalar(
            select(ResearchFile)
            .where(
                ResearchFile.workspace_id == workspace_id,
                ResearchFile.id == job.document_id,
                ResearchFile.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if file is None or job.requested_by is None or not file.has_content:
            job.status = "cancelled"
            job.stage = "cancelled"
        else:
            run = process_document(session, file, settings, provider, job.requested_by)
            run.job_id = job.id
            job.status = "failed" if run.status == "failed" else "succeeded"
            job.stage = run.status
            job.error_code, job.error_message = run.error_code, run.error_message
            job.result = {"runId": str(run.id), "status": run.status}
        now = datetime.now(UTC)
        if job.error_code == "STORAGE_UNAVAILABLE" and job.attempts < job.max_attempts:
            job.status, job.stage, job.progress = "queued", "queued", 0
            job.available_at = now + timedelta(seconds=min(60, 2 ** min(job.attempts, 6)))
        else:
            job.progress = 100
            job.finished_at = now
        job.lease_owner = None
        job.lease_expires_at = None
    return True


def _sweep(
    factory: SessionFactory, settings: Settings, provider: StorageProvider, owner: str
) -> None:
    with factory() as session:
        workspaces = list(session.scalars(select(Workspace.id).order_by(Workspace.id)))
    for workspace_id in workspaces:
        for _ in range(settings.processing_worker_batch_size):
            try:
                if not process_workspace_job(factory, workspace_id, settings, provider, owner):
                    break
            except Exception:
                logger.error(
                    "Document job failed unexpectedly and may be reclaimed after lease expiry"
                )
                break


async def run_processing_worker(
    factory: SessionFactory,
    settings: Settings,
    provider: StorageProvider,
    stop: asyncio.Event,
) -> None:
    owner = f"{settings.processing_worker_id[:80]}-{uuid4().hex}"
    while not stop.is_set():
        try:
            await asyncio.to_thread(_sweep, factory, settings, provider, owner)
        except Exception:
            logger.error("Document worker sweep failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.processing_worker_interval_seconds)
        except TimeoutError:
            continue
