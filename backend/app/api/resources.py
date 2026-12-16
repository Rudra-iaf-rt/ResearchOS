"""Generic workspace-scoped CRUD routers for the WP-4 core resources.

Every collection shares the same contract:

- ``GET    /workspaces/{workspaceId}/{collection}``
- ``POST   /workspaces/{workspaceId}/{collection}``
- ``GET    /workspaces/{workspaceId}/{collection}/{id}``
- ``PATCH  /workspaces/{workspaceId}/{collection}/{id}``
- ``DELETE /workspaces/{workspaceId}/{collection}/{id}``

Rows are always filtered by the principal's workspace, soft-deleted rows are
excluded from reads, writes carry server-owned audit values, and ``ETag``
exposes the current version. ``PATCH`` and ``DELETE`` require a matching
``If-Match``; ``POST`` accepts ``Idempotency-Key`` and replays the stored
response instead of creating a duplicate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, Header, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.concurrency import (
    IdempotentReplay,
    begin_idempotent,
    complete_idempotent,
    parse_if_match,
    require_version,
)
from app.api.list_query import (
    ListQuerySpec,
    SortOrder,
    apply_list_query,
    normalize_list_query,
    paginated_response,
)
from app.api.requests import SERVER_OWNED_FIELDS
from app.audit.events import record_change, snapshot_record
from app.core.errors import AppError, ErrorCode, FieldError
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.models.activity import ActivityEvent, Notification, ResearchLogEntry
from app.models.graph import GraphEdge, GraphNode
from app.models.knowledge import Folder, Notebook, NotebookEntry, Paper, ResearchFile
from app.models.projects import Milestone, Project, ProjectMember, Task
from app.models.reasoning import (
    Experiment,
    ExperimentRun,
    Hypothesis,
    HypothesisEvidence,
    ResearchDecision,
    ResearchSnapshot,
)
from app.models.templates import Template
from app.models.trash import TrashItem
from app.permissions import SHARE_ARTIFACT_TYPES
from app.permissions.artifacts import ensure_owner_share, member_email
from app.schemas import resources as schemas
from app.schemas.batch import (
    BatchOperation,
    BatchRequest,
    BatchResponse,
    BatchResultItem,
)

TRASH_RETENTION = timedelta(days=30)

# Singular audit target names for collections whose trash type is not defined.
_AUDIT_TYPE_OVERRIDES = {
    "milestones": "milestone",
    "notebook-entries": "notebook_entry",
    "folders": "folder",
    "experiment-runs": "experiment_run",
    "evidence": "evidence",
    "snapshots": "snapshot",
    "graph-nodes": "graph_node",
    "graph-edges": "graph_edge",
    "activity": "activity",
    "research-log": "research_log",
    "notifications": "notification",
    "trash": "trash",
}


class PaginatedResponse[T](BaseModel):
    """Shape shared with ``src/services/contracts/list-query.ts``."""

    items: list[T]
    page: int
    page_size: int = Field(serialization_alias="pageSize")
    total_items: int = Field(serialization_alias="totalItems")
    total_pages: int = Field(serialization_alias="totalPages")
    has_next_page: bool = Field(serialization_alias="hasNextPage")
    has_previous_page: bool = Field(serialization_alias="hasPreviousPage")


@dataclass(frozen=True)
class ResourceSpec:
    """Declarative configuration for one CRUD collection."""

    path: str
    tag: str
    model: Any
    response_model: Any
    create_model: Any | None = None
    update_model: Any | None = None
    sort_fields: dict[str, str] = field(default_factory=dict)
    filter_fields: dict[str, str] = field(default_factory=dict)
    search_fields: tuple[str, ...] = ()
    default_sort_by: str | None = None
    default_sort_order: SortOrder = "asc"
    include_global: bool = False
    soft_delete: bool = True
    creatable: bool = True
    updatable: bool = True
    deletable: bool = True
    create_trash: bool = True
    immutable_global: bool = False
    reference_fields: dict[str, Any] = field(default_factory=dict)
    write_field_map: dict[str, str] = field(default_factory=dict)
    label_field: str = "title"
    trash_type: str | None = None
    # Optional read-time enrichment for embedded collections (members, entries).
    hydrate: Callable[[Session, list[Any]], None] | None = None

    @property
    def list_query_spec(self) -> ListQuerySpec:
        return ListQuerySpec(
            sort_fields=self.sort_fields,
            filter_fields=self.filter_fields,
            search_fields=self.search_fields,
            default_sort_by=self.default_sort_by,
            default_sort_order=self.default_sort_order,
        )

    @property
    def audit_type(self) -> str:
        return self.trash_type or _AUDIT_TYPE_OVERRIDES.get(self.path, self.path.replace("-", "_"))


def _person(principal: Principal) -> dict[str, Any]:
    words = [word for word in principal.display_name.split() if word]
    initials = "".join(word[0].upper() for word in words[:2]) or "U"
    return {
        "id": str(principal.user_id),
        "name": principal.display_name,
        "initials": initials,
        "role": principal.role,
        "color": "#0D9488",
    }


def _field_name(location: tuple[Any, ...]) -> str:
    parts = [str(part) for part in location if part not in {"body", "query", "path"}]
    return ".".join(parts) if parts else "body"


def _validate_payload(model: Any, payload: Any) -> Any:
    if not isinstance(payload, Mapping):
        raise AppError(ErrorCode.BAD_REQUEST, "The request body must be a JSON object.")
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        errors = [
            FieldError(
                field=_field_name(error.get("loc", ())),
                code=str(error.get("type", "invalid")).upper().replace(".", "_"),
                message=str(error.get("msg", "Invalid value.")),
            )
            for error in exc.errors()
        ]
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "One or more fields are invalid.",
            errors=errors,
        ) from exc


def _map_write_fields(values: dict[str, Any], spec: ResourceSpec) -> dict[str, Any]:
    return {spec.write_field_map.get(key, key): value for key, value in values.items()}


def _validate_references(
    session: Session,
    spec: ResourceSpec,
    values: Mapping[str, Any],
    workspace_id: UUID,
) -> None:
    for field_name, reference_model in spec.reference_fields.items():
        value = values.get(field_name)
        if value is None:
            continue
        statement = select(reference_model).where(reference_model.id == value)
        if hasattr(reference_model, "workspace_id"):
            statement = statement.where(reference_model.workspace_id == workspace_id)
        if hasattr(reference_model, "deleted_at"):
            statement = statement.where(reference_model.deleted_at.is_(None))
        if session.execute(statement).scalar_one_or_none() is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "One or more fields are invalid.",
                errors=[
                    FieldError(
                        field=field_name,
                        code="INVALID_REFERENCE",
                        message="The referenced record does not exist in this workspace.",
                    )
                ],
            )


def _apply_values(record: Any, values: Mapping[str, Any]) -> None:
    for key, value in values.items():
        if key in SERVER_OWNED_FIELDS:
            continue
        setattr(record, key, value)


def _normalize_status(record: Any) -> None:
    if getattr(record, "status", None) == "completed" and hasattr(record, "progress"):
        record.progress = 100


def _set_audit(record: Any, principal: Principal, *, creating: bool) -> None:
    person = _person(principal)
    if hasattr(record, "created_by"):
        record.created_by = principal.user_id
    if hasattr(record, "updated_by"):
        record.updated_by = principal.user_id

    for id_field, person_field in (
        ("owner_id", "owner_person"),
        ("author_id", "author_person"),
        ("actor_id", "actor_person"),
        ("uploaded_by_id", "uploaded_by_person"),
        ("assignee_id", "assignee_person"),
    ):
        if hasattr(record, id_field):
            setattr(record, id_field, principal.user_id)
        if hasattr(record, person_field):
            setattr(record, person_field, person)

    if hasattr(record, "user_id") and getattr(record, "user_id", None) is None:
        record.user_id = principal.user_id


def _reject_immutable(record: Any, spec: ResourceSpec) -> None:
    if spec.immutable_global and getattr(record, "workspace_id", None) is None:
        raise AppError(ErrorCode.NOT_FOUND, f"{spec.tag} not found.")
    if getattr(record, "is_system", False):
        raise AppError(ErrorCode.NOT_FOUND, f"{spec.tag} not found.")


def _get_record(
    session: Session,
    spec: ResourceSpec,
    workspace_id: UUID,
    record_id: UUID,
    *,
    for_update: bool = False,
) -> Any:
    statement = select(spec.model).where(spec.model.id == record_id)
    if spec.include_global:
        statement = statement.where(
            or_(spec.model.workspace_id == workspace_id, spec.model.workspace_id.is_(None))
        )
    else:
        statement = statement.where(spec.model.workspace_id == workspace_id)
    if spec.soft_delete:
        statement = statement.where(spec.model.deleted_at.is_(None))
    if for_update:
        statement = statement.with_for_update()
    record = session.execute(statement).scalar_one_or_none()
    if record is None:
        raise AppError(ErrorCode.NOT_FOUND, f"{spec.tag} not found.")
    return record


def _etag(record: Any) -> str:
    return f'"{getattr(record, "version", 1)}"'


def _current_body(record: Any, spec: ResourceSpec) -> dict[str, Any]:
    """Serialize the authoritative row for a version-conflict response."""
    payload: dict[str, Any] = spec.response_model.model_validate(record).model_dump(
        by_alias=True, mode="json"
    )
    return payload


def _replay_response(replay: IdempotentReplay) -> JSONResponse:
    headers = dict(replay.headers)
    headers["Idempotency-Replayed"] = "true"
    return JSONResponse(
        status_code=replay.status_code,
        content=replay.body,
        headers=headers,
    )


def _serialize_artifact(record: Any, spec: ResourceSpec) -> dict[str, Any]:
    payload: dict[str, Any] = spec.response_model.model_validate(record).model_dump(
        by_alias=True, mode="json"
    )
    return payload


def _create_trash_item(
    session: Session,
    spec: ResourceSpec,
    record: Any,
    principal: Principal,
    workspace_id: UUID,
    artifact: dict[str, Any],
) -> None:
    label = getattr(record, spec.label_field, None)
    trash = TrashItem(
        workspace_id=workspace_id,
        artifact_type=spec.trash_type or spec.path,
        artifact_id=record.id,
        label=str(label or record.id),
        project_id=getattr(record, "project_id", None),
        deleted_by_person=_person(principal),
        expires_at=datetime.now(UTC) + TRASH_RETENTION,
        artifact=artifact,
        related={},
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(trash)


def _audit_write(
    session: Session,
    request: Request,
    spec: ResourceSpec,
    record: Any,
    principal: Principal,
    verb: str,
    before: dict[str, Any] | None,
) -> None:
    """Emit exactly one audit event for a successful domain write."""
    after = snapshot_record(record)
    record_change(
        session,
        principal=principal,
        workspace_id=record.workspace_id,
        action=f"{spec.audit_type}.{verb}",
        target_type=spec.audit_type,
        target_id=record.id,
        project_id=getattr(record, "project_id", None),
        before=before,
        after=after,
        source="api",
        metadata={"version": getattr(record, "version", None)},
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def _hydrate_projects(session: Session, records: list[Any]) -> None:
    """Attach the ordered member snapshots stored in ``project_members``.

    ``ProjectResponse.members`` is an embedded list, not an ORM relationship.
    Without this the response model falls back to its empty default even though
    the WP-10 loader wrote the rows. Ordering follows the source order captured
    by the allocated id in the ETL (which is monotonic per project).
    """
    ids = [record.id for record in records]
    if not ids:
        return
    grouped: dict[UUID, list[dict[str, Any]]] = {record_id: [] for record_id in ids}
    rows = session.scalars(
        select(ProjectMember)
        .where(
            ProjectMember.project_id.in_(ids),
            ProjectMember.deleted_at.is_(None),
        )
        .order_by(ProjectMember.project_id, ProjectMember.id)
    ).all()
    for row in rows:
        person = dict(row.person or {})
        if "role" not in person and row.role:
            person["role"] = row.role
        grouped.setdefault(row.project_id, []).append(person)
    for record in records:
        record.members = grouped.get(record.id, [])


def _hydrate_notebooks(session: Session, records: list[Any]) -> None:
    """Attach the ordered entries stored in ``notebook_entries``."""
    ids = [record.id for record in records]
    if not ids:
        return
    grouped: dict[UUID, list[NotebookEntry]] = {record_id: [] for record_id in ids}
    rows = session.scalars(
        select(NotebookEntry)
        .where(
            NotebookEntry.notebook_id.in_(ids),
            NotebookEntry.deleted_at.is_(None),
        )
        .order_by(
            NotebookEntry.notebook_id,
            NotebookEntry.position,
            NotebookEntry.id,
        )
    ).all()
    for row in rows:
        grouped.setdefault(row.notebook_id, []).append(row)
    for record in records:
        record.entries = grouped.get(record.id, [])


def build_resource_router(spec: ResourceSpec) -> APIRouter:
    """Build the standard CRUD router for one collection."""
    router = APIRouter(
        prefix=f"/workspaces/{{workspace_id}}/{spec.path}",
        tags=[spec.tag],
    )

    @router.get(
        "",
        response_model=PaginatedResponse[spec.response_model],  # type: ignore[name-defined]
        summary=f"List {spec.tag}",
        description=(
            "Allow-listed page, pageSize, sortBy, sortOrder, search, and filters. "
            "Rows are limited to the principal's workspace."
        ),
    )
    def list_resources(
        request: Request,
        workspace_id: UUID = Depends(require_workspace),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        query = normalize_list_query(request, spec.list_query_spec)
        items, total_items = apply_list_query(
            session,
            spec.model,
            workspace_id,
            query,
            spec.list_query_spec,
            include_global=spec.include_global,
            soft_delete=spec.soft_delete,
        )
        if spec.hydrate is not None:
            spec.hydrate(session, items)
        return paginated_response(items, total_items, query)

    @router.get(
        "/{record_id}",
        response_model=spec.response_model,
        summary=f"Get one {spec.tag}",
    )
    def get_resource(
        response: Response,
        record_id: UUID,
        workspace_id: UUID = Depends(require_workspace),
        session: Session = Depends(get_session),
    ) -> Any:
        record = _get_record(session, spec, workspace_id, record_id)
        if spec.hydrate is not None:
            spec.hydrate(session, [record])
        response.headers["ETag"] = _etag(record)
        return record

    if spec.creatable and spec.create_model is not None:

        @router.post(
            "",
            response_model=spec.response_model,
            status_code=201,
            summary=f"Create a {spec.tag}",
        )
        def create_resource(
            request: Request,
            response: Response,
            payload: Any = Body(...),
            idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
            workspace_id: UUID = Depends(require_workspace),
            principal: Principal = Depends(get_principal),
            session: Session = Depends(get_session),
        ) -> Any:
            parsed = _validate_payload(spec.create_model, payload)
            values = _map_write_fields(parsed.model_dump(exclude_unset=True), spec)
            _validate_references(session, spec, values, workspace_id)

            def _created_result_is_stale(result_id: UUID) -> bool:
                row = session.execute(
                    select(spec.model).where(
                        spec.model.id == result_id,
                        spec.model.workspace_id == workspace_id,
                    )
                ).scalar_one_or_none()
                return row is None or getattr(row, "deleted_at", None) is not None

            key_row, replay = begin_idempotent(
                session,
                principal,
                idempotency_key,
                request.method,
                request.url.path,
                payload,
                stale_check=_created_result_is_stale,
            )
            if replay is not None:
                return _replay_response(replay)

            record = spec.model()
            record.workspace_id = workspace_id
            _set_audit(record, principal, creating=True)
            _apply_values(record, values)
            _normalize_status(record)

            session.add(record)
            session.flush()
            session.refresh(record)

            if spec.trash_type in SHARE_ARTIFACT_TYPES:
                owner_id = getattr(record, "owner_id", None) or getattr(record, "author_id", None)
                ensure_owner_share(
                    session,
                    workspace_id=workspace_id,
                    artifact_type=spec.trash_type,
                    artifact_id=record.id,
                    owner_id=owner_id or principal.user_id,
                    person=_person(principal),
                    email=member_email(session, workspace_id, owner_id or principal.user_id),
                    invited_by=principal.user_id,
                )

            _audit_write(session, request, spec, record, principal, "create", None)

            location = f"{request.url.path}/{record.id}"
            if key_row is not None:
                complete_idempotent(
                    key_row,
                    201,
                    _current_body(record, spec),
                    {"ETag": _etag(record), "Location": location},
                    result_id=record.id,
                )

            session.commit()

            response.headers["ETag"] = _etag(record)
            response.headers["Location"] = location
            return record

    if spec.updatable and spec.update_model is not None:

        @router.patch(
            "/{record_id}",
            response_model=spec.response_model,
            summary=f"Update a {spec.tag}",
        )
        def update_resource(
            request: Request,
            response: Response,
            record_id: UUID,
            payload: Any = Body(...),
            if_match: str | None = Header(default=None, alias="If-Match"),
            workspace_id: UUID = Depends(require_workspace),
            principal: Principal = Depends(get_principal),
            session: Session = Depends(get_session),
        ) -> Any:
            record = _get_record(session, spec, workspace_id, record_id, for_update=True)
            _reject_immutable(record, spec)

            expected = parse_if_match(if_match)
            require_version(int(record.version), expected, _current_body(record, spec))

            parsed = _validate_payload(spec.update_model, payload)
            values = _map_write_fields(parsed.model_dump(exclude_unset=True), spec)
            _validate_references(session, spec, values, workspace_id)

            before = snapshot_record(record)
            _apply_values(record, values)
            _normalize_status(record)
            record.updated_by = principal.user_id
            record.version = int(record.version) + 1

            session.flush()
            session.refresh(record)
            _audit_write(session, request, spec, record, principal, "update", before)
            session.commit()

            response.headers["ETag"] = _etag(record)
            return record

    if spec.deletable:

        @router.delete(
            "/{record_id}",
            summary=f"Delete a {spec.tag}",
            description="Soft-deletes the record and adds it to Trash.",
        )
        def delete_resource(
            request: Request,
            record_id: UUID,
            if_match: str | None = Header(default=None, alias="If-Match"),
            workspace_id: UUID = Depends(require_workspace),
            principal: Principal = Depends(get_principal),
            session: Session = Depends(get_session),
        ) -> dict[str, str]:
            record = _get_record(session, spec, workspace_id, record_id, for_update=True)
            _reject_immutable(record, spec)

            expected = parse_if_match(if_match)
            require_version(int(record.version), expected, _current_body(record, spec))

            before = snapshot_record(record)
            artifact = _serialize_artifact(record, spec) if spec.create_trash else {}
            now = datetime.now(UTC)
            record.deleted_at = now
            record.deleted_by = principal.user_id
            record.version = int(record.version) + 1

            if spec.create_trash:
                _create_trash_item(session, spec, record, principal, workspace_id, artifact)

            session.flush()
            session.refresh(record)
            _audit_write(session, request, spec, record, principal, "delete", before)
            session.commit()
            return {"id": str(record.id)}

    return router


RESOURCE_SPECS: tuple[ResourceSpec, ...] = (
    ResourceSpec(
        path="projects",
        tag="Projects",
        trash_type="project",
        model=Project,
        response_model=schemas.ProjectResponse,
        create_model=schemas.ProjectCreate,
        update_model=schemas.ProjectUpdate,
        sort_fields={
            "title": "title",
            "status": "status",
            "progress": "progress",
            "startDate": "start_date",
            "targetDate": "target_date",
            "updatedAt": "updated_at",
        },
        filter_fields={"status": "status", "accent": "accent"},
        search_fields=("title", "description", "tags"),
        default_sort_by="updatedAt",
        default_sort_order="desc",
        hydrate=_hydrate_projects,
    ),
    ResourceSpec(
        path="tasks",
        tag="Tasks",
        trash_type="task",
        model=Task,
        response_model=schemas.TaskResponse,
        create_model=schemas.TaskCreate,
        update_model=schemas.TaskUpdate,
        sort_fields={
            "title": "title",
            "status": "status",
            "priority": "priority",
            "dueDate": "due_date",
            "updatedAt": "updated_at",
        },
        filter_fields={
            "status": "status",
            "priority": "priority",
            "projectId": "project_id",
            "milestoneId": "milestone_id",
        },
        search_fields=("title", "description", "tags"),
        default_sort_by="updatedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project, "milestone_id": Milestone, "parent_task_id": Task},
    ),
    ResourceSpec(
        path="milestones",
        tag="Milestones",
        model=Milestone,
        response_model=schemas.MilestoneResponse,
        create_model=schemas.MilestoneCreate,
        update_model=schemas.MilestoneUpdate,
        sort_fields={
            "title": "title",
            "dueDate": "due_date",
            "status": "status",
            "progress": "progress",
        },
        filter_fields={"status": "status", "projectId": "project_id"},
        search_fields=("title", "description"),
        default_sort_by="dueDate",
        reference_fields={"project_id": Project},
    ),
    ResourceSpec(
        path="notebooks",
        tag="Notebooks",
        trash_type="notebook",
        model=Notebook,
        response_model=schemas.NotebookResponse,
        create_model=schemas.NotebookCreate,
        update_model=schemas.NotebookUpdate,
        sort_fields={"title": "title", "updatedAt": "updated_at", "createdAt": "created_at"},
        filter_fields={"projectId": "project_id", "favorite": "favorite"},
        search_fields=("title", "description", "tags"),
        default_sort_by="updatedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project},
        hydrate=_hydrate_notebooks,
    ),
    ResourceSpec(
        path="notebook-entries",
        tag="Notebook entries",
        model=NotebookEntry,
        response_model=schemas.NotebookEntryResponse,
        create_model=schemas.NotebookEntryCreate,
        update_model=schemas.NotebookEntryUpdate,
        sort_fields={
            "order": "position",
            "title": "title",
            "createdAt": "entry_created_at",
        },
        filter_fields={"notebookId": "notebook_id"},
        search_fields=("title", "content_html"),
        default_sort_by="order",
        reference_fields={"notebook_id": Notebook},
        write_field_map={"content": "content_html", "order": "position"},
        label_field="title",
    ),
    ResourceSpec(
        path="papers",
        tag="Papers",
        trash_type="paper",
        model=Paper,
        response_model=schemas.PaperResponse,
        create_model=schemas.PaperCreate,
        update_model=schemas.PaperUpdate,
        sort_fields={
            "title": "title",
            "year": "year",
            "addedAt": "added_at",
            "citations": "citations",
            "readStatus": "read_status",
        },
        filter_fields={
            "readStatus": "read_status",
            "projectId": "project_id",
            "favorite": "favorite",
            "year": "year",
        },
        search_fields=("title", "journal", "doi", "abstract", "authors", "tags"),
        default_sort_by="addedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project},
    ),
    ResourceSpec(
        path="files",
        tag="Files",
        trash_type="file",
        model=ResearchFile,
        response_model=schemas.ResearchFileResponse,
        create_model=schemas.FileCreate,
        update_model=schemas.FileUpdate,
        sort_fields={"name": "name", "size": "size", "uploadedAt": "uploaded_at"},
        filter_fields={
            "kind": "kind",
            "folderId": "folder_id",
            "projectId": "project_id",
            "starred": "starred",
        },
        search_fields=("name", "description"),
        default_sort_by="uploadedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project, "folder_id": Folder},
        label_field="name",
    ),
    ResourceSpec(
        path="folders",
        tag="Folders",
        model=Folder,
        response_model=schemas.FolderResponse,
        create_model=schemas.FolderCreate,
        update_model=schemas.FolderUpdate,
        sort_fields={"name": "name"},
        filter_fields={"parentId": "parent_id", "projectId": "project_id"},
        search_fields=("name",),
        default_sort_by="name",
        reference_fields={"project_id": Project, "parent_id": Folder},
    ),
    ResourceSpec(
        path="experiments",
        tag="Experiments",
        trash_type="experiment",
        model=Experiment,
        response_model=schemas.ExperimentResponse,
        create_model=schemas.ExperimentCreate,
        update_model=schemas.ExperimentUpdate,
        sort_fields={"title": "title", "status": "status", "updatedAt": "updated_at"},
        filter_fields={
            "projectId": "project_id",
            "hypothesisId": "hypothesis_id",
            "status": "status",
        },
        search_fields=("title", "description", "notes"),
        default_sort_by="updatedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project, "hypothesis_id": Hypothesis},
    ),
    ResourceSpec(
        path="experiment-runs",
        tag="Experiment runs",
        model=ExperimentRun,
        response_model=schemas.ExperimentRunResponse,
        create_model=schemas.ExperimentRunCreate,
        update_model=schemas.ExperimentRunUpdate,
        sort_fields={
            "runNumber": "run_number",
            "status": "status",
            "startedAt": "started_at",
        },
        filter_fields={
            "experimentId": "experiment_id",
            "projectId": "project_id",
            "status": "status",
        },
        search_fields=("label", "logs"),
        default_sort_by="runNumber",
        default_sort_order="desc",
        reference_fields={"project_id": Project, "experiment_id": Experiment},
    ),
    ResourceSpec(
        path="hypotheses",
        tag="Hypotheses",
        trash_type="hypothesis",
        model=Hypothesis,
        response_model=schemas.HypothesisResponse,
        create_model=schemas.HypothesisCreate,
        update_model=schemas.HypothesisUpdate,
        sort_fields={"statement": "statement", "status": "status", "updatedAt": "updated_at"},
        filter_fields={"projectId": "project_id", "status": "status"},
        search_fields=("research_question", "statement"),
        default_sort_by="updatedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project},
    ),
    ResourceSpec(
        path="evidence",
        tag="Hypothesis evidence",
        model=HypothesisEvidence,
        response_model=schemas.EvidenceResponse,
        create_model=schemas.EvidenceCreate,
        update_model=schemas.EvidenceUpdate,
        sort_fields={"stance": "stance", "createdAt": "created_at"},
        filter_fields={
            "hypothesisId": "hypothesis_id",
            "projectId": "project_id",
            "stance": "stance",
        },
        search_fields=("description",),
        default_sort_by="createdAt",
        default_sort_order="desc",
        reference_fields={"hypothesis_id": Hypothesis, "project_id": Project},
    ),
    ResourceSpec(
        path="decisions",
        tag="Decisions",
        trash_type="decision",
        model=ResearchDecision,
        response_model=schemas.DecisionResponse,
        create_model=schemas.DecisionCreate,
        update_model=schemas.DecisionUpdate,
        sort_fields={"title": "title", "status": "status", "updatedAt": "updated_at"},
        filter_fields={"projectId": "project_id", "status": "status"},
        search_fields=("title", "context", "decision"),
        default_sort_by="updatedAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project},
    ),
    ResourceSpec(
        path="snapshots",
        tag="Snapshots",
        model=ResearchSnapshot,
        response_model=schemas.SnapshotResponse,
        create_model=schemas.SnapshotCreate,
        update_model=schemas.SnapshotUpdate,
        sort_fields={"label": "label", "createdAt": "created_at"},
        filter_fields={"projectId": "project_id"},
        search_fields=("label", "description"),
        default_sort_by="createdAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project},
        label_field="label",
    ),
    ResourceSpec(
        path="graph-nodes",
        tag="Graph nodes",
        model=GraphNode,
        response_model=schemas.GraphNodeResponse,
        create_model=schemas.GraphNodeCreate,
        update_model=schemas.GraphNodeUpdate,
        sort_fields={"label": "label", "type": "type"},
        filter_fields={"type": "type", "status": "status", "parentId": "parent_id"},
        search_fields=("label",),
        default_sort_by="label",
        reference_fields={"parent_id": GraphNode},
        write_field_map={"metadata": "metadata_json"},
        label_field="label",
    ),
    ResourceSpec(
        path="graph-edges",
        tag="Graph edges",
        model=GraphEdge,
        response_model=schemas.GraphEdgeResponse,
        create_model=schemas.GraphEdgeCreate,
        update_model=schemas.GraphEdgeUpdate,
        sort_fields={"type": "type", "createdAt": "created_at"},
        filter_fields={
            "type": "type",
            "fromNodeId": "from_node_id",
            "toNodeId": "to_node_id",
        },
        search_fields=("type",),
        default_sort_by="createdAt",
        default_sort_order="desc",
        reference_fields={"from_node_id": GraphNode, "to_node_id": GraphNode},
        label_field="type",
    ),
    ResourceSpec(
        path="activity",
        tag="Activity",
        model=ActivityEvent,
        response_model=schemas.ActivityEventResponse,
        create_model=schemas.ActivityCreate,
        update_model=schemas.ActivityUpdate,
        sort_fields={"createdAt": "created_at", "category": "category", "action": "action"},
        filter_fields={"category": "category", "projectId": "project_id", "mode": "mode"},
        search_fields=("action", "target", "detail"),
        default_sort_by="createdAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project, "research_log_id": ResearchLogEntry},
        label_field="target",
    ),
    ResourceSpec(
        path="research-log",
        tag="Research log",
        model=ResearchLogEntry,
        response_model=schemas.ResearchLogResponse,
        create_model=schemas.ResearchLogCreate,
        update_model=schemas.ResearchLogUpdate,
        sort_fields={
            "occurredAt": "occurred_at",
            "durationMinutes": "duration_minutes",
            "title": "title",
        },
        filter_fields={"projectId": "project_id", "mode": "mode"},
        search_fields=("title", "notes"),
        default_sort_by="occurredAt",
        default_sort_order="desc",
        reference_fields={"project_id": Project},
    ),
    ResourceSpec(
        path="notifications",
        tag="Notifications",
        model=Notification,
        response_model=schemas.NotificationResponse,
        create_model=schemas.NotificationCreate,
        update_model=schemas.NotificationUpdate,
        sort_fields={"createdAt": "created_at"},
        filter_fields={"read": "is_read", "kind": "kind"},
        search_fields=("title", "description"),
        default_sort_by="createdAt",
        default_sort_order="desc",
        write_field_map={"read": "is_read"},
        label_field="title",
    ),
    ResourceSpec(
        path="templates",
        tag="Templates",
        model=Template,
        response_model=schemas.TemplateResponse,
        create_model=schemas.TemplateCreate,
        update_model=schemas.TemplateUpdate,
        sort_fields={"name": "name", "kind": "kind", "updatedAt": "updated_at"},
        filter_fields={"kind": "kind", "system": "is_system"},
        search_fields=("name", "description"),
        default_sort_by="name",
        include_global=True,
        immutable_global=True,
        label_field="name",
        trash_type="template",
    ),
    ResourceSpec(
        path="trash",
        tag="Trash",
        model=TrashItem,
        response_model=schemas.TrashResponse,
        sort_fields={"expiresAt": "expires_at", "createdAt": "created_at"},
        filter_fields={"artifactType": "artifact_type", "projectId": "project_id"},
        search_fields=("label",),
        default_sort_by="createdAt",
        default_sort_order="desc",
        creatable=False,
        updatable=False,
        deletable=False,
        label_field="label",
    ),
)


_BATCH_SPECS_BY_PATH = {spec.path: spec for spec in RESOURCE_SPECS}


def _is_ref(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value.keys()) == {"$ref"}
        and isinstance(value.get("$ref"), str)
        and bool(value.get("$ref"))
    )


def _assert_known_refs(values: Mapping[str, Any], known: set[str], index: int) -> None:
    for field_name, value in values.items():
        if not _is_ref(value):
            continue
        ref = str(value["$ref"])
        if ref not in known:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "One or more batch references are invalid.",
                errors=[
                    FieldError(
                        field=f"operations.{index}.data.{field_name}",
                        code="UNKNOWN_CLIENT_REF",
                        message=(
                            f"clientRef '{ref}' does not exist in an earlier create "
                            "operation of this batch."
                        ),
                    )
                ],
            )


def _resolve_batch_values(
    values: Mapping[str, Any],
    refs: Mapping[str, UUID],
    *,
    placeholders: bool,
) -> dict[str, Any]:
    resolved: dict[str, Any] = {}
    for field_name, value in values.items():
        if _is_ref(value):
            ref = str(value["$ref"])
            target = refs.get(ref)
            if target is None:
                if not placeholders:
                    raise AppError(
                        ErrorCode.VALIDATION_ERROR,
                        "One or more batch references are invalid.",
                        errors=[
                            FieldError(
                                field=field_name,
                                code="UNKNOWN_CLIENT_REF",
                                message=f"clientRef '{ref}' was not created by this batch.",
                            )
                        ],
                    )
                target = uuid4()
            resolved[field_name] = target
        else:
            resolved[field_name] = value
    return resolved


def _validate_batch(
    operations: list[BatchOperation],
) -> dict[str, ResourceSpec]:
    """Validate operation shape, payload DTOs, and forward references.

    This pass performs no writes. Version and foreign-key checks that need the
    database run in the apply pass; any failure there rolls the whole
    transaction back, so the batch remains all-or-nothing.
    """
    known_refs: set[str] = set()
    seen_refs: set[str] = set()
    specs: dict[str, ResourceSpec] = {}

    for index, operation in enumerate(operations):
        spec = _BATCH_SPECS_BY_PATH.get(operation.collection)
        if spec is None:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"Unknown collection '{operation.collection}'.",
            )
        specs[operation.collection] = spec

        if operation.client_ref is not None:
            if operation.client_ref in seen_refs:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR,
                    "clientRef values must be unique within a batch.",
                    errors=[
                        FieldError(
                            field=f"operations.{index}.clientRef",
                            code="DUPLICATE_CLIENT_REF",
                            message=f"clientRef '{operation.client_ref}' is used more than once.",
                        )
                    ],
                )
            seen_refs.add(operation.client_ref)

        data = operation.data or {}
        if operation.op == "create":
            if not spec.creatable or spec.create_model is None:
                raise AppError(
                    ErrorCode.BAD_REQUEST,
                    f"Collection '{operation.collection}' does not support create.",
                )
            if operation.id is not None:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR,
                    "Create operations must not include an id.",
                    errors=[
                        FieldError(
                            field=f"operations.{index}.id",
                            code="UNEXPECTED_ID",
                            message="The server allocates ids for creates.",
                        )
                    ],
                )
            _assert_known_refs(data, known_refs, index)
            _validate_payload(
                spec.create_model,
                _resolve_batch_values(data, {}, placeholders=True),
            )
            if operation.client_ref is not None:
                known_refs.add(operation.client_ref)
            continue

        if operation.id is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                f"{operation.op.capitalize()} operations require an id.",
                errors=[
                    FieldError(
                        field=f"operations.{index}.id",
                        code="MISSING_ID",
                        message="A server id is required.",
                    )
                ],
            )
        if operation.if_match is None:
            raise AppError(
                ErrorCode.PRECONDITION_REQUIRED,
                "This batch contains an update or delete without If-Match.",
            )

        if operation.op == "update":
            if not spec.updatable or spec.update_model is None:
                raise AppError(
                    ErrorCode.BAD_REQUEST,
                    f"Collection '{operation.collection}' does not support update.",
                )
            if operation.data is None:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR,
                    "Update operations require data.",
                )
            _assert_known_refs(data, known_refs, index)
            _validate_payload(
                spec.update_model,
                _resolve_batch_values(data, {}, placeholders=True),
            )
            continue

        if operation.op == "delete":
            if not spec.deletable:
                raise AppError(
                    ErrorCode.BAD_REQUEST,
                    f"Collection '{operation.collection}' does not support delete.",
                )
            if operation.data is not None:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR,
                    "Delete operations must not include data.",
                )
            continue

    return specs


def _apply_batch(
    session: Session,
    request: Request,
    principal: Principal,
    workspace_id: UUID,
    operations: list[BatchOperation],
    specs: dict[str, ResourceSpec],
) -> list[BatchResultItem]:
    """Apply every operation in the current transaction.

    The caller commits only once, after this function returns. Any exception
    propagates to the request session, which rolls the whole batch back.
    """
    created_refs: dict[str, UUID] = {}
    results: list[BatchResultItem] = []

    for index, operation in enumerate(operations):
        spec = specs[operation.collection]

        if operation.op == "create":
            resolved = _resolve_batch_values(operation.data or {}, created_refs, placeholders=False)
            values = _map_write_fields(
                _validate_payload(spec.create_model, resolved).model_dump(exclude_unset=True),
                spec,
            )
            _validate_references(session, spec, values, workspace_id)

            record = spec.model()
            record.workspace_id = workspace_id
            _set_audit(record, principal, creating=True)
            _apply_values(record, values)
            _normalize_status(record)

            session.add(record)
            session.flush()
            session.refresh(record)

            if spec.trash_type in SHARE_ARTIFACT_TYPES:
                owner_id = getattr(record, "owner_id", None) or getattr(record, "author_id", None)
                ensure_owner_share(
                    session,
                    workspace_id=workspace_id,
                    artifact_type=spec.trash_type,
                    artifact_id=record.id,
                    owner_id=owner_id or principal.user_id,
                    person=_person(principal),
                    email=member_email(session, workspace_id, owner_id or principal.user_id),
                    invited_by=principal.user_id,
                )

            _audit_write(session, request, spec, record, principal, "create", None)
            if operation.client_ref is not None:
                created_refs[operation.client_ref] = record.id
            results.append(
                BatchResultItem(
                    index=index,
                    op="create",
                    collection=spec.path,
                    id=record.id,
                    version=int(record.version),
                    client_ref=operation.client_ref,
                )
            )
            continue

        record_id = operation.id
        if record_id is None:
            # _validate_batch rejects this before any write; keep the invariant local.
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "Update and delete operations require an id.",
            )

        record = _get_record(
            session,
            spec,
            workspace_id,
            record_id,
            for_update=True,
        )
        _reject_immutable(record, spec)
        expected = parse_if_match(operation.if_match)
        require_version(int(record.version), expected, _current_body(record, spec))

        if operation.op == "update":
            resolved = _resolve_batch_values(operation.data or {}, created_refs, placeholders=False)
            values = _map_write_fields(
                _validate_payload(spec.update_model, resolved).model_dump(exclude_unset=True),
                spec,
            )
            _validate_references(session, spec, values, workspace_id)

            before = snapshot_record(record)
            _apply_values(record, values)
            _normalize_status(record)
            record.updated_by = principal.user_id
            record.version = int(record.version) + 1

            session.flush()
            session.refresh(record)
            _audit_write(session, request, spec, record, principal, "update", before)
            results.append(
                BatchResultItem(
                    index=index,
                    op="update",
                    collection=spec.path,
                    id=record.id,
                    version=int(record.version),
                    client_ref=operation.client_ref,
                )
            )
            continue

        # delete
        before = snapshot_record(record)
        artifact = _serialize_artifact(record, spec) if spec.create_trash else {}
        now = datetime.now(UTC)
        record.deleted_at = now
        record.deleted_by = principal.user_id
        record.version = int(record.version) + 1

        if spec.create_trash:
            _create_trash_item(session, spec, record, principal, workspace_id, artifact)

        session.flush()
        session.refresh(record)
        _audit_write(session, request, spec, record, principal, "delete", before)
        results.append(
            BatchResultItem(
                index=index,
                op="delete",
                collection=spec.path,
                id=record.id,
                version=int(record.version),
                client_ref=operation.client_ref,
            )
        )

    return results


def build_batch_router() -> APIRouter:
    """Build the atomic multi-record mutation endpoint.

    One request, one transaction, one idempotency key. The endpoint never
    claims that independent HTTP calls are atomic: callers must use this route
    to obtain all-or-nothing behaviour.
    """
    router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Batch mutations"])

    @router.post(
        "/batch-mutations",
        response_model=BatchResponse,
        status_code=200,
        summary="Apply an ordered batch of mutations atomically",
        description=(
            "Validates and applies every operation inside one database transaction. "
            "Creates may reference an earlier create in the same batch with "
            '`{"$ref": "<clientRef>"}`. The Idempotency-Key covers the whole batch.'
        ),
    )
    def batch_mutations(
        request: Request,
        payload: BatchRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        workspace_id: UUID = Depends(require_workspace),
        principal: Principal = Depends(get_principal),
        session: Session = Depends(get_session),
    ) -> Any:
        key_row, replay = begin_idempotent(
            session,
            principal,
            idempotency_key,
            request.method,
            request.url.path,
            payload.model_dump(by_alias=True, mode="json"),
        )
        if replay is not None:
            return _replay_response(replay)

        specs = _validate_batch(payload.operations)
        results = _apply_batch(
            session,
            request,
            principal,
            workspace_id,
            payload.operations,
            specs,
        )
        body = BatchResponse(results=results)

        if key_row is not None:
            complete_idempotent(
                key_row,
                200,
                body.model_dump(by_alias=True, mode="json"),
                {},
            )

        session.commit()
        return body

    return router


def register_resource_routers(router: APIRouter) -> None:
    """Register every WP-4 collection on the versioned API router."""
    for spec in RESOURCE_SPECS:
        router.include_router(build_resource_router(spec))
    router.include_router(build_batch_router())


__all__ = [
    "RESOURCE_SPECS",
    "PaginatedResponse",
    "ResourceSpec",
    "build_resource_router",
    "register_resource_routers",
]
