"""Sharing, invitations, links, comments, and reviews (WP-7).

Every route is workspace-scoped. Artifact content is authorized with the
effective permission (workspace role intersected with the artifact share role),
and every successful write emits exactly one audit event. ``If-Match`` protects
share, comment, and review mutations; review transitions and comment
resolve/reopen are state-validated actions.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.concurrency import parse_if_match, require_version
from app.audit.events import record_change, snapshot_record
from app.core.errors import AppError, ErrorCode, FieldError
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.models.collaboration import (
    Comment,
    ReviewRequest,
    Share,
    ShareInvitation,
    ShareLink,
)
from app.models.identity import WorkspaceMember
from app.models.knowledge import NotebookEntry
from app.permissions import (
    REVIEW_COMPLETED_STATUSES,
    Permission,
    is_review_transition_allowed,
)
from app.permissions.artifacts import (
    accessible_artifact_keys,
    find_share,
    member_person,
    owner_share_count,
    require_artifact_permission,
    require_comment_permission,
    require_workspace_permission,
    resolve_artifact,
    resolve_comment_target,
)
from app.schemas import collaboration as schemas

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Collaboration"])

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
SHARE_LINK_PREFIX = "demo_share_"


def _not_found(kind: str) -> AppError:
    return AppError(ErrorCode.NOT_FOUND, f"{kind} not found.")


def _conflict(detail: str) -> AppError:
    return AppError(ErrorCode.CONFLICT, detail)


def _validation(detail: str, field: str = "body") -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        detail,
        errors=[FieldError(field=field, code="INVALID", message=detail)],
    )


def _etag(record: Any) -> str:
    return f'"{getattr(record, "version", 1)}"'


def _body(model: Any, record: Any) -> dict[str, Any]:
    payload: dict[str, Any] = model.model_validate(record).model_dump(by_alias=True, mode="json")
    return payload


def _validate(model: Any, payload: Any) -> Any:
    if not isinstance(payload, Mapping):
        raise AppError(ErrorCode.BAD_REQUEST, "The request body must be a JSON object.")
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        errors = [
            FieldError(
                field=".".join(str(part) for part in error.get("loc", ()) if part not in {"body"})
                or "body",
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


def _principal_person(principal: Principal) -> dict[str, Any]:
    words = [word for word in principal.display_name.split() if word]
    initials = "".join(word[0].upper() for word in words[:2]) or "U"
    return {
        "id": str(principal.user_id),
        "name": principal.display_name,
        "initials": initials,
        "role": principal.role,
        "color": "#0D9488",
    }


def _audit(
    session: Session,
    request: Request,
    principal: Principal,
    *,
    action: str,
    target_type: str,
    target_id: UUID,
    project_id: UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_change(
        session,
        principal=principal,
        workspace_id=principal.workspace_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        project_id=project_id,
        before=before,
        after=after,
        metadata=metadata,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def _normalize_email(value: str) -> str:
    return value.strip().lower()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_token() -> str:
    return f"{SHARE_LINK_PREFIX}{secrets.token_hex(16)}"


def _get_share(
    session: Session, workspace_id: UUID, share_id: UUID, *, lock: bool = False
) -> Share:
    statement = select(Share).where(
        Share.id == share_id,
        Share.workspace_id == workspace_id,
        Share.deleted_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update()
    share = session.execute(statement).scalar_one_or_none()
    if share is None:
        raise _not_found("Share")
    return share


def _get_invitation(
    session: Session, workspace_id: UUID, invitation_id: UUID, *, lock: bool = False
) -> ShareInvitation:
    statement = select(ShareInvitation).where(
        ShareInvitation.id == invitation_id,
        ShareInvitation.workspace_id == workspace_id,
        ShareInvitation.deleted_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update()
    invitation = session.execute(statement).scalar_one_or_none()
    if invitation is None:
        raise _not_found("Invitation")
    return invitation


def _get_comment(
    session: Session, workspace_id: UUID, comment_id: UUID, *, lock: bool = False
) -> Comment:
    statement = select(Comment).where(
        Comment.id == comment_id,
        Comment.workspace_id == workspace_id,
        Comment.deleted_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update()
    comment = session.execute(statement).scalar_one_or_none()
    if comment is None:
        raise _not_found("Comment")
    return comment


def _get_review(
    session: Session, workspace_id: UUID, review_id: UUID, *, lock: bool = False
) -> ReviewRequest:
    statement = select(ReviewRequest).where(
        ReviewRequest.id == review_id,
        ReviewRequest.workspace_id == workspace_id,
        ReviewRequest.deleted_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update()
    review = session.execute(statement).scalar_one_or_none()
    if review is None:
        raise _not_found("Review")
    return review


def _soft_delete(record: Any, principal: Principal, now: datetime) -> None:
    record.deleted_at = now
    record.deleted_by = principal.user_id
    record.updated_by = principal.user_id
    record.version = int(record.version) + 1


def _validate_anchor(
    session: Session,
    workspace_id: UUID,
    artifact_type: str,
    artifact_id: UUID,
    anchor: schemas.CommentAnchorInput | None,
) -> dict[str, Any] | None:
    if anchor is None:
        return None
    if artifact_type != "notebook":
        raise _validation("Text anchors are only supported on notebook entries.", field="anchor")
    entry = session.execute(
        select(NotebookEntry).where(
            NotebookEntry.id == anchor.entry_id,
            NotebookEntry.notebook_id == artifact_id,
            NotebookEntry.workspace_id == workspace_id,
            NotebookEntry.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if entry is None:
        raise _validation("The anchored notebook entry no longer exists.", field="anchor.entryId")
    if anchor.from_position < 0 or anchor.to <= anchor.from_position:
        raise _validation("The selected text range is invalid.", field="anchor")
    quote = anchor.quote.strip()
    if not quote:
        raise _validation("The selected text is empty.", field="anchor.quote")
    return {
        "entryId": str(anchor.entry_id),
        "from": anchor.from_position,
        "to": anchor.to,
        "quote": quote,
    }


def _comment_can_manage(
    session: Session,
    principal: Principal,
    comment: Comment,
) -> bool:
    if comment.author_id == principal.user_id or principal.role == "owner":
        return True
    target = resolve_comment_target(
        session, principal.workspace_id, comment.artifact_type, comment.artifact_id
    )
    require_comment_permission(session, principal, target, Permission.COMMENT_MODERATE)
    return True


def _review_actor_allowed(principal: Principal, review: ReviewRequest) -> bool:
    if principal.role == "owner":
        return True
    return principal.user_id in {review.reviewer_id, review.requester_id}


def _can_read_review(
    session: Session,
    principal: Principal,
    review: ReviewRequest,
    accessible: set[tuple[str, UUID]] | None = None,
) -> bool:
    if _review_actor_allowed(principal, review):
        return True
    if accessible is None:
        accessible = accessible_artifact_keys(session, principal.workspace_id, principal.user_id)
    return (review.artifact_type, review.artifact_id) in accessible


# ---------------------------------------------------------------------------
# Shares
# ---------------------------------------------------------------------------


@router.get(
    "/shares",
    response_model=list[schemas.ShareResponse],
    summary="List artifact shares",
    description="Read-only list ordered with the owner first. Does not materialize rows.",
)
def list_shares(
    artifact_type: schemas.ShareArtifactType = Query(alias="artifactType"),
    artifact_id: UUID = Query(alias="artifactId"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[Share]:
    require_artifact_permission(
        session, principal, artifact_type, artifact_id, Permission.ARTIFACT_READ
    )
    shares = list(
        session.execute(
            select(Share).where(
                Share.workspace_id == workspace_id,
                Share.artifact_type == artifact_type,
                Share.artifact_id == artifact_id,
                Share.deleted_at.is_(None),
            )
        ).scalars()
    )
    shares.sort(
        key=lambda item: (
            0 if item.role == "owner" else 1,
            str((item.person or {}).get("name", "")).lower(),
        )
    )
    return shares


@router.get(
    "/shares/{share_id}",
    response_model=schemas.ShareResponse,
    summary="Get one share",
)
def get_share(
    response: Response,
    share_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Share:
    share = _get_share(session, workspace_id, share_id)
    require_artifact_permission(
        session, principal, share.artifact_type, share.artifact_id, Permission.ARTIFACT_READ
    )
    response.headers["ETag"] = _etag(share)
    return share


@router.post(
    "/shares",
    response_model=schemas.ShareResponse,
    status_code=201,
    summary="Grant artifact access",
)
def create_share(
    request: Request,
    response: Response,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Share:
    parsed = _validate(schemas.ShareCreate, payload)
    require_artifact_permission(
        session, principal, parsed.artifact_type, parsed.artifact_id, Permission.SHARE_MANAGE
    )
    person, email = member_person(session, workspace_id, parsed.person_id)
    if (
        find_share(
            session, workspace_id, parsed.artifact_type, parsed.artifact_id, parsed.person_id
        )
        is not None
    ):
        raise _conflict("This person already has access.")
    artifact = resolve_artifact(session, workspace_id, parsed.artifact_type, parsed.artifact_id)
    share = Share(
        workspace_id=workspace_id,
        artifact_type=parsed.artifact_type,
        artifact_id=parsed.artifact_id,
        person_id=parsed.person_id,
        person=person,
        email=email,
        role=parsed.role,
        invited_by=principal.user_id,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(share)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise _conflict("This person already has access.") from exc
    session.refresh(share)
    _audit(
        session,
        request,
        principal,
        action="share.create",
        target_type="share",
        target_id=share.id,
        project_id=artifact.project_id,
        after=snapshot_record(share),
    )
    session.commit()
    response.headers["ETag"] = _etag(share)
    response.headers["Location"] = f"{request.url.path}/{share.id}"
    return share


@router.patch(
    "/shares/{share_id}",
    response_model=schemas.ShareResponse,
    summary="Change a share role",
)
def update_share(
    request: Request,
    response: Response,
    share_id: UUID,
    payload: Any = Body(...),
    if_match: str | None = Header(default=None, alias="If-Match"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Share:
    share = _get_share(session, workspace_id, share_id, lock=True)
    require_artifact_permission(
        session, principal, share.artifact_type, share.artifact_id, Permission.SHARE_MANAGE
    )
    parsed = _validate(schemas.ShareUpdate, payload)
    expected = parse_if_match(if_match)
    require_version(int(share.version), expected, _body(schemas.ShareResponse, share))
    if (
        share.role == "owner"
        and parsed.role != "owner"
        and owner_share_count(session, workspace_id, share.artifact_type, share.artifact_id) <= 1
    ):
        raise _conflict("An artifact must keep at least one owner.")

    before = snapshot_record(share)
    share.role = parsed.role
    share.updated_by = principal.user_id
    share.version = int(share.version) + 1
    session.flush()
    session.refresh(share)
    artifact = resolve_artifact(session, workspace_id, share.artifact_type, share.artifact_id)
    _audit(
        session,
        request,
        principal,
        action="share.update",
        target_type="share",
        target_id=share.id,
        project_id=artifact.project_id,
        before=before,
        after=snapshot_record(share),
    )
    session.commit()
    response.headers["ETag"] = _etag(share)
    return share


@router.delete(
    "/shares/{share_id}",
    summary="Remove artifact access",
    description="Physically removes the grant so the person can be re-added later.",
)
def delete_share(
    request: Request,
    share_id: UUID,
    if_match: str | None = Header(default=None, alias="If-Match"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    share = _get_share(session, workspace_id, share_id, lock=True)
    require_artifact_permission(
        session, principal, share.artifact_type, share.artifact_id, Permission.SHARE_MANAGE
    )
    expected = parse_if_match(if_match)
    require_version(int(share.version), expected, _body(schemas.ShareResponse, share))
    if (
        share.role == "owner"
        and owner_share_count(session, workspace_id, share.artifact_type, share.artifact_id) <= 1
    ):
        raise _conflict("An artifact must keep at least one owner.")

    artifact = resolve_artifact(session, workspace_id, share.artifact_type, share.artifact_id)
    before = snapshot_record(share)
    share_id_value = share.id
    _audit(
        session,
        request,
        principal,
        action="share.delete",
        target_type="share",
        target_id=share_id_value,
        project_id=artifact.project_id,
        before=before,
        after=None,
    )
    session.delete(share)
    session.commit()
    return {"id": str(share_id_value)}


# ---------------------------------------------------------------------------
# Share invitations
# ---------------------------------------------------------------------------


@router.get(
    "/share-invitations",
    response_model=list[schemas.ShareInvitationResponse],
    summary="List artifact invitations",
)
def list_invitations(
    artifact_type: schemas.ShareArtifactType = Query(alias="artifactType"),
    artifact_id: UUID = Query(alias="artifactId"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[ShareInvitation]:
    require_artifact_permission(
        session, principal, artifact_type, artifact_id, Permission.ARTIFACT_READ
    )
    return list(
        session.execute(
            select(ShareInvitation)
            .where(
                ShareInvitation.workspace_id == workspace_id,
                ShareInvitation.artifact_type == artifact_type,
                ShareInvitation.artifact_id == artifact_id,
                ShareInvitation.deleted_at.is_(None),
            )
            .order_by(ShareInvitation.created_at.desc())
        ).scalars()
    )


@router.post(
    "/share-invitations",
    response_model=schemas.ShareInvitationResponse,
    status_code=201,
    summary="Create a demo invitation",
    description="Stores a pending invitation. No email is sent.",
)
def create_invitation(
    request: Request,
    response: Response,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ShareInvitation:
    parsed = _validate(schemas.ShareInvitationCreate, payload)
    require_artifact_permission(
        session, principal, parsed.artifact_type, parsed.artifact_id, Permission.SHARE_MANAGE
    )
    email = _normalize_email(parsed.email)
    if not EMAIL_RE.match(email):
        raise _validation("Enter a valid email address.", field="email")

    pending = (
        session.execute(
            select(ShareInvitation).where(
                ShareInvitation.workspace_id == workspace_id,
                ShareInvitation.artifact_type == parsed.artifact_type,
                ShareInvitation.artifact_id == parsed.artifact_id,
                ShareInvitation.status == "pending",
                ShareInvitation.deleted_at.is_(None),
                func.lower(ShareInvitation.email) == email,
            )
        )
        .scalars()
        .first()
    )
    if pending is not None:
        raise _conflict("An invitation for this email is already pending.")

    artifact = resolve_artifact(session, workspace_id, parsed.artifact_type, parsed.artifact_id)
    existing_member = (
        session.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.status == "active",
                WorkspaceMember.deleted_at.is_(None),
                func.lower(WorkspaceMember.email) == email,
            )
        )
        .scalars()
        .first()
    )
    if (
        existing_member is not None
        and find_share(
            session,
            workspace_id,
            parsed.artifact_type,
            parsed.artifact_id,
            existing_member.user_id,
        )
        is not None
    ):
        raise _conflict("This person already has access.")

    invitation = ShareInvitation(
        workspace_id=workspace_id,
        artifact_type=parsed.artifact_type,
        artifact_id=parsed.artifact_id,
        email=email,
        role=parsed.role,
        status="pending",
        invited_by=principal.user_id,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(invitation)
    session.flush()
    session.refresh(invitation)
    _audit(
        session,
        request,
        principal,
        action="share_invitation.create",
        target_type="share_invitation",
        target_id=invitation.id,
        project_id=artifact.project_id,
        after=snapshot_record(invitation),
    )
    session.commit()
    response.headers["ETag"] = _etag(invitation)
    response.headers["Location"] = f"{request.url.path}/{invitation.id}"
    return invitation


@router.post(
    "/share-invitations/{invitation_id}/cancel",
    response_model=schemas.ShareInvitationResponse,
    summary="Cancel a pending invitation",
)
def cancel_invitation(
    request: Request,
    response: Response,
    invitation_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ShareInvitation:
    invitation = _get_invitation(session, workspace_id, invitation_id, lock=True)
    require_artifact_permission(
        session,
        principal,
        invitation.artifact_type,
        invitation.artifact_id,
        Permission.SHARE_MANAGE,
    )
    if invitation.status != "pending":
        raise _conflict("Only pending invitations can be cancelled.")
    artifact = resolve_artifact(
        session, workspace_id, invitation.artifact_type, invitation.artifact_id
    )
    before = snapshot_record(invitation)
    invitation.status = "cancelled"
    invitation.updated_by = principal.user_id
    invitation.version = int(invitation.version) + 1
    session.flush()
    session.refresh(invitation)
    _audit(
        session,
        request,
        principal,
        action="share_invitation.cancel",
        target_type="share_invitation",
        target_id=invitation.id,
        project_id=artifact.project_id,
        before=before,
        after=snapshot_record(invitation),
    )
    session.commit()
    response.headers["ETag"] = _etag(invitation)
    return invitation


# ---------------------------------------------------------------------------
# Share links
# ---------------------------------------------------------------------------


@router.get(
    "/share-links",
    response_model=list[schemas.ShareLinkResponse],
    summary="List demo share links for an artifact",
    description="Tokens are never returned by reads; only the upsert response holds the raw token.",
)
def list_share_links(
    artifact_type: schemas.ShareArtifactType = Query(alias="artifactType"),
    artifact_id: UUID = Query(alias="artifactId"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    require_artifact_permission(
        session, principal, artifact_type, artifact_id, Permission.ARTIFACT_READ
    )
    links = list(
        session.execute(
            select(ShareLink)
            .where(
                ShareLink.workspace_id == workspace_id,
                ShareLink.artifact_type == artifact_type,
                ShareLink.artifact_id == artifact_id,
                ShareLink.deleted_at.is_(None),
            )
            .order_by(ShareLink.created_at)
        ).scalars()
    )
    return [
        schemas.ShareLinkResponse.model_validate(link).model_dump(by_alias=True, mode="json")
        for link in links
    ]


@router.put(
    "/share-links",
    response_model=schemas.ShareLinkResponse,
    summary="Create or update a demo share link",
)
def upsert_share_link(
    request: Request,
    response: Response,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    parsed = _validate(schemas.ShareLinkUpsert, payload)
    require_artifact_permission(
        session, principal, parsed.artifact_type, parsed.artifact_id, Permission.SHARE_MANAGE
    )
    artifact = resolve_artifact(session, workspace_id, parsed.artifact_type, parsed.artifact_id)
    link = session.execute(
        select(ShareLink)
        .where(
            ShareLink.workspace_id == workspace_id,
            ShareLink.artifact_type == parsed.artifact_type,
            ShareLink.artifact_id == parsed.artifact_id,
            ShareLink.deleted_at.is_(None),
        )
        .order_by(ShareLink.created_at)
        .limit(1)
        .with_for_update()
    ).scalar_one_or_none()

    token = _new_token()
    if link is None:
        link = ShareLink(
            workspace_id=workspace_id,
            artifact_type=parsed.artifact_type,
            artifact_id=parsed.artifact_id,
            enabled=parsed.enabled,
            access=parsed.access,
            token_hash=_token_hash(token),
            expires_at=parsed.expires_at,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(link)
        action = "share_link.create"
        before = None
    else:
        before = snapshot_record(link)
        link.enabled = parsed.enabled
        link.access = parsed.access
        link.token_hash = _token_hash(token)
        link.expires_at = parsed.expires_at
        link.updated_by = principal.user_id
        link.version = int(link.version) + 1
        action = "share_link.update"

    session.flush()
    session.refresh(link)
    _audit(
        session,
        request,
        principal,
        action=action,
        target_type="share_link",
        target_id=link.id,
        project_id=artifact.project_id,
        before=before,
        after=snapshot_record(link),
        metadata={"enabled": link.enabled, "access": link.access},
    )
    session.commit()
    response.headers["ETag"] = _etag(link)
    body = schemas.ShareLinkResponse.model_validate(link).model_dump(by_alias=True, mode="json")
    body["token"] = token
    return body


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


@router.get(
    "/comments",
    response_model=list[schemas.CommentResponse],
    summary="List comments for an artifact",
)
def list_comments(
    artifact_type: schemas.CommentArtifactType = Query(alias="artifactType"),
    artifact_id: UUID = Query(alias="artifactId"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[Comment]:
    target = resolve_comment_target(session, workspace_id, artifact_type, artifact_id)
    require_comment_permission(session, principal, target, Permission.ARTIFACT_READ)
    return list(
        session.execute(
            select(Comment)
            .where(
                Comment.workspace_id == workspace_id,
                Comment.artifact_type == artifact_type,
                Comment.artifact_id == artifact_id,
                Comment.deleted_at.is_(None),
            )
            .order_by(Comment.created_at, Comment.id)
        ).scalars()
    )


@router.get(
    "/comments/{comment_id}",
    response_model=schemas.CommentResponse,
    summary="Get one comment",
)
def get_comment(
    response: Response,
    comment_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Comment:
    comment = _get_comment(session, workspace_id, comment_id)
    target = resolve_comment_target(
        session, workspace_id, comment.artifact_type, comment.artifact_id
    )
    require_comment_permission(session, principal, target, Permission.ARTIFACT_READ)
    response.headers["ETag"] = _etag(comment)
    return comment


@router.post(
    "/comments",
    response_model=schemas.CommentResponse,
    status_code=201,
    summary="Create a comment",
)
def create_comment(
    request: Request,
    response: Response,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Comment:
    parsed = _validate(schemas.CommentCreate, payload)
    body = parsed.body.strip()
    if not body:
        raise _validation("Write a comment before posting.", field="body")
    target = resolve_comment_target(session, workspace_id, parsed.artifact_type, parsed.artifact_id)
    require_comment_permission(session, principal, target, Permission.COMMENT_WRITE)
    anchor = _validate_anchor(
        session, workspace_id, parsed.artifact_type, parsed.artifact_id, parsed.anchor
    )
    comment = Comment(
        workspace_id=workspace_id,
        artifact_type=parsed.artifact_type,
        artifact_id=parsed.artifact_id,
        parent_id=None,
        author_id=principal.user_id,
        author_person=_principal_person(principal),
        body=body,
        anchor=anchor,
        resolved=False,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(comment)
    session.flush()
    session.refresh(comment)
    _audit(
        session,
        request,
        principal,
        action="comment.create",
        target_type="comment",
        target_id=comment.id,
        project_id=target.project_id,
        after=snapshot_record(comment),
        metadata={"artifactType": parsed.artifact_type, "artifactId": str(parsed.artifact_id)},
    )
    session.commit()
    response.headers["ETag"] = _etag(comment)
    response.headers["Location"] = f"{request.url.path}/{comment.id}"
    return comment


@router.post(
    "/comments/{comment_id}/reply",
    response_model=schemas.CommentResponse,
    status_code=201,
    summary="Reply inside a comment thread",
)
def reply_comment(
    request: Request,
    response: Response,
    comment_id: UUID,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Comment:
    parsed = _validate(schemas.CommentReply, payload)
    body = parsed.body.strip()
    if not body:
        raise _validation("Write a reply before posting.", field="body")
    parent = _get_comment(session, workspace_id, comment_id, lock=True)
    root = parent
    if parent.parent_id is not None:
        root = _get_comment(session, workspace_id, parent.parent_id)
    target = resolve_comment_target(session, workspace_id, root.artifact_type, root.artifact_id)
    require_comment_permission(session, principal, target, Permission.COMMENT_WRITE)
    reply = Comment(
        workspace_id=workspace_id,
        artifact_type=root.artifact_type,
        artifact_id=root.artifact_id,
        parent_id=root.id,
        author_id=principal.user_id,
        author_person=_principal_person(principal),
        body=body,
        anchor=None,
        resolved=False,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(reply)
    session.flush()
    session.refresh(reply)
    _audit(
        session,
        request,
        principal,
        action="comment.reply",
        target_type="comment",
        target_id=reply.id,
        project_id=target.project_id,
        after=snapshot_record(reply),
        metadata={"parentId": str(root.id)},
    )
    session.commit()
    response.headers["ETag"] = _etag(reply)
    response.headers["Location"] = f"{request.url.path.rsplit('/', 1)[0]}/{reply.id}"
    return reply


@router.patch(
    "/comments/{comment_id}",
    response_model=schemas.CommentResponse,
    summary="Edit a comment",
)
def update_comment(
    request: Request,
    response: Response,
    comment_id: UUID,
    payload: Any = Body(...),
    if_match: str | None = Header(default=None, alias="If-Match"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Comment:
    comment = _get_comment(session, workspace_id, comment_id, lock=True)
    target = resolve_comment_target(
        session, workspace_id, comment.artifact_type, comment.artifact_id
    )
    require_comment_permission(session, principal, target, Permission.COMMENT_WRITE)
    _comment_can_manage(session, principal, comment)
    parsed = _validate(schemas.CommentUpdate, payload)
    body = parsed.body.strip()
    if not body:
        raise _validation("Write a comment before saving.", field="body")
    expected = parse_if_match(if_match)
    require_version(int(comment.version), expected, _body(schemas.CommentResponse, comment))
    before = snapshot_record(comment)
    comment.body = body
    comment.updated_by = principal.user_id
    comment.version = int(comment.version) + 1
    session.flush()
    session.refresh(comment)
    _audit(
        session,
        request,
        principal,
        action="comment.update",
        target_type="comment",
        target_id=comment.id,
        project_id=target.project_id,
        before=before,
        after=snapshot_record(comment),
    )
    session.commit()
    response.headers["ETag"] = _etag(comment)
    return comment


@router.post(
    "/comments/{comment_id}/resolve",
    response_model=schemas.CommentResponse,
    summary="Resolve a comment thread",
)
def resolve_comment(
    request: Request,
    response: Response,
    comment_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Comment:
    comment = _get_comment(session, workspace_id, comment_id, lock=True)
    target = resolve_comment_target(
        session, workspace_id, comment.artifact_type, comment.artifact_id
    )
    require_comment_permission(session, principal, target, Permission.COMMENT_MODERATE)
    if comment.parent_id is not None:
        raise _conflict("Resolve the thread, not an individual reply.")
    if not comment.resolved:
        before = snapshot_record(comment)
        comment.resolved = True
        comment.resolved_by = principal.user_id
        comment.resolved_at = datetime.now(UTC)
        comment.updated_by = principal.user_id
        comment.version = int(comment.version) + 1
        session.flush()
        session.refresh(comment)
        _audit(
            session,
            request,
            principal,
            action="comment.resolve",
            target_type="comment",
            target_id=comment.id,
            project_id=target.project_id,
            before=before,
            after=snapshot_record(comment),
        )
        session.commit()
    else:
        session.commit()
    response.headers["ETag"] = _etag(comment)
    return comment


@router.post(
    "/comments/{comment_id}/reopen",
    response_model=schemas.CommentResponse,
    summary="Reopen a comment thread",
)
def reopen_comment(
    request: Request,
    response: Response,
    comment_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Comment:
    comment = _get_comment(session, workspace_id, comment_id, lock=True)
    target = resolve_comment_target(
        session, workspace_id, comment.artifact_type, comment.artifact_id
    )
    require_comment_permission(session, principal, target, Permission.COMMENT_MODERATE)
    if comment.parent_id is not None:
        raise _conflict("Reopen the thread, not an individual reply.")
    if comment.resolved:
        before = snapshot_record(comment)
        comment.resolved = False
        comment.resolved_by = None
        comment.resolved_at = None
        comment.updated_by = principal.user_id
        comment.version = int(comment.version) + 1
        session.flush()
        session.refresh(comment)
        _audit(
            session,
            request,
            principal,
            action="comment.reopen",
            target_type="comment",
            target_id=comment.id,
            project_id=target.project_id,
            before=before,
            after=snapshot_record(comment),
        )
        session.commit()
    else:
        session.commit()
    response.headers["ETag"] = _etag(comment)
    return comment


@router.delete(
    "/comments/{comment_id}",
    summary="Delete a comment thread",
    description="Soft-deletes the comment and every reply in the thread.",
)
def delete_comment(
    request: Request,
    comment_id: UUID,
    if_match: str | None = Header(default=None, alias="If-Match"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    comment = _get_comment(session, workspace_id, comment_id, lock=True)
    target = resolve_comment_target(
        session, workspace_id, comment.artifact_type, comment.artifact_id
    )
    require_comment_permission(session, principal, target, Permission.COMMENT_WRITE)
    _comment_can_manage(session, principal, comment)
    expected = parse_if_match(if_match)
    require_version(int(comment.version), expected, _body(schemas.CommentResponse, comment))
    before = snapshot_record(comment)
    now = datetime.now(UTC)
    _soft_delete(comment, principal, now)
    cascade = 0
    if comment.parent_id is None:
        replies = list(
            session.execute(
                select(Comment).where(
                    Comment.workspace_id == workspace_id,
                    Comment.parent_id == comment.id,
                    Comment.deleted_at.is_(None),
                )
            ).scalars()
        )
        for reply in replies:
            _soft_delete(reply, principal, now)
            cascade += 1
    session.flush()
    session.refresh(comment)
    _audit(
        session,
        request,
        principal,
        action="comment.delete",
        target_type="comment",
        target_id=comment.id,
        project_id=target.project_id,
        before=before,
        after=snapshot_record(comment),
        metadata={"cascadeCount": cascade},
    )
    session.commit()
    return {"id": str(comment.id)}


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


@router.get(
    "/reviews",
    response_model=list[schemas.ReviewResponse],
    summary="List reviews",
    description="Optionally filter by artifact. Assignments and requests always stay visible.",
)
def list_reviews(
    artifact_type: schemas.ReviewArtifactType | None = Query(default=None, alias="artifactType"),
    artifact_id: UUID | None = Query(default=None, alias="artifactId"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> list[ReviewRequest]:
    if (artifact_type is None) != (artifact_id is None):
        raise _validation(
            "artifactType and artifactId must be provided together.", field="artifactType"
        )
    statement = select(ReviewRequest).where(
        ReviewRequest.workspace_id == workspace_id,
        ReviewRequest.deleted_at.is_(None),
    )
    if artifact_type is not None and artifact_id is not None:
        require_artifact_permission(
            session, principal, artifact_type, artifact_id, Permission.ARTIFACT_READ
        )
        statement = statement.where(
            ReviewRequest.artifact_type == artifact_type,
            ReviewRequest.artifact_id == artifact_id,
        )
    reviews = list(session.execute(statement).scalars())
    accessible = accessible_artifact_keys(session, workspace_id, principal.user_id)
    visible = [
        review for review in reviews if _can_read_review(session, principal, review, accessible)
    ]
    visible.sort(key=lambda item: item.updated_at, reverse=True)
    return visible


@router.get(
    "/reviews/{review_id}",
    response_model=schemas.ReviewResponse,
    summary="Get one review",
)
def get_review(
    response: Response,
    review_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ReviewRequest:
    review = _get_review(session, workspace_id, review_id)
    if not _can_read_review(session, principal, review):
        raise AppError(ErrorCode.FORBIDDEN, "You do not have access to this review.")
    response.headers["ETag"] = _etag(review)
    return review


@router.get(
    "/reviews/{review_id}/preview",
    response_model=schemas.ReviewPreviewResponse,
    summary="Preview the reviewed artifact",
)
def preview_review(
    review_id: UUID,
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    review = _get_review(session, workspace_id, review_id)
    if not _can_read_review(session, principal, review):
        raise AppError(ErrorCode.FORBIDDEN, "You do not have access to this review.")
    artifact = resolve_artifact(session, workspace_id, review.artifact_type, review.artifact_id)
    return {"id": review.id, "preview": artifact.preview}


@router.post(
    "/reviews",
    response_model=schemas.ReviewResponse,
    status_code=201,
    summary="Request a review",
)
def create_review(
    request: Request,
    response: Response,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ReviewRequest:
    parsed = _validate(schemas.ReviewCreate, payload)
    message = parsed.message.strip()
    if len(message) < 5:
        raise _validation("Describe what the reviewer should focus on.", field="message")
    artifact = require_artifact_permission(
        session,
        principal,
        parsed.artifact_type,
        parsed.artifact_id,
        Permission.REVIEW_SUBMIT,
    )
    reviewer, reviewer_email = member_person(session, workspace_id, parsed.reviewer_id)
    if parsed.reviewer_id == principal.user_id:
        raise _validation(
            "Choose a different reviewer; self-review is not supported.",
            field="reviewerId",
        )
    duplicate = (
        session.execute(
            select(ReviewRequest).where(
                ReviewRequest.workspace_id == workspace_id,
                ReviewRequest.artifact_type == parsed.artifact_type,
                ReviewRequest.artifact_id == parsed.artifact_id,
                ReviewRequest.reviewer_id == parsed.reviewer_id,
                ReviewRequest.status.in_(("open", "in_review")),
                ReviewRequest.deleted_at.is_(None),
            )
        )
        .scalars()
        .first()
    )
    if duplicate is not None:
        raise _conflict("This reviewer already has an active review for the artifact.")
    try:
        requester, _requester_email = member_person(session, workspace_id, principal.user_id)
    except AppError:
        requester = _principal_person(principal)
    due_date: date | None = parsed.due_date.date() if parsed.due_date else None
    review = ReviewRequest(
        workspace_id=workspace_id,
        artifact_type=parsed.artifact_type,
        artifact_id=parsed.artifact_id,
        artifact_label=artifact.label,
        project_id=artifact.project_id,
        requester_id=principal.user_id,
        requester_person=requester,
        reviewer_id=parsed.reviewer_id,
        reviewer_person=reviewer,
        message=message,
        due_date=due_date,
        status="open",
        completed_at=None,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(review)
    session.flush()
    session.refresh(review)
    _audit(
        session,
        request,
        principal,
        action="review.create",
        target_type="review",
        target_id=review.id,
        project_id=artifact.project_id,
        after=snapshot_record(review),
        metadata={"reviewerEmail": reviewer_email},
    )
    session.commit()
    response.headers["ETag"] = _etag(review)
    response.headers["Location"] = f"{request.url.path}/{review.id}"
    return review


@router.post(
    "/reviews/{review_id}/transitions",
    response_model=schemas.ReviewResponse,
    summary="Move a review through its lifecycle",
)
def transition_review(
    request: Request,
    response: Response,
    review_id: UUID,
    payload: Any = Body(...),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> ReviewRequest:
    review = _get_review(session, workspace_id, review_id, lock=True)
    require_workspace_permission(principal, Permission.REVIEW_SUBMIT)
    if not _review_actor_allowed(principal, review):
        raise AppError(
            ErrorCode.FORBIDDEN,
            "Only the reviewer, requester, or workspace owner can update this review.",
        )
    parsed = _validate(schemas.ReviewTransition, payload)
    if not is_review_transition_allowed(review.status, parsed.status):
        raise _conflict(
            f"Cannot move a review from {review.status.replace('_', ' ')} "
            f"to {parsed.status.replace('_', ' ')}."
        )
    before = snapshot_record(review)
    review.status = parsed.status
    review.completed_at = datetime.now(UTC) if parsed.status in REVIEW_COMPLETED_STATUSES else None
    review.updated_by = principal.user_id
    review.version = int(review.version) + 1
    session.flush()
    session.refresh(review)
    if parsed.status == "in_review":
        action = "review.start" if before.get("status") == "open" else "review.reopen"
    elif parsed.status == "approved":
        action = "review.approve"
    else:
        action = "review.request_changes"
    _audit(
        session,
        request,
        principal,
        action=action,
        target_type="review",
        target_id=review.id,
        project_id=review.project_id,
        before=before,
        after=snapshot_record(review),
    )
    session.commit()
    response.headers["ETag"] = _etag(review)
    return review


@router.delete(
    "/reviews/{review_id}",
    summary="Delete a review request",
    description="Soft-deletes the review and its discussion comments.",
)
def delete_review(
    request: Request,
    review_id: UUID,
    if_match: str | None = Header(default=None, alias="If-Match"),
    workspace_id: UUID = Depends(require_workspace),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    review = _get_review(session, workspace_id, review_id, lock=True)
    require_workspace_permission(principal, Permission.ARTIFACT_DELETE)
    if principal.role != "owner" and review.requester_id != principal.user_id:
        raise AppError(
            ErrorCode.FORBIDDEN,
            "Only the requester or workspace owner can delete a review.",
        )
    expected = parse_if_match(if_match)
    require_version(int(review.version), expected, _body(schemas.ReviewResponse, review))
    before = snapshot_record(review)
    now = datetime.now(UTC)
    _soft_delete(review, principal, now)
    comments = list(
        session.execute(
            select(Comment).where(
                Comment.workspace_id == workspace_id,
                Comment.artifact_type == "review",
                Comment.artifact_id == review.id,
                Comment.deleted_at.is_(None),
            )
        ).scalars()
    )
    for comment in comments:
        _soft_delete(comment, principal, now)
    session.flush()
    session.refresh(review)
    _audit(
        session,
        request,
        principal,
        action="review.delete",
        target_type="review",
        target_id=review.id,
        project_id=review.project_id,
        before=before,
        after=snapshot_record(review),
        metadata={"cascadeCount": len(comments)},
    )
    session.commit()
    return {"id": str(review.id)}


__all__ = ["router"]
