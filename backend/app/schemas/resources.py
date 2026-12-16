"""Typed DTOs for the Phase 8 WP-4 core resources.

Field names are snake_case in Python and camelCase on the wire, matching the
TypeScript models in ``src/types/index.ts``. Response models read ORM
attributes directly; request models reject server-owned fields through
``StrictRequestModel``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from app.api.requests import StrictRequestModel

ProjectStatus = Literal["active", "planning", "on-hold", "completed"]
TaskStatus = Literal["todo", "in-progress", "completed"]
TaskPriority = Literal["low", "medium", "high", "urgent"]
MilestoneStatus = Literal["upcoming", "in-progress", "at-risk", "completed"]
PaperReadStatus = Literal["unread", "reading", "read"]
FileKind = Literal["pdf", "dataset", "image", "document", "code", "spreadsheet", "archive"]
UploadStatus = Literal["completed", "metadata_only"]
ExperimentStatus = Literal["draft", "queued", "running", "succeeded", "failed"]
RunStatus = Literal["queued", "running", "succeeded", "failed"]
HypothesisStatus = Literal["proposed", "testing", "supported", "refuted"]
EvidenceStance = Literal["supports", "contradicts", "neutral"]
DecisionStatus = Literal["proposed", "accepted", "superseded"]
TemplateKind = Literal["project", "notebook", "protocol", "experiment"]
Accent = Literal["teal", "indigo", "amber", "rose", "sky"]


class ApiModel(BaseModel):
    """Base with camelCase aliases and snake_case population."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ResourceResponse(ApiModel):
    """Common audit and identity columns returned for tenant resources."""

    model_config = ConfigDict(
        from_attributes=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )

    id: UUID
    workspace_id: UUID | None = None
    created_at: datetime
    created_by: UUID | None = None
    updated_at: datetime
    updated_by: UUID | None = None
    version: int
    deleted_at: datetime | None = None
    deleted_by: UUID | None = None


class ProjectResponse(ResourceResponse):
    title: str
    description: str
    objectives: list[str]
    status: ProjectStatus
    progress: int
    tags: list[str]
    start_date: date
    target_date: date
    accent: Accent
    owner: dict[str, Any] | None = Field(
        default=None, validation_alias="owner_person", serialization_alias="owner"
    )
    members: list[dict[str, Any]] = Field(default_factory=list)


class TaskResponse(ResourceResponse):
    title: str
    description: str | None = None
    status: TaskStatus
    priority: TaskPriority
    project_id: UUID | None = None
    assignee: dict[str, Any] | None = Field(
        default=None, validation_alias="assignee_person", serialization_alias="assignee"
    )
    due_date: date | None = None
    tags: list[str]
    completed_at: datetime | None = None
    milestone_id: UUID | None = None
    parent_task_id: UUID | None = None


class MilestoneResponse(ResourceResponse):
    project_id: UUID
    title: str
    description: str
    due_date: date
    status: MilestoneStatus
    progress: int


class NotebookEntryResponse(ApiModel):
    model_config = ConfigDict(
        from_attributes=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )

    id: UUID
    notebook_id: UUID
    title: str
    content: str = Field(validation_alias="content_html", serialization_alias="content")
    order: int = Field(validation_alias="position", serialization_alias="order")
    author: dict[str, Any] | None = Field(
        default=None, validation_alias="author_person", serialization_alias="author"
    )
    created_at: datetime = Field(
        validation_alias="entry_created_at", serialization_alias="createdAt"
    )
    updated_at: datetime = Field(
        validation_alias="entry_updated_at", serialization_alias="updatedAt"
    )
    version: int


class NotebookResponse(ResourceResponse):
    title: str
    description: str
    project_id: UUID | None = None
    tags: list[str]
    favorite: bool
    author: dict[str, Any] | None = Field(
        default=None, validation_alias="author_person", serialization_alias="author"
    )
    entries: list[NotebookEntryResponse] = Field(default_factory=list)


class PaperResponse(ResourceResponse):
    title: str
    authors: list[str]
    year: int
    journal: str
    doi: str
    abstract: str
    tags: list[str]
    project_id: UUID | None = None
    read_status: PaperReadStatus
    favorite: bool
    citations: int
    added_at: datetime
    notes: str | None = None
    url: str | None = None
    citation: str | None = None
    external_id: str | None = None
    provenance: dict[str, Any] | None = None


class FolderResponse(ResourceResponse):
    name: str
    parent_id: UUID | None = None
    project_id: UUID | None = None


class ResearchFileResponse(ResourceResponse):
    name: str
    kind: FileKind
    size: int
    folder_id: UUID | None = None
    project_id: UUID | None = None
    uploaded_at: datetime
    uploaded_by: dict[str, Any] | None = Field(
        default=None,
        validation_alias="uploaded_by_person",
        serialization_alias="uploadedBy",
    )
    starred: bool
    description: str | None = None
    provenance: dict[str, Any] | None = None
    upload_status: UploadStatus = "metadata_only"
    content_type: str | None = None
    checksum_sha256: str | None = None
    storage_provider: str | None = None
    has_content: bool = False


class ExperimentResponse(ResourceResponse):
    project_id: UUID
    hypothesis_id: UUID | None = None
    title: str
    description: str
    status: ExperimentStatus
    parameters: list[dict[str, Any]]
    notes: str
    artifact_refs: list[dict[str, Any]]
    owner: dict[str, Any] | None = Field(
        default=None, validation_alias="owner_person", serialization_alias="owner"
    )


class ExperimentRunResponse(ResourceResponse):
    experiment_id: UUID
    project_id: UUID
    run_number: int
    label: str
    status: RunStatus
    parameters: list[dict[str, Any]]
    logs: str
    artifact_refs: list[dict[str, Any]]
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_seconds: int | None = None


class HypothesisResponse(ResourceResponse):
    project_id: UUID
    research_question: str
    statement: str
    status: HypothesisStatus
    owner: dict[str, Any] | None = Field(
        default=None, validation_alias="owner_person", serialization_alias="owner"
    )


class EvidenceResponse(ResourceResponse):
    hypothesis_id: UUID
    project_id: UUID | None = None
    stance: EvidenceStance
    description: str
    artifact: dict[str, Any] | None = None


class DecisionResponse(ResourceResponse):
    project_id: UUID
    title: str
    context: str
    decision: str
    alternatives: list[dict[str, Any]]
    artifacts: list[dict[str, Any]]
    status: DecisionStatus
    owner: dict[str, Any] | None = Field(
        default=None, validation_alias="owner_person", serialization_alias="owner"
    )


class SnapshotResponse(ResourceResponse):
    project_id: UUID
    label: str
    description: str
    manifest: list[dict[str, Any]]
    doi: str | None = None


class GraphNodeResponse(ResourceResponse):
    type: str
    label: str
    status: str | None = None
    parent_id: UUID | None = None
    metadata: dict[str, Any] | None = Field(
        default=None, validation_alias="metadata_json", serialization_alias="metadata"
    )


class GraphEdgeResponse(ResourceResponse):
    from_node_id: UUID
    to_node_id: UUID
    type: str


class ActivityEventResponse(ResourceResponse):
    category: str
    action: str
    target: str
    detail: str | None = None
    actor: dict[str, Any] | None = Field(
        default=None, validation_alias="actor_person", serialization_alias="actor"
    )
    project_id: UUID | None = None
    mode: str | None = None
    artifact: dict[str, Any] | None = None
    research_log_id: UUID | None = None


class ResearchLogResponse(ResourceResponse):
    actor_id: UUID | None = None
    actor: dict[str, Any] | None = Field(
        default=None, validation_alias="actor_person", serialization_alias="actor"
    )
    project_id: UUID | None = None
    mode: str
    title: str
    notes: str | None = None
    duration_minutes: int
    artifact: dict[str, Any] | None = None
    occurred_at: datetime


class NotificationResponse(ResourceResponse):
    user_id: UUID | None = None
    actor: dict[str, Any] | None = Field(
        default=None, validation_alias="actor_person", serialization_alias="actor"
    )
    kind: str
    title: str
    description: str
    read: bool = Field(validation_alias="is_read", serialization_alias="read")
    href: str | None = None


class TemplateResponse(ResourceResponse):
    kind: TemplateKind
    name: str
    description: str
    system: bool = Field(validation_alias="is_system", serialization_alias="system")
    accent: Accent
    definition: dict[str, Any]


class TrashResponse(ApiModel):
    model_config = ConfigDict(
        from_attributes=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )

    id: UUID
    workspace_id: UUID
    artifact_type: str
    artifact_id: UUID
    label: str
    project_id: UUID | None = None
    deleted_by: dict[str, Any] | None = Field(
        default=None,
        validation_alias="deleted_by_person",
        serialization_alias="deletedBy",
    )
    deleted_at: datetime = Field(validation_alias="created_at", serialization_alias="deletedAt")
    expires_at: datetime
    artifact: dict[str, Any]
    related: dict[str, Any]
    version: int


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class RequestModel(StrictRequestModel):
    """Strict write DTO with camelCase wire names."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ProjectCreate(RequestModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    objectives: list[str] = Field(default_factory=list)
    status: ProjectStatus = "planning"
    progress: int = Field(default=0, ge=0, le=100)
    tags: list[str] = Field(default_factory=list)
    start_date: date
    target_date: date
    accent: Accent = "teal"

    @model_validator(mode="after")
    def _validate_dates(self) -> ProjectCreate:
        if self.target_date < self.start_date:
            raise ValueError("targetDate must be on or after startDate")
        return self


class ProjectUpdate(RequestModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    objectives: list[str] | None = None
    status: ProjectStatus | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    tags: list[str] | None = None
    start_date: date | None = None
    target_date: date | None = None
    accent: Accent | None = None

    @model_validator(mode="after")
    def _validate_dates(self) -> ProjectUpdate:
        if (
            self.start_date is not None
            and self.target_date is not None
            and self.target_date < self.start_date
        ):
            raise ValueError("targetDate must be on or after startDate")
        return self


class TaskCreate(RequestModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    status: TaskStatus = "todo"
    priority: TaskPriority = "medium"
    project_id: UUID | None = None
    due_date: date | None = None
    tags: list[str] = Field(default_factory=list)
    milestone_id: UUID | None = None
    parent_task_id: UUID | None = None


class TaskUpdate(RequestModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    project_id: UUID | None = None
    due_date: date | None = None
    tags: list[str] | None = None
    milestone_id: UUID | None = None
    parent_task_id: UUID | None = None


class MilestoneCreate(RequestModel):
    project_id: UUID
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    due_date: date
    status: MilestoneStatus = "upcoming"
    progress: int = Field(default=0, ge=0, le=100)


class MilestoneUpdate(RequestModel):
    project_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    due_date: date | None = None
    status: MilestoneStatus | None = None
    progress: int | None = Field(default=None, ge=0, le=100)


class NotebookCreate(RequestModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    project_id: UUID | None = None
    tags: list[str] = Field(default_factory=list)
    favorite: bool = False


class NotebookUpdate(RequestModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    project_id: UUID | None = None
    tags: list[str] | None = None
    favorite: bool | None = None


class NotebookEntryCreate(RequestModel):
    notebook_id: UUID
    title: str = Field(min_length=1, max_length=300)
    content: str = ""
    order: int = Field(default=0, ge=0)


class NotebookEntryUpdate(RequestModel):
    notebook_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = None
    order: int | None = Field(default=None, ge=0)


class PaperCreate(RequestModel):
    title: str = Field(min_length=1, max_length=500)
    authors: list[str] = Field(default_factory=list)
    year: int = Field(default=0, ge=0, le=9999)
    journal: str = ""
    doi: str = ""
    abstract: str = ""
    tags: list[str] = Field(default_factory=list)
    project_id: UUID | None = None
    read_status: PaperReadStatus = "unread"
    notes: str | None = None
    url: str | None = None
    citation: str | None = None
    external_id: str | None = None
    provenance: dict[str, Any] | None = None


class PaperUpdate(RequestModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    authors: list[str] | None = None
    year: int | None = Field(default=None, ge=0, le=9999)
    journal: str | None = None
    doi: str | None = None
    abstract: str | None = None
    tags: list[str] | None = None
    project_id: UUID | None = None
    read_status: PaperReadStatus | None = None
    favorite: bool | None = None
    notes: str | None = None
    url: str | None = None
    citation: str | None = None
    external_id: str | None = None
    provenance: dict[str, Any] | None = None


class FolderCreate(RequestModel):
    name: str = Field(min_length=1, max_length=300)
    parent_id: UUID | None = None
    project_id: UUID | None = None


class FolderUpdate(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    parent_id: UUID | None = None
    project_id: UUID | None = None


class FileCreate(RequestModel):
    name: str = Field(min_length=1, max_length=500)
    kind: FileKind
    size: int = Field(default=0, ge=0)
    folder_id: UUID | None = None
    project_id: UUID | None = None
    starred: bool = False
    description: str | None = None
    provenance: dict[str, Any] | None = None


class FileUpdate(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=500)
    kind: FileKind | None = None
    size: int | None = Field(default=None, ge=0)
    folder_id: UUID | None = None
    project_id: UUID | None = None
    starred: bool | None = None
    description: str | None = None
    provenance: dict[str, Any] | None = None


class ExperimentCreate(RequestModel):
    project_id: UUID
    hypothesis_id: UUID | None = None
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    status: ExperimentStatus = "draft"
    parameters: list[dict[str, Any]] = Field(default_factory=list)
    notes: str = ""
    artifact_refs: list[dict[str, Any]] = Field(default_factory=list)


class ExperimentUpdate(RequestModel):
    project_id: UUID | None = None
    hypothesis_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    status: ExperimentStatus | None = None
    parameters: list[dict[str, Any]] | None = None
    notes: str | None = None
    artifact_refs: list[dict[str, Any]] | None = None


class ExperimentRunCreate(RequestModel):
    experiment_id: UUID
    project_id: UUID
    run_number: int = Field(ge=1)
    label: str = ""
    status: RunStatus = "queued"
    parameters: list[dict[str, Any]] = Field(default_factory=list)
    logs: str = ""
    artifact_refs: list[dict[str, Any]] = Field(default_factory=list)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_seconds: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate_times(self) -> ExperimentRunCreate:
        if self.started_at and self.ended_at and self.ended_at < self.started_at:
            raise ValueError("endedAt must be on or after startedAt")
        return self


class ExperimentRunUpdate(RequestModel):
    experiment_id: UUID | None = None
    project_id: UUID | None = None
    run_number: int | None = Field(default=None, ge=1)
    label: str | None = None
    status: RunStatus | None = None
    parameters: list[dict[str, Any]] | None = None
    logs: str | None = None
    artifact_refs: list[dict[str, Any]] | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_seconds: int | None = Field(default=None, ge=0)


class HypothesisCreate(RequestModel):
    project_id: UUID
    research_question: str = ""
    statement: str = Field(min_length=1)
    status: HypothesisStatus = "proposed"


class HypothesisUpdate(RequestModel):
    project_id: UUID | None = None
    research_question: str | None = None
    statement: str | None = Field(default=None, min_length=1)
    status: HypothesisStatus | None = None


class EvidenceCreate(RequestModel):
    hypothesis_id: UUID
    project_id: UUID | None = None
    stance: EvidenceStance = "neutral"
    description: str = ""
    artifact: dict[str, Any] | None = None


class EvidenceUpdate(RequestModel):
    hypothesis_id: UUID | None = None
    project_id: UUID | None = None
    stance: EvidenceStance | None = None
    description: str | None = None
    artifact: dict[str, Any] | None = None


class DecisionCreate(RequestModel):
    project_id: UUID
    title: str = Field(min_length=1, max_length=300)
    context: str = ""
    decision: str = ""
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    status: DecisionStatus = "proposed"


class DecisionUpdate(RequestModel):
    project_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    context: str | None = None
    decision: str | None = None
    alternatives: list[dict[str, Any]] | None = None
    artifacts: list[dict[str, Any]] | None = None
    status: DecisionStatus | None = None


class SnapshotCreate(RequestModel):
    project_id: UUID
    label: str = Field(min_length=1, max_length=300)
    description: str = ""
    manifest: list[dict[str, Any]] = Field(default_factory=list)
    doi: str | None = None


class SnapshotUpdate(RequestModel):
    project_id: UUID | None = None
    label: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    manifest: list[dict[str, Any]] | None = None
    doi: str | None = None


class GraphNodeCreate(RequestModel):
    type: str = Field(min_length=1, max_length=30)
    label: str = Field(min_length=1, max_length=300)
    status: str | None = None
    parent_id: UUID | None = None
    metadata: dict[str, Any] | None = None


class GraphNodeUpdate(RequestModel):
    type: str | None = Field(default=None, min_length=1, max_length=30)
    label: str | None = Field(default=None, min_length=1, max_length=300)
    status: str | None = None
    parent_id: UUID | None = None
    metadata: dict[str, Any] | None = None


class GraphEdgeCreate(RequestModel):
    from_node_id: UUID
    to_node_id: UUID
    type: str = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _reject_self_loop(self) -> GraphEdgeCreate:
        if self.from_node_id == self.to_node_id:
            raise ValueError("A graph edge cannot connect a node to itself")
        return self


class GraphEdgeUpdate(RequestModel):
    from_node_id: UUID | None = None
    to_node_id: UUID | None = None
    type: str | None = Field(default=None, min_length=1, max_length=30)


class ActivityCreate(RequestModel):
    category: str = Field(min_length=1, max_length=30)
    action: str = Field(min_length=1, max_length=60)
    target: str = Field(min_length=1, max_length=300)
    detail: str | None = None
    project_id: UUID | None = None
    mode: str | None = None
    artifact: dict[str, Any] | None = None
    research_log_id: UUID | None = None


class ActivityUpdate(RequestModel):
    category: str | None = Field(default=None, min_length=1, max_length=30)
    action: str | None = Field(default=None, min_length=1, max_length=60)
    target: str | None = Field(default=None, min_length=1, max_length=300)
    detail: str | None = None
    project_id: UUID | None = None
    mode: str | None = None
    artifact: dict[str, Any] | None = None
    research_log_id: UUID | None = None


class ResearchLogCreate(RequestModel):
    project_id: UUID | None = None
    mode: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=300)
    notes: str | None = None
    duration_minutes: int = Field(default=0, ge=0)
    artifact: dict[str, Any] | None = None
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ResearchLogUpdate(RequestModel):
    project_id: UUID | None = None
    mode: str | None = Field(default=None, min_length=1, max_length=20)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    notes: str | None = None
    duration_minutes: int | None = Field(default=None, ge=0)
    artifact: dict[str, Any] | None = None
    occurred_at: datetime | None = None


class NotificationCreate(RequestModel):
    user_id: UUID | None = None
    kind: str = Field(min_length=1, max_length=30)
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    read: bool = Field(default=False, validation_alias="is_read", serialization_alias="read")
    href: str | None = None


class NotificationUpdate(RequestModel):
    kind: str | None = Field(default=None, min_length=1, max_length=30)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    read: bool | None = Field(default=None, validation_alias="is_read", serialization_alias="read")
    href: str | None = None


class TemplateCreate(RequestModel):
    kind: TemplateKind
    name: str = Field(min_length=1, max_length=300)
    description: str = ""
    accent: Accent = "teal"
    definition: dict[str, Any] = Field(default_factory=dict)


class TemplateUpdate(RequestModel):
    kind: TemplateKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    accent: Accent | None = None
    definition: dict[str, Any] | None = None


__all__ = [
    "ActivityCreate",
    "ActivityEventResponse",
    "ActivityUpdate",
    "DecisionCreate",
    "DecisionResponse",
    "DecisionUpdate",
    "EvidenceCreate",
    "EvidenceResponse",
    "EvidenceUpdate",
    "ExperimentCreate",
    "ExperimentResponse",
    "ExperimentRunCreate",
    "ExperimentRunResponse",
    "ExperimentRunUpdate",
    "ExperimentUpdate",
    "FileCreate",
    "FileUpdate",
    "FolderCreate",
    "FolderResponse",
    "FolderUpdate",
    "GraphEdgeCreate",
    "GraphEdgeResponse",
    "GraphEdgeUpdate",
    "GraphNodeCreate",
    "GraphNodeResponse",
    "GraphNodeUpdate",
    "HypothesisCreate",
    "HypothesisResponse",
    "HypothesisUpdate",
    "MilestoneCreate",
    "MilestoneResponse",
    "MilestoneUpdate",
    "NotebookCreate",
    "NotebookEntryCreate",
    "NotebookEntryResponse",
    "NotebookEntryUpdate",
    "NotebookResponse",
    "NotebookUpdate",
    "NotificationCreate",
    "NotificationResponse",
    "NotificationUpdate",
    "PaperCreate",
    "PaperResponse",
    "PaperUpdate",
    "ProjectCreate",
    "ProjectResponse",
    "ProjectUpdate",
    "ResearchFileResponse",
    "ResearchLogCreate",
    "ResearchLogResponse",
    "ResearchLogUpdate",
    "SnapshotCreate",
    "SnapshotResponse",
    "SnapshotUpdate",
    "TaskCreate",
    "TaskResponse",
    "TaskUpdate",
    "TemplateCreate",
    "TemplateResponse",
    "TemplateUpdate",
    "TrashResponse",
]
