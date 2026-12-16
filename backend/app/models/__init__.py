"""ORM models for the Phase 8 schema.

Importing this package registers every table with ``Base.metadata`` so Alembic
autogenerate and application code see the complete schema.
"""

from __future__ import annotations

from app.models.activity import ActivityEvent, Notification, ResearchLogEntry
from app.models.assistant import (
    ResearchCitation,
    ResearchConversation,
    ResearchMessage,
    SavedResearchAnswer,
)
from app.models.audit import AuditEvent
from app.models.collaboration import (
    Comment,
    ReviewRequest,
    Share,
    ShareInvitation,
    ShareLink,
)
from app.models.common import AuditMixin, TenantMixin, uuid7
from app.models.data_jobs import BackupManifest, ExportJob, ImportJob
from app.models.graph import GraphEdge, GraphNode
from app.models.idempotency import IdempotencyKey
from app.models.identity import (
    IdMap,
    MemberInvitation,
    User,
    UserPreference,
    Workspace,
    WorkspaceMember,
)
from app.models.integrations import (
    ApiKey,
    Integration,
    IntegrationExternalRecord,
    IntegrationSyncJob,
    Webhook,
    WebhookDelivery,
)
from app.models.intelligence import (
    Dataset,
    DatasetVersion,
    DocumentAnalysis,
    DocumentAnalysisField,
    DocumentEmbedding,
    DocumentMetadata,
    DocumentPage,
    DocumentPassage,
    DocumentProcessingRun,
    DocumentReference,
    ProcessingJob,
)
from app.models.jobs import ConsumerReceipt
from app.models.knowledge import (
    Citation,
    Folder,
    Notebook,
    NotebookEntry,
    Paper,
    ResearchFile,
)
from app.models.outbox import OutboxMessage
from app.models.projects import Milestone, Project, ProjectMember, Task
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

__all__ = [
    "ResearchCitation",
    "ResearchConversation",
    "ResearchMessage",
    "SavedResearchAnswer",
    "ActivityEvent",
    "ApiKey",
    "ArtifactVersion",
    "AuditEvent",
    "AuditMixin",
    "BackupManifest",
    "Citation",
    "Comment",
    "ConsumerReceipt",
    "Dataset",
    "DatasetVersion",
    "DocumentAnalysis",
    "DocumentAnalysisField",
    "DocumentEmbedding",
    "DocumentMetadata",
    "DocumentPage",
    "DocumentPassage",
    "DocumentProcessingRun",
    "DocumentReference",
    "Experiment",
    "ExperimentRun",
    "ExportJob",
    "Folder",
    "GraphEdge",
    "GraphNode",
    "Hypothesis",
    "HypothesisEvidence",
    "IdMap",
    "IdempotencyKey",
    "ImportJob",
    "Integration",
    "IntegrationExternalRecord",
    "IntegrationSyncJob",
    "MemberInvitation",
    "Milestone",
    "Notebook",
    "NotebookEntry",
    "Notification",
    "OutboxMessage",
    "Paper",
    "ProcessingJob",
    "Project",
    "ProjectMember",
    "ResearchDecision",
    "ResearchFile",
    "ResearchLogEntry",
    "ResearchSnapshot",
    "ReviewRequest",
    "Share",
    "ShareInvitation",
    "ShareLink",
    "Task",
    "Template",
    "TenantMixin",
    "TrashItem",
    "User",
    "UserPreference",
    "Webhook",
    "WebhookDelivery",
    "Workspace",
    "WorkspaceMember",
    "uuid7",
]
