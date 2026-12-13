"""Cursor-based server-to-client change feed (Phase 8.1 WP-5).

The cutover mirror stays the read source, but a client can now request the
server changes that happened after a durable checkpoint. The feed is built from
the append-only ``audit_events`` ledger, which is written in the same
transaction as every covered domain write. Each page returns the current
authoritative representation of every touched row, so a client never replays a
pair of before/after snapshots.

Contract:

- ``GET /workspaces/{workspaceId}/sync`` with an optional opaque ``cursor`` and
  ``limit``. The response carries ``changes``, the next ``cursor``, and
  ``hasMore``. A client persists the cursor only after applying the page.
- ``GET /workspaces/{workspaceId}/sync/snapshot`` is the explicit resync path.
  It returns every live row for the syncable collections plus a cursor captured
  before the read; later writes replay through the normal change feed.
- An unreadable or stale cursor fails with ``400 INVALID_CURSOR``. The client
  must call the snapshot route instead of guessing a new position.

Only the 20 writable cutover collections are exposed. Collaboration, versions,
citations, data jobs, integrations, analytics, and settings remain local-only
(see ``PHASE_8_1_WP5_REPORT.md`` and ``src/services/cutover/coverage.ts``).
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select, text, tuple_
from sqlalchemy.orm import Session

from app.api.resources import RESOURCE_SPECS, ResourceSpec
from app.core.errors import AppError, ErrorCode, FieldError
from app.core.metrics import ACTIVE_METRICS
from app.db.session import get_session
from app.identity.tenancy import require_workspace
from app.models.audit import AuditEvent

CURSOR_VERSION = 2
DEFAULT_SYNC_LIMIT = 200
MAX_SYNC_LIMIT = 500
_NIL_UUID = UUID(int=0)
_CHANGE_VERBS = frozenset({"create", "update", "delete"})

# Exactly the writable cutover matrix. Trash is read-only and is not synced:
# the server derives a trash row from a soft delete, which arrives as a delete
# change in the owning collection.
SYNC_PATHS = frozenset(
    {
        "projects",
        "folders",
        "milestones",
        "tasks",
        "notebooks",
        "notebook-entries",
        "papers",
        "files",
        "hypotheses",
        "experiments",
        "experiment-runs",
        "evidence",
        "decisions",
        "snapshots",
        "graph-nodes",
        "graph-edges",
        "research-log",
        "activity",
        "notifications",
        "templates",
    }
)

SYNC_SPECS: tuple[ResourceSpec, ...] = tuple(
    spec for spec in RESOURCE_SPECS if spec.path in SYNC_PATHS
)
SYNC_SPECS_BY_AUDIT_TYPE: dict[str, ResourceSpec] = {spec.audit_type: spec for spec in SYNC_SPECS}

# Parent-first create/upsert order, mirrored from
# ``src/services/cutover/scope.ts``. Deletes are applied in reverse.
SYNC_ORDER: dict[str, int] = {
    "projects": 10,
    "folders": 20,
    "milestones": 30,
    "tasks": 40,
    "notebooks": 50,
    "notebook-entries": 60,
    "papers": 70,
    "files": 80,
    "hypotheses": 90,
    "experiments": 100,
    "experiment-runs": 110,
    "evidence": 120,
    "decisions": 130,
    "snapshots": 140,
    "graph-nodes": 150,
    "graph-edges": 160,
    "research-log": 170,
    "activity": 180,
    "notifications": 190,
    "templates": 200,
}


class SyncChange(BaseModel):
    """One row that changed since the caller's checkpoint."""

    collection: str
    id: UUID
    operation: Literal["upsert", "delete"]
    version: int
    record: dict[str, Any] | None = None


class SyncPage(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    changes: list[SyncChange]
    cursor: str
    has_more: bool = Field(serialization_alias="hasMore")


class SyncSnapshot(BaseModel):
    """Full resync payload plus the cursor the snapshot was captured at."""

    collections: dict[str, list[dict[str, Any]]]
    cursor: str


def _invalid_cursor(
    detail: str = "The sync cursor is invalid. Resync from a snapshot.",
) -> AppError:
    return AppError(
        ErrorCode.BAD_REQUEST,
        detail,
        errors=[
            FieldError(
                field="cursor",
                code="INVALID_CURSOR",
                message="Resync with GET /sync/snapshot and store its cursor.",
            )
        ],
    )


def encode_cursor(workspace_id: UUID, transaction_id: int, event_id: UUID) -> str:
    """Encode a position bound to one workspace and cursor format."""
    payload = [CURSOR_VERSION, str(workspace_id), transaction_id, str(event_id)]
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(raw: str, workspace_id: UUID) -> tuple[int, UUID]:
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        if not isinstance(payload, list) or len(payload) != 4:
            raise ValueError
        version, workspace, transaction_id, event_id = payload
        if (
            version != CURSOR_VERSION
            or workspace != str(workspace_id)
            or type(transaction_id) is not int
            or not 0 <= transaction_id < 2**63
        ):
            raise ValueError
        return transaction_id, UUID(event_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise _invalid_cursor() from exc


def _sync_frontier(session: Session) -> int:
    # Rows and events are read from the same MVCC snapshot. No transaction ID
    # below xmin can become visible later, even if commits occur out of order.
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    value = session.execute(
        text("SELECT pg_snapshot_xmin(pg_current_snapshot())::text::bigint")
    ).scalar_one()
    return int(value)


def _event_position(event: AuditEvent) -> tuple[int, UUID]:
    assert event.sync_transaction_id is not None
    return event.sync_transaction_id, event.id


def _page_events(
    session: Session,
    workspace_id: UUID,
    cursor: tuple[int, UUID],
    frontier: int,
    limit: int,
) -> tuple[list[AuditEvent], bool]:
    position = tuple_(AuditEvent.sync_transaction_id, AuditEvent.id)
    statement = (
        select(AuditEvent)
        .where(
            AuditEvent.workspace_id == workspace_id,
            AuditEvent.sync_transaction_id < frontier,
            position > cursor,
        )
        .order_by(AuditEvent.sync_transaction_id, AuditEvent.id)
        .limit(limit + 1)
    )
    events = list(session.execute(statement).scalars().all())
    return events[:limit], len(events) > limit


def _observe_sync_lag(
    session: Session,
    workspace_id: UUID,
    position: tuple[int, UUID],
    events: list[AuditEvent],
) -> None:
    metrics = ACTIVE_METRICS.get()
    if metrics is None:
        return
    timestamp: datetime | None
    if events:
        timestamp = events[0].occurred_at
    else:
        # Include the next committed event held behind the safe frontier.
        timestamp = session.scalar(
            select(AuditEvent.occurred_at)
            .where(
                AuditEvent.workspace_id == workspace_id,
                tuple_(AuditEvent.sync_transaction_id, AuditEvent.id) > position,
            )
            .order_by(AuditEvent.sync_transaction_id, AuditEvent.id)
            .limit(1)
        )
    age = (datetime.now(UTC) - timestamp).total_seconds() if timestamp else 0.0
    metrics.observe_sync(max(0.0, age))


def _latest_change_events(events: list[AuditEvent]) -> dict[tuple[str, UUID], AuditEvent]:
    """Keep only the newest audit event per row within one page."""
    latest: dict[tuple[str, UUID], AuditEvent] = {}
    for event in events:
        spec = SYNC_SPECS_BY_AUDIT_TYPE.get(event.target_type)
        if spec is None:
            continue
        verb = event.action.rsplit(".", 1)[-1]
        if verb not in _CHANGE_VERBS:
            continue
        latest[(spec.path, event.target_id)] = event
    return latest


def _load_row(
    session: Session,
    spec: ResourceSpec,
    workspace_id: UUID,
    record_id: UUID,
) -> Any | None:
    statement = select(spec.model).where(spec.model.id == record_id)
    if spec.include_global:
        statement = statement.where(
            or_(spec.model.workspace_id == workspace_id, spec.model.workspace_id.is_(None))
        )
    else:
        statement = statement.where(spec.model.workspace_id == workspace_id)
    return session.execute(statement).scalar_one_or_none()


def _serialize(spec: ResourceSpec, row: Any) -> dict[str, Any]:
    payload: dict[str, Any] = spec.response_model.model_validate(row).model_dump(
        by_alias=True, mode="json"
    )
    return payload


def _change_for_event(
    session: Session,
    workspace_id: UUID,
    spec: ResourceSpec,
    event: AuditEvent,
) -> SyncChange:
    row = _load_row(session, spec, workspace_id, event.target_id)
    deleted = row is None or (
        getattr(row, "deleted_at", None) is not None if hasattr(row, "deleted_at") else False
    )
    if deleted:
        version = int(getattr(row, "version", 1)) if row is not None else 1
        return SyncChange(
            collection=spec.path,
            id=event.target_id,
            operation="delete",
            version=version,
        )

    if spec.hydrate is not None:
        spec.hydrate(session, [row])
    record = _serialize(spec, row)
    return SyncChange(
        collection=spec.path,
        id=event.target_id,
        operation="upsert",
        version=int(getattr(row, "version", 1)),
        record=record,
    )


def _ordered_changes(changes: list[SyncChange]) -> list[SyncChange]:
    upserts = [change for change in changes if change.operation == "upsert"]
    deletes = [change for change in changes if change.operation == "delete"]
    upserts.sort(key=lambda change: SYNC_ORDER.get(change.collection, 0))
    deletes.sort(key=lambda change: -SYNC_ORDER.get(change.collection, 0))
    return [*upserts, *deletes]


def _snapshot_rows(
    session: Session,
    workspace_id: UUID,
    spec: ResourceSpec,
) -> list[dict[str, Any]]:
    statement = select(spec.model).where(spec.model.workspace_id == workspace_id)
    if spec.soft_delete:
        statement = statement.where(spec.model.deleted_at.is_(None))
    if spec.path == "templates":
        statement = statement.where(spec.model.is_system.is_(False))
    rows = list(session.execute(statement).scalars().all())
    if spec.hydrate is not None:
        spec.hydrate(session, rows)
    return [_serialize(spec, row) for row in rows]


router = APIRouter(prefix="/workspaces/{workspace_id}/sync", tags=["Sync"])


@router.get(
    "",
    response_model=SyncPage,
    summary="List workspace changes after a durable cursor",
    description=(
        "Returns the current row for every covered record changed after the cursor. "
        "Persist the returned cursor only after applying the page. An invalid cursor "
        "requires a snapshot resync."
    ),
)
def list_sync_changes(
    cursor: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_SYNC_LIMIT, ge=1, le=MAX_SYNC_LIMIT),
    workspace_id: UUID = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> SyncPage:
    frontier = _sync_frontier(session)
    position = decode_cursor(cursor, workspace_id) if cursor is not None else (0, _NIL_UUID)
    if position[0] >= frontier:
        raise _invalid_cursor()
    events, has_more = _page_events(session, workspace_id, position, frontier, limit)
    _observe_sync_lag(session, workspace_id, position, events)
    if events:
        position = _event_position(events[-1])
    next_cursor = encode_cursor(workspace_id, *position)

    changes = [
        _change_for_event(session, workspace_id, SYNC_SPECS_BY_AUDIT_TYPE[event.target_type], event)
        for event in _latest_change_events(events).values()
    ]
    return SyncPage(
        changes=_ordered_changes(changes),
        cursor=next_cursor,
        has_more=has_more,
    )


@router.get(
    "/snapshot",
    response_model=SyncSnapshot,
    summary="Read a full resync snapshot and its cursor",
    description=(
        "Returns every live row for the writable cutover collections plus a cursor "
        "captured before the read. Apply the snapshot atomically, then continue with "
        "the change feed."
    ),
)
def read_sync_snapshot(
    workspace_id: UUID = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> SyncSnapshot:
    frontier = _sync_frontier(session)
    # The snapshot already includes every committed row below this frontier.
    # Events from transactions at or above it are safe to replay later.
    cursor = encode_cursor(workspace_id, frontier - 1, UUID(int=2**128 - 1))
    collections = {spec.path: _snapshot_rows(session, workspace_id, spec) for spec in SYNC_SPECS}
    return SyncSnapshot(collections=collections, cursor=cursor)


__all__ = [
    "DEFAULT_SYNC_LIMIT",
    "MAX_SYNC_LIMIT",
    "SYNC_PATHS",
    "SYNC_SPECS",
    "SyncChange",
    "SyncPage",
    "SyncSnapshot",
    "decode_cursor",
    "encode_cursor",
    "router",
]
