"""Background job loop for outbox dispatch and retention.

The loop is opt-in through ``RESEARCHOS_BACKGROUND_JOBS_ENABLED``. It runs in a
worker thread so synchronous SQLAlchemy calls never block the event loop, and
each job uses its own session and commits independently.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.core.metrics import ACTIVE_METRICS, OperationsMetrics, increment
from app.db.session import SessionFactory
from app.jobs.outbox import DispatchResult, Handler, dispatch_pending
from app.jobs.retention import (
    PurgeResult,
    run_retention_for_all_workspaces,
)
from app.models.identity import Workspace

logger = logging.getLogger("researchos.jobs")

# Producers register topic handlers as later work packages land. An empty
# registry is safe: messages without a handler retry and eventually go dead,
# which is visible in the table rather than silently dropped.
DEFAULT_HANDLERS: dict[str, Handler] = {}


@dataclass(frozen=True, slots=True)
class JobRunResult:
    outbox: DispatchResult
    retention: dict[UUID, list[PurgeResult]]


def run_jobs_once(
    session_factory: SessionFactory,
    handlers: Mapping[str, Handler] | None = None,
    *,
    now: datetime | None = None,
) -> JobRunResult:
    """Run one outbox dispatch and one retention pass."""
    with session_factory() as session:
        registered_handlers = handlers or DEFAULT_HANDLERS
        totals = DispatchResult()
        workspace_ids = list(session.execute(select(Workspace.id)).scalars())
        for workspace_id in workspace_ids:
            result = dispatch_pending(
                session,
                registered_handlers,
                workspace_id=workspace_id,
                now=now,
            )
            totals = DispatchResult(
                delivered=totals.delivered + result.delivered,
                retried=totals.retried + result.retried,
                dead=totals.dead + result.dead,
            )
        retention = run_retention_for_all_workspaces(session, now=now)
    return JobRunResult(outbox=totals, retention=retention)


async def run_periodic(
    session_factory: SessionFactory,
    interval_seconds: int,
    stop: asyncio.Event,
    handlers: Mapping[str, Handler] | None = None,
    *,
    metrics: OperationsMetrics | None = None,
) -> None:
    """Run :func:`run_jobs_once` until ``stop`` is set."""
    while not stop.is_set():
        token = ACTIVE_METRICS.set(metrics)
        try:
            result = await asyncio.to_thread(run_jobs_once, session_factory, handlers)
            for workspace_id, categories in result.retention.items():
                for category in categories:
                    if category.error:
                        increment("retention_failures")
                        logger.error(
                            "retention_purge_failed",
                            extra={"workspaceId": str(workspace_id), "category": category.category},
                        )
        except Exception:  # noqa: BLE001 - a failed tick must not kill the loop
            increment("failed_job_attempts")
            logger.exception("background_job_tick_failed")
        finally:
            ACTIVE_METRICS.reset(token)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue


__all__ = ["DEFAULT_HANDLERS", "JobRunResult", "run_jobs_once", "run_periodic"]
