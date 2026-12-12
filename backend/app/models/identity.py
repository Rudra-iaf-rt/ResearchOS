"""Identity and tenancy tables.

Users and workspaces are global roots. Membership and invitations are
workspace-owned and therefore carry the full tenant/audit contract. ``id_map``
preserves legacy local IDs during ETL and dual-run.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin, uuid7


class User(Base):
    """Account record migrated from the identity provider."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid7,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    initials: Mapped[str] = mapped_column(String(8), nullable=False)
    role: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    institution: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    field: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    bio: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    timezone: Mapped[str] = mapped_column(String(80), nullable=False, server_default="UTC")
    avatar_color: Mapped[str] = mapped_column(String(32), nullable=False, server_default="teal")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )


class Workspace(Base):
    """Tenant root."""

    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid7,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    plan: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )


class UserPreference(Base):
    """Per-user preferences. Replaces the per-browser demo preference blob."""

    __tablename__ = "user_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    theme: Mapped[str] = mapped_column(String(20), nullable=False, server_default="system")
    density: Mapped[str] = mapped_column(String(20), nullable=False, server_default="comfortable")
    reduce_motion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    notifications: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    getting_started_dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )


class WorkspaceMember(TenantMixin, Base):
    """Membership and workspace-level role authority."""

    __tablename__ = "workspace_members"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_members_user"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    initials: Mapped[str] = mapped_column(String(8), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    avatar_color: Mapped[str] = mapped_column(String(32), nullable=False, server_default="teal")


class MemberInvitation(TenantMixin, Base):
    """Pending workspace invitation."""

    __tablename__ = "member_invitations"

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="pending")
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    resend_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IdMap(TenantMixin, Base):
    """Legacy local ID to server ID alias used during dual-run and ETL.

    Aliases are workspace-owned: the same legacy id may exist in two source
    workspaces without colliding, while a duplicate inside one workspace is
    rejected by ``(workspace_id, collection, legacy_id)``.
    """

    __tablename__ = "id_map"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "collection",
            "legacy_id",
            name="uq_id_map_workspace_collection_legacy",
        ),
    )

    collection: Mapped[str] = mapped_column(String(80), nullable=False)
    legacy_id: Mapped[str] = mapped_column(String(200), nullable=False)
    new_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
