"""WP-8 core collection registry.

The backup/export/restore services operate on a deliberately small, explicit
set of workspace-owned collections. Identity, credentials, integration
secrets, and job/audit bookkeeping are excluded on purpose:

* identity (users, workspaces, memberships, invitations) is provisioned by the
  identity system, not restored from a file;
* secrets and integrations belong to WP-9 and must never be written to a
  portable artifact;
* import/export/backup rows, idempotency keys, audit events, and outbox
  messages are server bookkeeping and are not user content.

Rows are serialized with their database column names (snake_case). The wire
collection names stay camelCase to match the frontend type names.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import is_sensitive_key
from app.models.activity import ActivityEvent, Notification, ResearchLogEntry
from app.models.collaboration import (
    Comment,
    ReviewRequest,
    Share,
    ShareInvitation,
    ShareLink,
)
from app.models.graph import GraphEdge, GraphNode
from app.models.identity import Workspace
from app.models.knowledge import (
    Citation,
    Folder,
    Notebook,
    NotebookEntry,
    Paper,
    ResearchFile,
)
from app.models.projects import Milestone, Project, Task
from app.models.reasoning import (
    ArtifactVersion,
    Experiment,
    ExperimentRun,
    Hypothesis,
    HypothesisEvidence,
    ResearchDecision,
    ResearchSnapshot,
)
from app.models.templates import Template
from app.models.trash import TrashItem

BACKUP_SCHEMA_VERSION = 8
BACKUP_KIND = "researchos.backup"
PARTIAL_EXPORT_KIND = "researchos.export"
BACKUP_FORMAT = "researchos.backup.v1"
EXPORT_FORMATS = ("json", "csv", "bibtex", "markdown")
EXPORT_SCOPES = (
    "workspace",
    "project",
    "notebook",
    "library",
    "experiments",
    "hypotheses",
    "decisions",
    "snapshots",
    "comments",
    "files",
    "activity",
)


@dataclass(frozen=True, slots=True)
class Reference:
    """A foreign key from one restored collection to another."""

    field: str
    target: str
    required: bool = False


@dataclass(frozen=True, slots=True)
class CollectionSpec:
    """One supported collection and how to order/validate it."""

    name: str
    model: Any
    order: int
    project_field: str | None = None
    references: tuple[Reference, ...] = ()
    self_reference: str | None = None
    notes: str = ""


# Insert order is dependency order: every referenced collection appears before
# the row that references it. Delete order is the exact reverse.
CORE_COLLECTIONS: tuple[CollectionSpec, ...] = (
    CollectionSpec("projects", Project, 10, project_field="id"),
    CollectionSpec(
        "milestones",
        Milestone,
        20,
        project_field="project_id",
        references=(Reference("project_id", "projects", True),),
    ),
    CollectionSpec(
        "hypotheses",
        Hypothesis,
        30,
        project_field="project_id",
        references=(Reference("project_id", "projects", True),),
    ),
    CollectionSpec(
        "experiments",
        Experiment,
        40,
        project_field="project_id",
        references=(
            Reference("project_id", "projects", True),
            Reference("hypothesis_id", "hypotheses"),
        ),
    ),
    CollectionSpec(
        "experimentRuns",
        ExperimentRun,
        50,
        project_field="project_id",
        references=(
            Reference("experiment_id", "experiments", True),
            Reference("project_id", "projects", True),
        ),
    ),
    CollectionSpec(
        "snapshots",
        ResearchSnapshot,
        60,
        project_field="project_id",
        references=(Reference("project_id", "projects", True),),
    ),
    CollectionSpec(
        "decisions",
        ResearchDecision,
        65,
        project_field="project_id",
        references=(Reference("project_id", "projects", True),),
    ),
    CollectionSpec(
        "folders",
        Folder,
        70,
        project_field="project_id",
        references=(
            Reference("project_id", "projects"),
            Reference("parent_id", "folders"),
        ),
        self_reference="parent_id",
    ),
    CollectionSpec(
        "papers",
        Paper,
        75,
        project_field="project_id",
        references=(Reference("project_id", "projects"),),
    ),
    CollectionSpec(
        "notebooks",
        Notebook,
        80,
        project_field="project_id",
        references=(Reference("project_id", "projects"),),
    ),
    CollectionSpec(
        "notebookEntries",
        NotebookEntry,
        85,
        references=(Reference("notebook_id", "notebooks", True),),
    ),
    CollectionSpec(
        "files",
        ResearchFile,
        90,
        project_field="project_id",
        references=(
            Reference("project_id", "projects"),
            Reference("folder_id", "folders"),
        ),
    ),
    CollectionSpec(
        "tasks",
        Task,
        95,
        project_field="project_id",
        references=(
            Reference("project_id", "projects"),
            Reference("milestone_id", "milestones"),
            Reference("parent_task_id", "tasks"),
        ),
        self_reference="parent_task_id",
    ),
    CollectionSpec(
        "evidence",
        HypothesisEvidence,
        100,
        project_field="project_id",
        references=(
            Reference("hypothesis_id", "hypotheses", True),
            Reference("project_id", "projects"),
        ),
    ),
    CollectionSpec(
        "graphNodes",
        GraphNode,
        110,
        references=(Reference("parent_id", "graphNodes"),),
        self_reference="parent_id",
    ),
    CollectionSpec(
        "graphEdges",
        GraphEdge,
        120,
        references=(
            Reference("from_node_id", "graphNodes", True),
            Reference("to_node_id", "graphNodes", True),
        ),
    ),
    CollectionSpec(
        "citations",
        Citation,
        130,
        references=(
            Reference("from_paper_id", "papers", True),
            Reference("to_paper_id", "papers", True),
        ),
    ),
    CollectionSpec(
        "comments",
        Comment,
        140,
        references=(Reference("parent_id", "comments"),),
        self_reference="parent_id",
    ),
    CollectionSpec(
        "reviews",
        ReviewRequest,
        150,
        project_field="project_id",
        references=(Reference("project_id", "projects"),),
    ),
    CollectionSpec("shares", Share, 160),
    CollectionSpec("shareLinks", ShareLink, 170),
    CollectionSpec("shareInvitations", ShareInvitation, 180),
    CollectionSpec(
        "researchLog",
        ResearchLogEntry,
        190,
        project_field="project_id",
        references=(Reference("project_id", "projects"),),
    ),
    CollectionSpec(
        "activity",
        ActivityEvent,
        200,
        project_field="project_id",
        references=(
            Reference("project_id", "projects"),
            Reference("research_log_id", "researchLog"),
        ),
    ),
    CollectionSpec("notifications", Notification, 210),
    CollectionSpec(
        "trash",
        TrashItem,
        220,
        project_field="project_id",
        references=(Reference("project_id", "projects"),),
    ),
    CollectionSpec("templates", Template, 230),
    CollectionSpec("versions", ArtifactVersion, 240),
)

COLLECTION_BY_NAME: dict[str, CollectionSpec] = {spec.name: spec for spec in CORE_COLLECTIONS}
CORE_COLLECTION_NAMES: tuple[str, ...] = tuple(spec.name for spec in CORE_COLLECTIONS)

SCOPE_COLLECTIONS: dict[str, tuple[str, ...]] = {
    "workspace": CORE_COLLECTION_NAMES,
    "project": (
        "projects",
        "milestones",
        "hypotheses",
        "experiments",
        "experimentRuns",
        "snapshots",
        "decisions",
        "folders",
        "papers",
        "notebooks",
        "notebookEntries",
        "files",
        "tasks",
        "evidence",
        "graphNodes",
        "graphEdges",
        "citations",
        "comments",
        "reviews",
        "shares",
        "activity",
        "researchLog",
    ),
    "library": ("papers", "citations"),
    "notebook": ("notebooks", "notebookEntries"),
    "experiments": ("experiments", "experimentRuns"),
    "hypotheses": ("hypotheses", "evidence"),
    "decisions": ("decisions",),
    "snapshots": ("snapshots",),
    "comments": ("comments", "reviews"),
    "files": ("files", "folders"),
    "activity": ("activity", "researchLog"),
}

# Documented exclusions. The frontend names are used so a reader can compare
# the two formats; none of these are ever read or written by WP-8.
EXCLUDED_COLLECTIONS: dict[str, str] = {
    "analytics": "derived dashboard series",
    "user": "identity profile",
    "workspace": "identity record; represented in the manifest only",
    "preferences": "per-browser preferences",
    "members": "identity and access control",
    "memberInvitations": "identity and access control",
    "integrations": "WP-9 provider connections",
    "integrationSyncJobs": "WP-9 provider jobs",
    "integrationExternalRecords": "WP-9 provider records",
    "apiKeys": "credentials",
    "webhooks": "credentials and delivery configuration",
    "webhookDeliveries": "server delivery bookkeeping",
    "importJobs": "job bookkeeping",
    "exportJobs": "job bookkeeping",
    "backupManifests": "artifact bookkeeping",
}

SENSITIVE_COLLECTION_FIELDS = frozenset(
    {
        "password",
        "secret",
        "token",
        "apiKey",
        "apiSecret",
        "clientSecret",
        "accessToken",
        "refreshToken",
        "authToken",
        "bearerToken",
        "privateKey",
        "signingKey",
        "webhookSecret",
        "authorization",
    }
)


def _jsonable(value: Any) -> Any:
    """Convert a column value into a deterministic JSON-compatible value."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (UUID, datetime, date)):
        return value.isoformat() if not isinstance(value, UUID) else str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return str(value)


def column_map(model: Any) -> dict[str, str]:
    """Return database column name -> ORM attribute key for a model."""
    mapping: dict[str, str] = {}
    for attr in model.__mapper__.column_attrs:
        for column in attr.columns:
            mapping[column.name] = attr.key
    return mapping


def column_types(model: Any) -> dict[str, Any]:
    """Return database column name -> SQLAlchemy column for a model."""
    types: dict[str, Any] = {}
    for attr in model.__mapper__.column_attrs:
        for column in attr.columns:
            types[column.name] = column
    return types


def serialize_row(record: Any) -> dict[str, Any]:
    """Serialize every mapped column using its database name."""
    row: dict[str, Any] = {}
    for attr in record.__mapper__.column_attrs:
        column = attr.columns[0]
        row[column.name] = _jsonable(getattr(record, attr.key, None))
    return row


def _strip_sensitive(record: Any, path: str, excluded: dict[str, list[str]]) -> Any:
    if isinstance(record, dict):
        result: dict[str, Any] = {}
        for key, value in record.items():
            normalized = str(key)
            if normalized in SENSITIVE_COLLECTION_FIELDS or is_sensitive_key(normalized):
                excluded.setdefault(path, []).append(normalized)
                continue
            result[normalized] = _strip_sensitive(value, path, excluded)
        return result
    if isinstance(record, list):
        return [_strip_sensitive(item, path, excluded) for item in record]
    return record


def sanitize_payload(
    payload: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[str]]]:
    """Deep-copy payload rows and remove credential-shaped fields."""
    excluded: dict[str, list[str]] = {}
    cleaned: dict[str, list[dict[str, Any]]] = {}
    for name, rows in payload.items():
        cleaned[name] = [_strip_sensitive(row, name, excluded) for row in rows]
    return cleaned, excluded


def payload_counts(payload: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    return {name: len(rows) for name, rows in payload.items()}


def payload_checksums(payload: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    from app.data.envelope import payload_checksum

    return {name: payload_checksum(rows) for name, rows in payload.items()}


def _workspace_rows(session: Session, spec: CollectionSpec, workspace_id: UUID) -> list[Any]:
    statement = select(spec.model).where(spec.model.workspace_id == workspace_id)
    if hasattr(spec.model, "deleted_at"):
        statement = statement.where(spec.model.deleted_at.is_(None))
    statement = statement.order_by(spec.model.id)
    return list(session.execute(statement).scalars())


def collect_workspace_payload(
    session: Session, workspace_id: UUID
) -> dict[str, list[dict[str, Any]]]:
    """Read every supported collection for one workspace."""
    payload: dict[str, list[dict[str, Any]]] = {}
    for spec in CORE_COLLECTIONS:
        rows = _workspace_rows(session, spec, workspace_id)
        payload[spec.name] = [serialize_row(row) for row in rows]
    return payload


def _ids(rows: list[Any]) -> set[UUID]:
    return {row.id for row in rows}


def collect_project_payload(
    session: Session, workspace_id: UUID, project_id: UUID
) -> dict[str, list[dict[str, Any]]]:
    project = session.execute(
        select(Project).where(
            Project.id == project_id,
            Project.workspace_id == workspace_id,
            Project.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if project is None:
        from app.core.errors import AppError, ErrorCode

        raise AppError(ErrorCode.NOT_FOUND, "Project not found.")

    rows: dict[str, list[Any]] = {}
    for spec in CORE_COLLECTIONS:
        rows[spec.name] = _workspace_rows(session, spec, workspace_id)

    project_ids = {project_id}
    notebook_ids = _ids([row for row in rows["notebooks"] if row.project_id in project_ids])
    experiment_ids = _ids([row for row in rows["experiments"] if row.project_id in project_ids])
    decision_ids = _ids([row for row in rows["decisions"] if row.project_id in project_ids])
    paper_ids = _ids([row for row in rows["papers"] if row.project_id in project_ids])
    review_ids = _ids([row for row in rows["reviews"] if row.project_id in project_ids])
    graph_node_ids = {
        row.id
        for row in rows["graphNodes"]
        if isinstance(row.metadata_json, dict)
        and str(row.metadata_json.get("projectId") or row.metadata_json.get("project_id"))
        == str(project_id)
    }
    artifact_ids = project_ids | notebook_ids | experiment_ids | decision_ids | review_ids

    def take(name: str, predicate: Any) -> list[dict[str, Any]]:
        return [serialize_row(row) for row in rows[name] if predicate(row)]

    payload: dict[str, list[dict[str, Any]]] = {}
    payload["projects"] = take("projects", lambda row: row.id == project_id)
    for name in (
        "milestones",
        "hypotheses",
        "experiments",
        "experimentRuns",
        "snapshots",
        "decisions",
        "papers",
        "notebooks",
        "files",
        "folders",
        "tasks",
        "evidence",
        "reviews",
        "activity",
        "researchLog",
    ):
        payload[name] = take(name, lambda row: row.project_id in project_ids)
    payload["notebookEntries"] = take(
        "notebookEntries", lambda row: row.notebook_id in notebook_ids
    )
    payload["versions"] = take(
        "versions",
        lambda row: (
            (row.artifact_type == "project" and row.artifact_id == project_id)
            or (row.artifact_type == "experiment" and row.artifact_id in experiment_ids)
        ),
    )
    payload["graphNodes"] = take("graphNodes", lambda row: row.id in graph_node_ids)
    payload["graphEdges"] = take(
        "graphEdges",
        lambda row: row.from_node_id in graph_node_ids or row.to_node_id in graph_node_ids,
    )
    payload["citations"] = take(
        "citations",
        lambda row: row.from_paper_id in paper_ids or row.to_paper_id in paper_ids,
    )
    payload["comments"] = take("comments", lambda row: row.artifact_id in artifact_ids)
    payload["shares"] = take("shares", lambda row: row.artifact_id in artifact_ids)
    payload["shareLinks"] = take("shareLinks", lambda row: row.artifact_id in artifact_ids)
    payload["shareInvitations"] = take(
        "shareInvitations", lambda row: row.artifact_id in artifact_ids
    )
    # Keep dependency order regardless of the dict construction order above.
    return {spec.name: payload.get(spec.name, []) for spec in CORE_COLLECTIONS}


def collect_scope_payload(
    session: Session,
    workspace_id: UUID,
    scope: str,
    project_id: UUID | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Collect the payload for one export scope."""
    from app.core.errors import AppError, ErrorCode

    if scope not in SCOPE_COLLECTIONS:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Unsupported export scope.", errors=[])
    if scope == "project":
        if project_id is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "Choose a project to export.",
            )
        return collect_project_payload(session, workspace_id, project_id)
    if scope == "workspace":
        return collect_workspace_payload(session, workspace_id)

    names = SCOPE_COLLECTIONS[scope]
    payload = collect_workspace_payload(session, workspace_id)
    return {name: payload[name] for name in CORE_COLLECTION_NAMES if name in names}


def workspace_identity(session: Session, workspace_id: UUID) -> dict[str, str]:
    workspace = session.execute(
        select(Workspace).where(Workspace.id == workspace_id)
    ).scalar_one_or_none()
    if workspace is None:
        return {"id": str(workspace_id), "name": "", "slug": ""}
    return {"id": str(workspace.id), "name": workspace.name, "slug": workspace.slug}


@dataclass(frozen=True, slots=True)
class RegistrySummary:
    """Small immutable summary used by docs, tests, and previews."""

    names: tuple[str, ...] = field(default_factory=lambda: CORE_COLLECTION_NAMES)


__all__ = [
    "BACKUP_FORMAT",
    "BACKUP_KIND",
    "BACKUP_SCHEMA_VERSION",
    "COLLECTION_BY_NAME",
    "CORE_COLLECTIONS",
    "CORE_COLLECTION_NAMES",
    "EXCLUDED_COLLECTIONS",
    "EXPORT_FORMATS",
    "EXPORT_SCOPES",
    "PARTIAL_EXPORT_KIND",
    "SCOPE_COLLECTIONS",
    "CollectionSpec",
    "Reference",
    "collect_project_payload",
    "collect_scope_payload",
    "collect_workspace_payload",
    "column_map",
    "column_types",
    "payload_checksums",
    "payload_counts",
    "sanitize_payload",
    "serialize_row",
    "workspace_identity",
]
