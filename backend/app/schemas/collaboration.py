"""Typed DTOs for WP-7 collaboration endpoints.

Wire names are camelCase and mirror ``src/types/index.ts``. Request models
reject unknown and server-owned fields; response models read ORM attributes.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.api.requests import StrictRequestModel

ShareArtifactType = Literal["project", "notebook", "experiment", "decision"]
ReviewArtifactType = Literal["project", "notebook", "experiment", "decision"]
CommentArtifactType = Literal[
    "project", "notebook", "experiment", "decision", "review", "graph_node"
]
ShareRole = Literal["owner", "editor", "commenter", "viewer"]
ShareLinkAccess = Literal["view", "comment"]
ReviewStatus = Literal["open", "in_review", "approved", "changes_requested"]


class CollaborationModel(StrictRequestModel):
    """Base for request payloads with camelCase population."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )


class ApiResponseModel(BaseModel):
    """Base for response payloads; server output may contain extra columns."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
        extra="ignore",
    )


class ShareResponse(ApiResponseModel):
    id: UUID
    workspace_id: UUID
    artifact_type: ShareArtifactType
    artifact_id: UUID
    person_id: UUID | None = None
    person: dict[str, Any] | None = None
    email: str | None = None
    role: ShareRole
    invited_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class ShareLinkResponse(ApiResponseModel):
    id: UUID
    workspace_id: UUID
    artifact_type: ShareArtifactType
    artifact_id: UUID
    enabled: bool
    access: ShareLinkAccess
    token: str | None = None
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ShareInvitationResponse(ApiResponseModel):
    id: UUID
    workspace_id: UUID
    artifact_type: ShareArtifactType
    artifact_id: UUID
    email: str
    role: ShareRole
    status: Literal["pending", "cancelled", "accepted"]
    invited_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class CommentAnchor(ApiResponseModel):
    entry_id: UUID
    from_position: int = Field(alias="from", serialization_alias="from")
    to: int
    quote: str


class CommentResponse(ApiResponseModel):
    id: UUID
    workspace_id: UUID
    artifact_type: CommentArtifactType
    artifact_id: UUID
    parent_id: UUID | None = None
    author: dict[str, Any] | None = Field(
        default=None,
        validation_alias="author_person",
        serialization_alias="author",
    )
    body: str
    anchor: CommentAnchor | None = None
    resolved: bool
    resolved_by: UUID | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ReviewResponse(ApiResponseModel):
    id: UUID
    workspace_id: UUID
    artifact_type: ReviewArtifactType
    artifact_id: UUID
    artifact_label: str
    project_id: UUID | None = None
    requester: dict[str, Any] | None = Field(
        default=None,
        validation_alias="requester_person",
        serialization_alias="requester",
    )
    reviewer: dict[str, Any] | None = Field(
        default=None,
        validation_alias="reviewer_person",
        serialization_alias="reviewer",
    )
    message: str
    due_date: date | None = None
    status: ReviewStatus
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ReviewPreviewResponse(ApiResponseModel):
    id: UUID
    preview: str


class ShareCreate(CollaborationModel):
    artifact_type: ShareArtifactType
    artifact_id: UUID
    person_id: UUID
    role: ShareRole


class ShareUpdate(CollaborationModel):
    role: ShareRole


class ShareLinkUpsert(CollaborationModel):
    artifact_type: ShareArtifactType
    artifact_id: UUID
    enabled: bool
    access: ShareLinkAccess
    expires_at: datetime | None = None


class ShareInvitationCreate(CollaborationModel):
    artifact_type: ShareArtifactType
    artifact_id: UUID
    email: str = Field(min_length=3, max_length=320)
    role: ShareRole


class CommentAnchorInput(CollaborationModel):
    entry_id: UUID
    from_position: int = Field(alias="from", serialization_alias="from", ge=0)
    to: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=4000)


class CommentCreate(CollaborationModel):
    artifact_type: CommentArtifactType
    artifact_id: UUID
    body: str = Field(min_length=1, max_length=20000)
    anchor: CommentAnchorInput | None = None


class CommentReply(CollaborationModel):
    body: str = Field(min_length=1, max_length=20000)


class CommentUpdate(CollaborationModel):
    body: str = Field(min_length=1, max_length=20000)


class ReviewCreate(CollaborationModel):
    artifact_type: ReviewArtifactType
    artifact_id: UUID
    reviewer_id: UUID
    message: str = Field(min_length=1, max_length=4000)
    due_date: datetime | None = None


class ReviewTransition(CollaborationModel):
    status: ReviewStatus


__all__ = [
    "CommentAnchor",
    "CommentAnchorInput",
    "CommentArtifactType",
    "CommentCreate",
    "CommentReply",
    "CommentResponse",
    "CommentUpdate",
    "ReviewArtifactType",
    "ReviewCreate",
    "ReviewPreviewResponse",
    "ReviewResponse",
    "ReviewStatus",
    "ReviewTransition",
    "ShareArtifactType",
    "ShareCreate",
    "ShareInvitationCreate",
    "ShareInvitationResponse",
    "ShareLinkAccess",
    "ShareLinkResponse",
    "ShareLinkUpsert",
    "ShareResponse",
    "ShareRole",
    "ShareUpdate",
]
