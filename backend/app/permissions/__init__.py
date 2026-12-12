"""Server-side permission catalogue and role matrices.

WP-7 makes authorization explicit and auditable. Two independent role systems
exist:

* the workspace role from the authenticated principal (owner, admin, editor,
  commenter, viewer), and
* the artifact share role granted to that person (owner, editor, commenter,
  viewer).

The effective permission set for one artifact is the **intersection** of the
two. A workspace owner who was only shared a viewer grant can read but not
write; an artifact owner whose workspace role is viewer can still only read.
The matrix mirrors ``ROLE_PERMISSIONS`` in ``src/services/identity/types.ts``
and the share-role semantics in ``src/features/collaboration/access.ts``.
"""

from __future__ import annotations

from enum import StrEnum


class Permission(StrEnum):
    """Stable permission codes shared with the frontend contract."""

    ARTIFACT_READ = "artifact:read"
    ARTIFACT_WRITE = "artifact:write"
    ARTIFACT_DELETE = "artifact:delete"
    LOG_WRITE = "log:write"
    REVIEW_SUBMIT = "review:submit"
    COMMENT_WRITE = "comment:write"
    COMMENT_MODERATE = "comment:moderate"
    GRAPH_WRITE = "graph:write"
    FILE_UPLOAD = "file:upload"
    SHARE_MANAGE = "share:manage"
    MEMBER_MANAGE = "member:manage"
    WORKSPACE_MANAGE = "workspace:manage"
    INTEGRATION_MANAGE = "integration:manage"
    DATA_EXPORT = "data:export"
    DATA_RESTORE = "data:restore"


OWNER_PERMISSIONS: frozenset[Permission] = frozenset(Permission)
EDITOR_PERMISSIONS: frozenset[Permission] = frozenset(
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
COMMENTER_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.ARTIFACT_READ,
        Permission.LOG_WRITE,
        Permission.REVIEW_SUBMIT,
        Permission.COMMENT_WRITE,
    }
)
VIEWER_PERMISSIONS: frozenset[Permission] = frozenset({Permission.ARTIFACT_READ})

WORKSPACE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "owner": OWNER_PERMISSIONS,
    "admin": OWNER_PERMISSIONS,
    "editor": EDITOR_PERMISSIONS,
    "commenter": COMMENTER_PERMISSIONS,
    "viewer": VIEWER_PERMISSIONS,
}

# Share roles grant artifact-scoped capabilities only. Workspace-only codes
# (member, workspace, integration, restore) never come from a share.
SHARE_OWNER_PERMISSIONS: frozenset[Permission] = frozenset(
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
SHARE_EDITOR_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.ARTIFACT_READ,
        Permission.ARTIFACT_WRITE,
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
SHARE_COMMENTER_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.ARTIFACT_READ,
        Permission.LOG_WRITE,
        Permission.REVIEW_SUBMIT,
        Permission.COMMENT_WRITE,
    }
)
SHARE_VIEWER_PERMISSIONS: frozenset[Permission] = frozenset({Permission.ARTIFACT_READ})

SHARE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "owner": SHARE_OWNER_PERMISSIONS,
    "editor": SHARE_EDITOR_PERMISSIONS,
    "commenter": SHARE_COMMENTER_PERMISSIONS,
    "viewer": SHARE_VIEWER_PERMISSIONS,
}

SHARE_ROLES: frozenset[str] = frozenset(SHARE_PERMISSIONS)
SHARE_LINK_ACCESS: frozenset[str] = frozenset({"view", "comment"})
INVITATION_STATUSES: frozenset[str] = frozenset({"pending", "cancelled", "accepted"})

# Artifact families the collaboration API understands.
SHARE_ARTIFACT_TYPES: frozenset[str] = frozenset({"project", "notebook", "experiment", "decision"})
REVIEW_ARTIFACT_TYPES: frozenset[str] = SHARE_ARTIFACT_TYPES
COMMENT_ARTIFACT_TYPES: frozenset[str] = SHARE_ARTIFACT_TYPES | {"review", "graph_node"}

REVIEW_STATUSES: frozenset[str] = frozenset({"open", "in_review", "approved", "changes_requested"})

# Mirrors ``reviewTransitions`` in ``src/features/reviews/lib.ts``.
REVIEW_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"in_review"}),
    "in_review": frozenset({"approved", "changes_requested"}),
    "approved": frozenset({"in_review"}),
    "changes_requested": frozenset({"in_review"}),
}

REVIEW_COMPLETED_STATUSES: frozenset[str] = frozenset({"approved", "changes_requested"})


def workspace_permissions(role: str) -> frozenset[Permission]:
    """Return the permissions granted by a workspace role.

    Unknown roles receive no permissions rather than raising, so a corrupted
    principal can never widen access.
    """
    return WORKSPACE_PERMISSIONS.get(role, frozenset())


def share_permissions(role: str | None) -> frozenset[Permission]:
    """Return the permissions granted by a share role (``None`` grants none)."""
    if role is None:
        return frozenset()
    return SHARE_PERMISSIONS.get(role, frozenset())


def effective_permissions(workspace_role: str, share_role: str | None) -> frozenset[Permission]:
    """Return workspace permissions intersected with the artifact share grant."""
    return workspace_permissions(workspace_role) & share_permissions(share_role)


def has_permission(workspace_role: str, share_role: str | None, permission: Permission) -> bool:
    """Return whether the effective permission set contains ``permission``."""
    return permission in effective_permissions(workspace_role, share_role)


def is_share_role(value: str) -> bool:
    """Return whether ``value`` is a known share role."""
    return value in SHARE_ROLES


def is_review_transition_allowed(current: str, next_status: str) -> bool:
    """Return whether the review lifecycle allows ``current -> next_status``."""
    return next_status in REVIEW_TRANSITIONS.get(current, frozenset())


__all__ = [
    "COMMENT_ARTIFACT_TYPES",
    "COMMENTER_PERMISSIONS",
    "EDITOR_PERMISSIONS",
    "INVITATION_STATUSES",
    "OWNER_PERMISSIONS",
    "Permission",
    "REVIEW_ARTIFACT_TYPES",
    "REVIEW_COMPLETED_STATUSES",
    "REVIEW_STATUSES",
    "REVIEW_TRANSITIONS",
    "SHARE_ARTIFACT_TYPES",
    "SHARE_COMMENTER_PERMISSIONS",
    "SHARE_EDITOR_PERMISSIONS",
    "SHARE_LINK_ACCESS",
    "SHARE_OWNER_PERMISSIONS",
    "SHARE_PERMISSIONS",
    "SHARE_ROLES",
    "SHARE_VIEWER_PERMISSIONS",
    "VIEWER_PERMISSIONS",
    "WORKSPACE_PERMISSIONS",
    "effective_permissions",
    "has_permission",
    "is_review_transition_allowed",
    "is_share_role",
    "share_permissions",
    "workspace_permissions",
]
