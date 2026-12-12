"""Unit tests for the WP-7 permission catalogue and DTO contracts."""

from __future__ import annotations

from uuid import uuid4

import pytest
from app.permissions import (
    COMMENT_ARTIFACT_TYPES,
    REVIEW_TRANSITIONS,
    SHARE_ARTIFACT_TYPES,
    SHARE_ROLES,
    Permission,
    effective_permissions,
    has_permission,
    is_review_transition_allowed,
    is_share_role,
    share_permissions,
    workspace_permissions,
)
from app.schemas.collaboration import (
    CommentAnchorInput,
    CommentCreate,
    CommentResponse,
    ReviewTransition,
    ShareCreate,
    ShareLinkUpsert,
)
from pydantic import ValidationError


def test_workspace_matrix_matches_frontend() -> None:
    assert workspace_permissions("owner") == frozenset(Permission)
    assert workspace_permissions("admin") == frozenset(Permission)

    assert workspace_permissions("editor") == frozenset(
        {
            Permission.ARTIFACT_READ,
            Permission.ARTIFACT_WRITE,
            Permission.ARTIFACT_DELETE,
            Permission.LOG_WRITE,
            Permission.REVIEW_SUBMIT,
            Permission.COMMENT_WRITE,
            Permission.COMMENT_MODERATE,
            Permission.GRAPH_WRITE,
            Permission.FILE_UPLOAD,
            Permission.SHARE_MANAGE,
            Permission.DATA_EXPORT,
        }
    )
    assert workspace_permissions("commenter") == frozenset(
        {
            Permission.ARTIFACT_READ,
            Permission.LOG_WRITE,
            Permission.REVIEW_SUBMIT,
            Permission.COMMENT_WRITE,
        }
    )
    assert workspace_permissions("viewer") == frozenset({Permission.ARTIFACT_READ})
    assert workspace_permissions("intruder") == frozenset()


def test_effective_permission_is_the_role_intersection() -> None:
    # Each side can deny independently.
    assert has_permission("owner", "viewer", Permission.ARTIFACT_READ)
    assert not has_permission("owner", "viewer", Permission.ARTIFACT_WRITE)
    assert not has_permission("viewer", "owner", Permission.ARTIFACT_WRITE)
    assert not has_permission("commenter", "owner", Permission.SHARE_MANAGE)
    assert not has_permission("owner", None, Permission.ARTIFACT_READ)

    assert has_permission("editor", "editor", Permission.ARTIFACT_WRITE)
    assert has_permission("editor", "editor", Permission.SHARE_MANAGE)
    assert has_permission("owner", "owner", Permission.ARTIFACT_DELETE)
    assert not has_permission("owner", "editor", Permission.ARTIFACT_DELETE)
    assert not has_permission("editor", "owner", Permission.WORKSPACE_MANAGE)


def test_share_roles_and_artifact_families() -> None:
    assert {"owner", "editor", "commenter", "viewer"} == SHARE_ROLES
    assert all(is_share_role(role) for role in SHARE_ROLES)
    assert not is_share_role("admin")

    assert share_permissions(None) == frozenset()
    assert share_permissions("viewer") == frozenset({Permission.ARTIFACT_READ})
    assert Permission.COMMENT_WRITE in share_permissions("commenter")
    assert Permission.ARTIFACT_DELETE not in share_permissions("editor")

    assert {"project", "notebook", "experiment", "decision"} == SHARE_ARTIFACT_TYPES
    assert {
        "project",
        "notebook",
        "experiment",
        "decision",
        "review",
        "graph_node",
    } == COMMENT_ARTIFACT_TYPES


def test_review_transitions_match_the_frontend_lifecycle() -> None:
    assert {
        "open": frozenset({"in_review"}),
        "in_review": frozenset({"approved", "changes_requested"}),
        "approved": frozenset({"in_review"}),
        "changes_requested": frozenset({"in_review"}),
    } == REVIEW_TRANSITIONS
    assert is_review_transition_allowed("open", "in_review")
    assert not is_review_transition_allowed("open", "approved")
    assert not is_review_transition_allowed("open", "changes_requested")
    assert is_review_transition_allowed("in_review", "approved")
    assert is_review_transition_allowed("in_review", "changes_requested")
    assert is_review_transition_allowed("approved", "in_review")
    assert is_review_transition_allowed("changes_requested", "in_review")
    assert not is_review_transition_allowed("approved", "changes_requested")
    assert not is_review_transition_allowed("unknown", "in_review")


def test_effective_permissions_cover_every_workspace_and_share_role() -> None:
    workspace_roles = ("owner", "admin", "editor", "commenter", "viewer")
    share_roles = ("owner", "editor", "commenter", "viewer", None)
    for workspace_role in workspace_roles:
        for share_role in share_roles:
            effective = effective_permissions(workspace_role, share_role)
            assert effective <= workspace_permissions(workspace_role)
            assert effective <= share_permissions(share_role)
            if share_role is None:
                assert effective == frozenset()


def test_request_dtos_use_camel_case_and_reject_server_fields() -> None:
    artifact_id = uuid4()
    person_id = uuid4()
    payload = ShareCreate.model_validate(
        {
            "artifactType": "project",
            "artifactId": str(artifact_id),
            "personId": str(person_id),
            "role": "viewer",
        }
    )
    assert payload.artifact_type == "project"
    assert payload.artifact_id == artifact_id
    assert payload.model_dump(by_alias=True)["personId"] == person_id

    with pytest.raises(ValidationError):
        ShareCreate.model_validate(
            {
                "artifactType": "project",
                "artifactId": str(artifact_id),
                "personId": str(person_id),
                "role": "viewer",
                "workspaceId": str(uuid4()),
            }
        )

    with pytest.raises(ValidationError):
        ShareLinkUpsert.model_validate(
            {
                "artifactType": "project",
                "artifactId": str(artifact_id),
                "enabled": True,
                "access": "public",
                "expiresAt": None,
            }
        )

    with pytest.raises(ValidationError):
        ReviewTransition.model_validate({"status": "done"})


def test_comment_anchor_and_response_aliases() -> None:
    entry_id = uuid4()
    anchor = CommentAnchorInput.model_validate(
        {"entryId": str(entry_id), "from": 2, "to": 8, "quote": "Theta-gamma"}
    )
    assert anchor.from_position == 2
    assert anchor.model_dump(by_alias=True)["from"] == 2

    comment = CommentCreate.model_validate(
        {
            "artifactType": "notebook",
            "artifactId": str(uuid4()),
            "body": "A note",
            "anchor": {
                "entryId": str(entry_id),
                "from": 2,
                "to": 8,
                "quote": "Theta-gamma",
            },
        }
    )
    assert comment.anchor is not None
    assert comment.anchor.to == 8

    response = CommentResponse.model_validate(
        {
            "id": str(uuid4()),
            "workspaceId": str(uuid4()),
            "artifactType": "notebook",
            "artifactId": str(uuid4()),
            "parentId": None,
            "author": {
                "id": str(uuid4()),
                "name": "Maya Chen",
                "initials": "MC",
                "role": "owner",
                "color": "teal",
            },
            "body": "A note",
            "anchor": {
                "entryId": str(entry_id),
                "from": 2,
                "to": 8,
                "quote": "Theta-gamma",
            },
            "resolved": False,
            "resolvedBy": None,
            "resolvedAt": None,
            "createdAt": "2026-01-01T00:00:00Z",
            "updatedAt": "2026-01-01T00:00:00Z",
        }
    )
    dumped = response.model_dump(by_alias=True, mode="json")
    assert dumped["author"]["name"] == "Maya Chen"
    assert dumped["anchor"]["from"] == 2
