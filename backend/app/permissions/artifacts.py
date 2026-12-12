"""Artifact resolution and effective-permission helpers for WP-7.

The collaboration API never trusts a caller-supplied workspace, role, or owner.
It resolves the artifact inside the principal's tenant, looks up the person's
share grant, and intersects it with the workspace role. The helpers here are
also used by the resource routers to materialize the owner share on creation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.identity.principal import Principal
from app.models.collaboration import ReviewRequest, Share
from app.models.graph import GraphNode
from app.models.identity import WorkspaceMember
from app.models.knowledge import Notebook, NotebookEntry
from app.models.projects import Project
from app.models.reasoning import (
    Experiment,
    ExperimentRun,
    Hypothesis,
    ResearchDecision,
)
from app.permissions import (
    COMMENT_ARTIFACT_TYPES,
    SHARE_ARTIFACT_TYPES,
    Permission,
    effective_permissions,
    workspace_permissions,
)

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def _plain(value: str | None, limit: int = 900) -> str:
    if not value:
        return ""
    text = _TAG_RE.sub(" ", value)
    return _SPACE_RE.sub(" ", text).strip()[:limit]


def _not_found(artifact_type: str) -> AppError:
    label = artifact_type.replace("_", " ").title()
    return AppError(ErrorCode.NOT_FOUND, f"{label} not found.")


def _forbidden(permission: Permission) -> AppError:
    return AppError(
        ErrorCode.FORBIDDEN,
        f"You do not have permission to perform this action ({permission.value}).",
    )


@dataclass(frozen=True, slots=True)
class ResolvedArtifact:
    """One shareable or reviewable artifact resolved inside a workspace."""

    artifact_type: str
    artifact_id: UUID
    label: str
    project_id: UUID | None
    owner_id: UUID | None
    preview: str
    record: Any


@dataclass(frozen=True, slots=True)
class CommentTarget:
    """A comment target plus the artifact that authorizes access to it.

    ``access_type``/``access_id`` point at a shareable artifact when one exists.
    A bare graph node has no owning project, so access falls back to the
    workspace-role permission only.
    """

    artifact_type: str
    artifact_id: UUID
    label: str
    project_id: UUID | None
    access_type: str | None
    access_id: UUID | None


def _artifact_statement(model: Any, workspace_id: UUID, artifact_id: UUID) -> Any:
    return select(model).where(
        model.id == artifact_id,
        model.workspace_id == workspace_id,
        model.deleted_at.is_(None),
    )


def resolve_artifact(
    session: Session,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
) -> ResolvedArtifact:
    """Resolve a project, notebook, experiment, or decision inside the tenant."""
    if artifact_type not in SHARE_ARTIFACT_TYPES:
        raise AppError(ErrorCode.BAD_REQUEST, "Unsupported artifact type.")

    if artifact_type == "project":
        record = session.execute(
            _artifact_statement(Project, workspace_id, artifact_id)
        ).scalar_one_or_none()
        if record is None:
            raise _not_found(artifact_type)
        return ResolvedArtifact(
            artifact_type=artifact_type,
            artifact_id=record.id,
            label=record.title,
            project_id=record.id,
            owner_id=record.owner_id,
            preview=_plain(record.description),
            record=record,
        )

    if artifact_type == "notebook":
        record = session.execute(
            _artifact_statement(Notebook, workspace_id, artifact_id)
        ).scalar_one_or_none()
        if record is None:
            raise _not_found(artifact_type)
        entry = session.execute(
            select(NotebookEntry)
            .where(
                NotebookEntry.notebook_id == record.id,
                NotebookEntry.workspace_id == workspace_id,
                NotebookEntry.deleted_at.is_(None),
            )
            .order_by(NotebookEntry.position, NotebookEntry.entry_created_at)
            .limit(1)
        ).scalar_one_or_none()
        preview = _plain(entry.content_html) if entry is not None else _plain(record.description)
        return ResolvedArtifact(
            artifact_type=artifact_type,
            artifact_id=record.id,
            label=record.title,
            project_id=record.project_id,
            owner_id=record.author_id,
            preview=preview or _plain(record.description),
            record=record,
        )

    if artifact_type == "experiment":
        record = session.execute(
            _artifact_statement(Experiment, workspace_id, artifact_id)
        ).scalar_one_or_none()
        if record is None:
            raise _not_found(artifact_type)
        preview = "\n\n".join(
            part for part in (_plain(record.description), _plain(record.notes)) if part
        )
        return ResolvedArtifact(
            artifact_type=artifact_type,
            artifact_id=record.id,
            label=record.title,
            project_id=record.project_id,
            owner_id=record.owner_id,
            preview=preview,
            record=record,
        )

    record = session.execute(
        _artifact_statement(ResearchDecision, workspace_id, artifact_id)
    ).scalar_one_or_none()
    if record is None:
        raise _not_found(artifact_type)
    preview = f"Context\n{_plain(record.context)}\n\nDecision\n{_plain(record.decision)}"
    return ResolvedArtifact(
        artifact_type=artifact_type,
        artifact_id=record.id,
        label=record.title,
        project_id=record.project_id,
        owner_id=record.owner_id,
        preview=preview,
        record=record,
    )


def resolve_comment_target(
    session: Session,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
) -> CommentTarget:
    """Resolve any supported comment target and the artifact that authorizes it."""
    if artifact_type not in COMMENT_ARTIFACT_TYPES:
        raise AppError(ErrorCode.BAD_REQUEST, "Unsupported artifact type.")

    if artifact_type in SHARE_ARTIFACT_TYPES:
        artifact = resolve_artifact(session, workspace_id, artifact_type, artifact_id)
        return CommentTarget(
            artifact_type=artifact_type,
            artifact_id=artifact.artifact_id,
            label=artifact.label,
            project_id=artifact.project_id,
            access_type=artifact.artifact_type,
            access_id=artifact.artifact_id,
        )

    if artifact_type == "review":
        review = session.execute(
            select(ReviewRequest).where(
                ReviewRequest.id == artifact_id,
                ReviewRequest.workspace_id == workspace_id,
                ReviewRequest.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if review is None:
            raise _not_found("review")
        return CommentTarget(
            artifact_type="review",
            artifact_id=review.id,
            label=review.artifact_label,
            project_id=review.project_id,
            access_type=review.artifact_type,
            access_id=review.artifact_id,
        )

    # Graph-node comments can target a node row or a domain record by id.
    graph_node = session.execute(
        _artifact_statement(GraphNode, workspace_id, artifact_id)
    ).scalar_one_or_none()
    if graph_node is not None:
        metadata = graph_node.metadata_json or {}
        raw_project = metadata.get("projectId") or metadata.get("project_id")
        project_id: UUID | None = None
        if isinstance(raw_project, str):
            try:
                project_id = UUID(raw_project)
            except ValueError:
                project_id = None
        return CommentTarget(
            artifact_type="graph_node",
            artifact_id=graph_node.id,
            label=graph_node.label,
            project_id=project_id,
            access_type="project" if project_id is not None else None,
            access_id=project_id,
        )

    experiment = session.execute(
        _artifact_statement(Experiment, workspace_id, artifact_id)
    ).scalar_one_or_none()
    if experiment is not None:
        return CommentTarget(
            artifact_type="graph_node",
            artifact_id=experiment.id,
            label=experiment.title,
            project_id=experiment.project_id,
            access_type="experiment",
            access_id=experiment.id,
        )

    decision = session.execute(
        _artifact_statement(ResearchDecision, workspace_id, artifact_id)
    ).scalar_one_or_none()
    if decision is not None:
        return CommentTarget(
            artifact_type="graph_node",
            artifact_id=decision.id,
            label=decision.title,
            project_id=decision.project_id,
            access_type="decision",
            access_id=decision.id,
        )

    hypothesis = session.execute(
        _artifact_statement(Hypothesis, workspace_id, artifact_id)
    ).scalar_one_or_none()
    if hypothesis is not None:
        return CommentTarget(
            artifact_type="graph_node",
            artifact_id=hypothesis.id,
            label=hypothesis.statement[:300],
            project_id=hypothesis.project_id,
            access_type="project",
            access_id=hypothesis.project_id,
        )

    experiment_run = session.execute(
        _artifact_statement(ExperimentRun, workspace_id, artifact_id)
    ).scalar_one_or_none()
    if experiment_run is not None:
        return CommentTarget(
            artifact_type="graph_node",
            artifact_id=experiment_run.id,
            label=experiment_run.label or str(experiment_run.run_number),
            project_id=experiment_run.project_id,
            access_type="project",
            access_id=experiment_run.project_id,
        )

    raise _not_found("graph node")


def member_person(
    session: Session,
    workspace_id: UUID,
    person_id: UUID,
) -> tuple[dict[str, Any], str | None]:
    """Return an active workspace member's person snapshot and email."""
    member = session.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == person_id,
            WorkspaceMember.status == "active",
            WorkspaceMember.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if member is None:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Choose an active workspace member.")
    person = {
        "id": str(member.user_id),
        "name": member.name,
        "initials": member.initials,
        "role": member.role,
        "color": member.avatar_color,
    }
    return person, member.email


def member_email(session: Session, workspace_id: UUID, person_id: UUID) -> str | None:
    """Return a member's email when a membership row exists."""
    return session.execute(
        select(WorkspaceMember.email).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == person_id,
            WorkspaceMember.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def find_share(
    session: Session,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
    person_id: UUID,
) -> Share | None:
    """Return one person's share for an artifact inside the workspace."""
    return session.execute(
        select(Share).where(
            Share.workspace_id == workspace_id,
            Share.artifact_type == artifact_type,
            Share.artifact_id == artifact_id,
            Share.person_id == person_id,
            Share.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def share_role_for(
    session: Session,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
    person_id: UUID,
) -> str | None:
    """Return the person's share role, or ``None`` when they have no grant."""
    share = find_share(session, workspace_id, artifact_type, artifact_id, person_id)
    return share.role if share is not None else None


def accessible_artifact_keys(
    session: Session,
    workspace_id: UUID,
    person_id: UUID,
) -> set[tuple[str, UUID]]:
    """Return every artifact the person holds a share on."""
    rows = session.execute(
        select(Share.artifact_type, Share.artifact_id).where(
            Share.workspace_id == workspace_id,
            Share.person_id == person_id,
            Share.deleted_at.is_(None),
        )
    ).all()
    return {(row[0], row[1]) for row in rows if row[0] in SHARE_ARTIFACT_TYPES}


def require_workspace_permission(principal: Principal, permission: Permission) -> None:
    """Require a workspace-role permission without an artifact grant."""
    if permission not in workspace_permissions(principal.role):
        raise _forbidden(permission)


def require_resolved_permission(
    session: Session,
    principal: Principal,
    artifact: ResolvedArtifact,
    permission: Permission,
) -> None:
    """Require the effective permission on an already-resolved artifact."""
    share_role = share_role_for(
        session,
        principal.workspace_id,
        artifact.artifact_type,
        artifact.artifact_id,
        principal.user_id,
    )
    if permission not in effective_permissions(principal.role, share_role):
        raise _forbidden(permission)


def require_artifact_permission(
    session: Session,
    principal: Principal,
    artifact_type: str,
    artifact_id: UUID,
    permission: Permission,
) -> ResolvedArtifact:
    """Resolve an artifact and require the effective permission on it."""
    artifact = resolve_artifact(session, principal.workspace_id, artifact_type, artifact_id)
    require_resolved_permission(session, principal, artifact, permission)
    return artifact


def require_comment_permission(
    session: Session,
    principal: Principal,
    target: CommentTarget,
    permission: Permission,
) -> None:
    """Require effective permission for a comment target.

    Shareable targets require the workspace role intersected with the share
    role. Targets without an owning project (bare graph nodes) fall back to the
    workspace role, because they are workspace-level graph entities.
    """
    if target.access_type is not None and target.access_id is not None:
        require_artifact_permission(
            session,
            principal,
            target.access_type,
            target.access_id,
            permission,
        )
        return
    require_workspace_permission(principal, permission)


def owner_share_count(
    session: Session,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
) -> int:
    """Count the owner grants on one artifact."""
    return int(
        session.execute(
            select(func.count())
            .select_from(Share)
            .where(
                Share.workspace_id == workspace_id,
                Share.artifact_type == artifact_type,
                Share.artifact_id == artifact_id,
                Share.role == "owner",
                Share.deleted_at.is_(None),
            )
        ).scalar_one()
    )


def ensure_owner_share(
    session: Session,
    *,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
    owner_id: UUID | None,
    person: dict[str, Any],
    email: str | None = None,
    invited_by: UUID | None = None,
) -> Share | None:
    """Materialize the artifact owner's owner share once.

    Called from the resource create handlers, so the share list always shows
    the real owner without inventing a second permission system. No audit event
    is emitted for this derived row; WP-6 requires exactly one event per
    generated write.
    """
    if owner_id is None:
        return None
    existing = find_share(session, workspace_id, artifact_type, artifact_id, owner_id)
    if existing is not None:
        return existing

    share = Share(
        workspace_id=workspace_id,
        artifact_type=artifact_type,
        artifact_id=artifact_id,
        person_id=owner_id,
        person=person,
        email=email,
        role="owner",
        invited_by=invited_by or owner_id,
        created_by=owner_id,
        updated_by=owner_id,
    )
    session.add(share)
    session.flush()
    return share


__all__ = [
    "CommentTarget",
    "ResolvedArtifact",
    "accessible_artifact_keys",
    "ensure_owner_share",
    "find_share",
    "member_email",
    "member_person",
    "owner_share_count",
    "require_artifact_permission",
    "require_comment_permission",
    "require_resolved_permission",
    "require_workspace_permission",
    "resolve_artifact",
    "resolve_comment_target",
    "share_role_for",
]
