"""Declarative mapping from v8 backup collections to server tables.

Every collection in a complete v8 workspace backup is either mapped to a target
table or explicitly excluded with a recorded reason. A mapping names the source
field for each direct column, the reference columns resolved through ``id_map``,
and the embedded person snapshots preserved as JSONB.

Rows are built with database column names (not ORM attribute names) because the
loader uses ``insert()`` directly, matching the WP-8 restore path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models.activity import ActivityEvent, Notification, ResearchLogEntry
from app.models.collaboration import (
    Comment,
    ReviewRequest,
    Share,
    ShareInvitation,
    ShareLink,
)
from app.models.data_jobs import ExportJob, ImportJob
from app.models.graph import GraphEdge, GraphNode
from app.models.identity import MemberInvitation, WorkspaceMember
from app.models.integrations import (
    ApiKey,
    Integration,
    IntegrationExternalRecord,
    IntegrationSyncJob,
    Webhook,
    WebhookDelivery,
)
from app.models.knowledge import (
    Citation,
    Folder,
    Notebook,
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

# Matches ``FULL_BACKUP_COLLECTIONS`` in src/features/settings/backup-schema.ts.
# The order is the order the frontend writes collections into the payload.
FULL_BACKUP_COLLECTIONS: tuple[str, ...] = (
    "projects",
    "tasks",
    "milestones",
    "notebooks",
    "papers",
    "files",
    "folders",
    "experiments",
    "experimentRuns",
    "hypotheses",
    "evidence",
    "decisions",
    "snapshots",
    "versions",
    "graphNodes",
    "graphEdges",
    "citations",
    "comments",
    "reviews",
    "shares",
    "shareLinks",
    "shareInvitations",
    "activity",
    "researchLog",
    "notifications",
    "trash",
    "members",
    "memberInvitations",
    "templates",
    "integrations",
    "integrationSyncJobs",
    "integrationExternalRecords",
    "apiKeys",
    "webhooks",
    "webhookDeliveries",
    "importJobs",
    "exportJobs",
    "backupManifests",
)

# Collections that are deliberately not loaded into domain tables. They are
# still counted and listed in the signed report so no source record vanishes
# without an explanation.
EXCLUDED_COLLECTIONS: dict[str, str] = {
    "analytics": "Derived dashboard series; not part of a workspace backup payload.",
    "user": "Account identity is provisioned by the identity system, not restored from content.",
    "workspace": (
        "The workspace root is represented by the backup manifest and the staging workspace."
    ),
    "preferences": "Per-browser preferences; not portable workspace content.",
    "backupManifests": (
        "Artifact bookkeeping for the exported file. A manifest refers to the export job that "
        "created the file, which is not present inside its own payload, so loading it would "
        "invent a missing foreign key. The source manifest is preserved in the signed ETL report."
    ),
}

# Artifact types used by nested references. ``dataset`` is a file record and
# ``graph_node``/``review`` are used by collaboration comments.
ARTIFACT_COLLECTIONS: dict[str, str] = {
    "project": "projects",
    "task": "tasks",
    "notebook": "notebooks",
    "paper": "papers",
    "file": "files",
    "files": "files",
    "milestone": "milestones",
    "experiment": "experiments",
    "hypothesis": "hypotheses",
    "decision": "decisions",
    "dataset": "files",
    "graph_node": "graphNodes",
    "review": "reviews",
    "document": "documents",
}

# Artifact types that are snapshotted in Trash. The snapshot itself is kept
# byte-for-byte; only the live ``artifact_id`` pointer is mapped when possible.
TRASH_ARTIFACT_COLLECTIONS: dict[str, str] = {
    "project": "projects",
    "notebook": "notebooks",
    "experiment": "experiments",
    "decision": "decisions",
    "paper": "papers",
    "file": "files",
    "task": "tasks",
    "hypothesis": "hypotheses",
}


@dataclass(frozen=True, slots=True)
class CollectionMapping:
    """One source collection and the target table it loads into."""

    source: str
    model: Any
    target: str
    order: int
    # Target database column -> source field for scalar/JSON/array values.
    direct: dict[str, str] = field(default_factory=dict)
    # Target foreign-key column -> (source field, source collection).
    references: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Target foreign-key column -> (source person field, snapshot column).
    people: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Reference columns that cannot be null; an unresolved value quarantines
    # the source record instead of writing a dangling foreign key.
    required_references: frozenset[str] = frozenset()
    # Some source collections (for example graph edges) may legitimately point
    # at namespaced artifacts that were never persisted. Their unresolved rows
    # are quarantined as warnings instead of failing the whole migration.
    allow_unresolved_references: bool = False
    # Optional self-reference column and its source field.
    self_reference: str | None = None
    # Source field used for created_at/updated_at. Missing values fall back to
    # the migration clock (or addedAt/uploadedAt for collections that only have
    # one lifecycle timestamp).
    created_source: str = "createdAt"
    updated_source: str = "updatedAt"
    # Extra source keys consumed by collection-specific transforms.
    extra_consumed: tuple[str, ...] = ()
    # A short explanation of the transform, used in the report.
    notes: str = ""


MAPPINGS: tuple[CollectionMapping, ...] = (
    CollectionMapping(
        "projects",
        Project,
        "projects",
        10,
        direct={
            "title": "title",
            "description": "description",
            "objectives": "objectives",
            "status": "status",
            "progress": "progress",
            "tags": "tags",
            "start_date": "startDate",
            "target_date": "targetDate",
            "accent": "accent",
        },
        people={"owner_id": ("owner", "owner_person")},
        extra_consumed=("members",),
        notes="Embedded project members become project_members rows; owner snapshot is kept.",
    ),
    CollectionMapping(
        "milestones",
        Milestone,
        "milestones",
        20,
        direct={
            "title": "title",
            "description": "description",
            "due_date": "dueDate",
            "status": "status",
            "progress": "progress",
        },
        references={"project_id": ("projectId", "projects")},
        required_references=frozenset({"project_id"}),
        notes="Milestones carry no source timestamps; audit timestamps use the migration clock.",
    ),
    CollectionMapping(
        "hypotheses",
        Hypothesis,
        "hypotheses",
        30,
        direct={
            "research_question": "researchQuestion",
            "statement": "statement",
            "status": "status",
        },
        references={"project_id": ("projectId", "projects")},
        people={"owner_id": ("owner", "owner_person")},
        required_references=frozenset({"project_id"}),
    ),
    CollectionMapping(
        "experiments",
        Experiment,
        "experiments",
        40,
        direct={
            "title": "title",
            "description": "description",
            "status": "status",
            "parameters": "parameters",
            "notes": "notes",
            "artifact_refs": "artifactRefs",
        },
        references={
            "project_id": ("projectId", "projects"),
            "hypothesis_id": ("hypothesisId", "hypotheses"),
        },
        people={"owner_id": ("owner", "owner_person")},
        required_references=frozenset({"project_id"}),
        extra_consumed=("artifactRefs",),
        notes="artifactRefs ids are rewritten to server ids; parameter ids are preserved in JSONB.",
    ),
    CollectionMapping(
        "experimentRuns",
        ExperimentRun,
        "experiment_runs",
        50,
        direct={
            "run_number": "runNumber",
            "label": "label",
            "status": "status",
            "parameters": "parameters",
            "logs": "logs",
            "artifact_refs": "artifactRefs",
            "started_at": "startedAt",
            "ended_at": "endedAt",
            "duration_seconds": "durationSeconds",
        },
        references={
            "experiment_id": ("experimentId", "experiments"),
            "project_id": ("projectId", "projects"),
        },
        required_references=frozenset({"experiment_id", "project_id"}),
        extra_consumed=("artifactRefs",),
    ),
    CollectionMapping(
        "snapshots",
        ResearchSnapshot,
        "snapshots",
        60,
        direct={
            "label": "label",
            "description": "description",
            "manifest": "manifest",
            "doi": "doi",
        },
        references={"project_id": ("projectId", "projects")},
        required_references=frozenset({"project_id"}),
        extra_consumed=("manifest",),
        notes="Snapshot manifest artifactId/projectId values are rewritten to server ids.",
    ),
    CollectionMapping(
        "decisions",
        ResearchDecision,
        "decisions",
        65,
        direct={
            "title": "title",
            "context": "context",
            "decision": "decision",
            "alternatives": "alternatives",
            "artifacts": "artifacts",
            "status": "status",
        },
        references={"project_id": ("projectId", "projects")},
        people={"owner_id": ("owner", "owner_person")},
        required_references=frozenset({"project_id"}),
        extra_consumed=("artifacts",),
        notes="Alternative ids stay in JSONB; artifact reference ids are rewritten.",
    ),
    CollectionMapping(
        "folders",
        Folder,
        "folders",
        70,
        direct={
            "name": "name",
        },
        references={"project_id": ("projectId", "projects")},
        self_reference="parent_id",
        extra_consumed=("parentId",),
        notes="parentId is a self-reference and is deferred until all folders exist.",
    ),
    CollectionMapping(
        "papers",
        Paper,
        "papers",
        75,
        direct={
            "title": "title",
            "authors": "authors",
            "year": "year",
            "journal": "journal",
            "doi": "doi",
            "abstract": "abstract",
            "tags": "tags",
            "read_status": "readStatus",
            "favorite": "favorite",
            "citations": "citations",
            "added_at": "addedAt",
            "notes": "notes",
            "url": "url",
            "citation": "citation",
            "external_id": "externalId",
            "provenance": "provenance",
        },
        references={"project_id": ("projectId", "projects")},
        created_source="addedAt",
        updated_source="addedAt",
    ),
    CollectionMapping(
        "notebooks",
        Notebook,
        "notebooks",
        80,
        direct={
            "title": "title",
            "description": "description",
            "tags": "tags",
            "favorite": "favorite",
        },
        references={"project_id": ("projectId", "projects")},
        people={"author_id": ("author", "author_person")},
        extra_consumed=("entries",),
        notes="Embedded entries become notebook_entries rows with id_map aliases.",
    ),
    CollectionMapping(
        "files",
        ResearchFile,
        "files",
        90,
        direct={
            "name": "name",
            "kind": "kind",
            "size": "size",
            "uploaded_at": "uploadedAt",
            "starred": "starred",
            "description": "description",
            "provenance": "provenance",
        },
        references={
            "folder_id": ("folderId", "folders"),
            "project_id": ("projectId", "projects"),
        },
        people={"uploaded_by_id": ("uploadedBy", "uploaded_by_person")},
        created_source="uploadedAt",
        updated_source="uploadedAt",
    ),
    CollectionMapping(
        "tasks",
        Task,
        "tasks",
        95,
        direct={
            "title": "title",
            "description": "description",
            "status": "status",
            "priority": "priority",
            "due_date": "dueDate",
            "tags": "tags",
            "completed_at": "completedAt",
        },
        references={
            "project_id": ("projectId", "projects"),
            "milestone_id": ("milestoneId", "milestones"),
        },
        people={"assignee_id": ("assignee", "assignee_person")},
        self_reference="parent_task_id",
        extra_consumed=("parentTaskId",),
        notes="parentTaskId is a self-reference and is deferred until all tasks exist.",
    ),
    CollectionMapping(
        "evidence",
        HypothesisEvidence,
        "hypothesis_evidence",
        100,
        direct={
            "stance": "stance",
            "description": "description",
            "artifact": "artifact",
        },
        references={"hypothesis_id": ("hypothesisId", "hypotheses")},
        required_references=frozenset({"hypothesis_id"}),
        extra_consumed=("artifact",),
        notes="Evidence artifact ids are rewritten; the source has no projectId.",
    ),
    CollectionMapping(
        "graphNodes",
        GraphNode,
        "graph_nodes",
        110,
        direct={
            "type": "type",
            "label": "label",
            "status": "status",
            "metadata": "metadata",
        },
        self_reference="parent_id",
        extra_consumed=("parentId", "metadata"),
        notes="metadata projectId/artifactId values are rewritten; parentId is deferred.",
    ),
    CollectionMapping(
        "graphEdges",
        GraphEdge,
        "graph_edges",
        120,
        direct={"type": "type"},
        references={
            "from_node_id": ("from", "graphNodes"),
            "to_node_id": ("to", "graphNodes"),
        },
        required_references=frozenset({"from_node_id", "to_node_id"}),
        allow_unresolved_references=True,
        notes="Source edges may point at namespaced artifacts that were never persisted; "
        "unresolvable edges are quarantined, never written with a dangling FK.",
    ),
    CollectionMapping(
        "citations",
        Citation,
        "citations",
        130,
        references={
            "from_paper_id": ("from", "papers"),
            "to_paper_id": ("to", "papers"),
        },
        required_references=frozenset({"from_paper_id", "to_paper_id"}),
        allow_unresolved_references=True,
        notes="Citations to external paper nodes are quarantined because no paper row exists.",
    ),
    CollectionMapping(
        "versions",
        ArtifactVersion,
        "artifact_versions",
        240,
        direct={
            "artifact_type": "artifactType",
            "version_number": "versionNumber",
            "label": "label",
            "summary": "summary",
            "content": "content",
            "data": "data",
        },
        people={"author_id": ("author", "author_person")},
        extra_consumed=("artifactId", "data"),
        created_source="createdAt",
        updated_source="createdAt",
        notes="artifactId is rewritten by artifactType; document snapshots receive a stable "
        "document id and are recorded in id_map.",
    ),
    CollectionMapping(
        "comments",
        Comment,
        "comments",
        140,
        direct={
            "artifact_type": "artifactType",
            "body": "body",
            "anchor": "anchor",
            "resolved": "resolved",
            "resolved_at": "resolvedAt",
        },
        references={"resolved_by": ("resolvedBy", "users")},
        people={"author_id": ("author", "author_person")},
        self_reference="parent_id",
        extra_consumed=("artifactId", "parentId"),
        notes="artifact_id and parent_id are resolved; parent is deferred.",
    ),
    CollectionMapping(
        "reviews",
        ReviewRequest,
        "reviews",
        150,
        direct={
            "artifact_type": "artifactType",
            "artifact_label": "artifactLabel",
            "message": "message",
            "due_date": "dueDate",
            "status": "status",
            "completed_at": "completedAt",
        },
        references={"project_id": ("projectId", "projects")},
        people={
            "requester_id": ("requester", "requester_person"),
            "reviewer_id": ("reviewer", "reviewer_person"),
        },
        extra_consumed=("artifactId",),
        notes="artifact_id is resolved by artifactType.",
    ),
    CollectionMapping(
        "shares",
        Share,
        "shares",
        160,
        direct={
            "artifact_type": "artifactType",
            "email": "email",
            "role": "role",
        },
        references={"invited_by": ("invitedBy", "users")},
        people={"person_id": ("person", "person")},
        extra_consumed=("artifactId", "personId"),
        notes="person snapshot is preserved; person_id is resolved by person.id.",
    ),
    CollectionMapping(
        "shareLinks",
        ShareLink,
        "share_links",
        170,
        direct={
            "artifact_type": "artifactType",
            "enabled": "enabled",
            "access": "access",
            "expires_at": "expiresAt",
        },
        extra_consumed=("artifactId", "token"),
        notes="The source has no token; a fresh random token hash is generated.",
    ),
    CollectionMapping(
        "shareInvitations",
        ShareInvitation,
        "share_invitations",
        180,
        direct={
            "artifact_type": "artifactType",
            "email": "email",
            "role": "role",
            "status": "status",
        },
        references={"invited_by": ("invitedBy", "users")},
        extra_consumed=("artifactId",),
    ),
    CollectionMapping(
        "researchLog",
        ResearchLogEntry,
        "research_log_entries",
        190,
        direct={
            "mode": "mode",
            "title": "title",
            "notes": "notes",
            "duration_minutes": "durationMinutes",
            "artifact": "artifact",
            "occurred_at": "occurredAt",
        },
        references={
            "actor_id": ("actorId", "users"),
            "project_id": ("projectId", "projects"),
        },
        extra_consumed=("artifact",),
        notes="artifact ids are rewritten; actorId resolves through the people directory.",
    ),
    CollectionMapping(
        "activity",
        ActivityEvent,
        "activity_events",
        200,
        direct={
            "category": "category",
            "action": "action",
            "target": "target",
            "detail": "detail",
            "mode": "mode",
            "artifact": "artifact",
        },
        references={
            "project_id": ("projectId", "projects"),
            "research_log_id": ("researchLogId", "researchLog"),
        },
        people={"actor_id": ("actor", "actor_person")},
        extra_consumed=("artifact",),
    ),
    CollectionMapping(
        "notifications",
        Notification,
        "notifications",
        210,
        direct={
            "kind": "kind",
            "title": "title",
            "description": "description",
            "is_read": "read",
            "href": "href",
        },
        notes="The source notification has no recipient; user_id stays NULL rather than guessing.",
    ),
    CollectionMapping(
        "trash",
        TrashItem,
        "trash_items",
        220,
        direct={
            "artifact_type": "artifactType",
            "label": "label",
            "expires_at": "expiresAt",
            "artifact": "artifact",
            "related": "related",
        },
        references={"project_id": ("projectId", "projects")},
        people={},  # deletedBy is stored as deleted_by_person below.
        created_source="deletedAt",
        updated_source="deletedAt",
        extra_consumed=("artifactId", "deletedBy", "deletedAt"),
        notes="artifact/related snapshots are preserved byte-for-byte; only the live "
        "artifact_id pointer is mapped when the artifact row exists.",
    ),
    CollectionMapping(
        "members",
        WorkspaceMember,
        "workspace_members",
        30,
        direct={
            "name": "name",
            "email": "email",
            "initials": "initials",
            "role": "role",
            "joined_at": "joinedAt",
            "status": "status",
            "avatar_color": "avatarColor",
        },
        references={"user_id": ("userId", "users")},
        required_references=frozenset({"user_id"}),
        created_source="joinedAt",
        updated_source="joinedAt",
        extra_consumed=("userId",),
        notes="Each member also creates or reuses a users row; both ids are recorded in id_map.",
    ),
    CollectionMapping(
        "memberInvitations",
        MemberInvitation,
        "member_invitations",
        185,
        direct={
            "email": "email",
            "role": "role",
            "status": "status",
            "resend_count": "resendCount",
            "last_sent_at": "lastSentAt",
        },
        references={"invited_by": ("invitedBy", "users")},
    ),
    CollectionMapping(
        "templates",
        Template,
        "templates",
        230,
        direct={
            "kind": "kind",
            "name": "name",
            "description": "description",
            "is_system": "system",
            "accent": "accent",
            "definition": "definition",
        },
        notes=(
            "System templates become global (workspace_id NULL); "
            "workspace templates stay tenant-owned."
        ),
    ),
    CollectionMapping(
        "integrations",
        Integration,
        "integrations",
        250,
        direct={
            "integration_id": "integrationId",
            "status": "status",
            "account_label": "accountLabel",
            "scopes": "scopes",
            "connected_at": "connectedAt",
            "last_error": "lastError",
            "data": "data",
        },
        references={"connected_by": ("connectedBy", "users")},
        created_source="connectedAt",
        updated_source="connectedAt",
    ),
    CollectionMapping(
        "integrationSyncJobs",
        IntegrationSyncJob,
        "integration_sync_jobs",
        260,
        direct={
            "provider_id": "providerId",
            "kind": "kind",
            "status": "status",
            "simulated": "simulated",
            "summary": "summary",
            "external_record_ids": "externalRecordIds",
            "completed_at": "completedAt",
            "error": "error",
        },
        references={"project_id": ("projectId", "projects")},
    ),
    CollectionMapping(
        "integrationExternalRecords",
        IntegrationExternalRecord,
        "integration_external_records",
        270,
        direct={
            "provider_id": "providerId",
            "kind": "kind",
            "external_id": "externalId",
            "title": "title",
            "metadata": "metadata",
            "source_url": "sourceUrl",
            "linked_at": "linkedAt",
        },
        references={
            "connection_id": ("connectionId", "integrations"),
            "sync_job_id": ("syncJobId", "integrationSyncJobs"),
            "project_id": ("projectId", "projects"),
        },
        required_references=frozenset({"connection_id", "sync_job_id"}),
        created_source="linkedAt",
        updated_source="linkedAt",
    ),
    CollectionMapping(
        "apiKeys",
        ApiKey,
        "api_keys",
        280,
        direct={
            "name": "name",
            "prefix": "prefix",
            "last_four": "lastFour",
            "scopes": "scopes",
            "revoked_at": "revokedAt",
            "expires_at": "expiresAt",
            "last_used_at": "lastUsedAt",
            "usage_count": "usageCount",
        },
        notes="key_hash stays NULL: a migrated demo key is nonfunctional until reissued.",
    ),
    CollectionMapping(
        "webhooks",
        Webhook,
        "webhooks",
        290,
        direct={
            "name": "name",
            "url": "url",
            "events": "events",
            "enabled": "enabled",
            "last_tested_at": "lastTestedAt",
            "last_test_result": "lastTestResult",
        },
    ),
    CollectionMapping(
        "webhookDeliveries",
        WebhookDelivery,
        "webhook_deliveries",
        300,
        direct={
            "event_type": "eventType",
            "status": "status",
            "response_status": "responseStatus",
            "attempt": "attempt",
            "simulated": "simulated",
            "requested_at": "requestedAt",
            "completed_at": "completedAt",
            "payload_preview": "payloadPreview",
            "error": "error",
        },
        references={"webhook_id": ("webhookId", "webhooks")},
        required_references=frozenset({"webhook_id"}),
        created_source="requestedAt",
        updated_source="completedAt",
        notes="The source has no idempotency key; the column stays NULL.",
    ),
    CollectionMapping(
        "importJobs",
        ImportJob,
        "import_jobs",
        310,
        direct={
            "source": "source",
            "file_name": "fileName",
            "status": "status",
            "mapping": "mapping",
            "records": "records",
            "summary": "summary",
            "completed_at": "completedAt",
            "overwrite_duplicates": "overwriteDuplicates",
        },
    ),
    CollectionMapping(
        "exportJobs",
        ExportJob,
        "export_jobs",
        320,
        direct={
            "scope": "scope",
            "format": "format",
            "file_name": "fileName",
            "included_collections": "includedCollections",
            "record_counts": "recordCounts",
            "bytes": "bytes",
            "checksum": "checksum",
            "simulated": "simulated",
        },
        notes="Export job history is workspace bookkeeping, retained for audit continuity.",
    ),
)

MAPPING_BY_SOURCE: dict[str, CollectionMapping] = {spec.source: spec for spec in MAPPINGS}

# Runtime insert order. Notebook entries and project members are inserted by
# their owning collection, not as top-level source collections.
INSERT_ORDER: tuple[str, ...] = tuple(
    spec.source for spec in sorted(MAPPINGS, key=lambda item: item.order)
)


def mapping_for(source: str) -> CollectionMapping:
    try:
        return MAPPING_BY_SOURCE[source]
    except KeyError as exc:
        raise KeyError(f"No ETL mapping for collection {source!r}.") from exc


def source_accounting() -> dict[str, str]:
    """Return every v8 collection and whether it is mapped or excluded."""
    result: dict[str, str] = {}
    for name in FULL_BACKUP_COLLECTIONS:
        if name in MAPPING_BY_SOURCE:
            result[name] = "mapped"
        elif name in EXCLUDED_COLLECTIONS:
            result[name] = "excluded"
        else:
            raise AssertionError(f"Collection {name!r} is neither mapped nor excluded.")
    return result


__all__ = [
    "ARTIFACT_COLLECTIONS",
    "CollectionMapping",
    "EXCLUDED_COLLECTIONS",
    "FULL_BACKUP_COLLECTIONS",
    "INSERT_ORDER",
    "MAPPINGS",
    "MAPPING_BY_SOURCE",
    "TRASH_ARTIFACT_COLLECTIONS",
    "mapping_for",
    "source_accounting",
]
