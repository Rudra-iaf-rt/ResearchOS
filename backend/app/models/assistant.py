"""Private research conversations and verifiable evidence references."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import (
    Boolean,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin


class ResearchConversation(TenantMixin, Base):
    __tablename__ = "research_conversations"
    __table_args__ = (UniqueConstraint("workspace_id", "id"),)

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    documents: Mapped[list[UUID]] = mapped_column(ARRAY(PGUUID(as_uuid=True)), nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))


class ResearchMessage(TenantMixin, Base):
    __tablename__ = "research_messages"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["research_conversations.workspace_id", "research_conversations.id"],
            ondelete="CASCADE",
        ),
        Index("ix_research_messages_conversation", "conversation_id", "created_at", "id"),
    )

    conversation_id: Mapped[UUID] = mapped_column(nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ResearchCitation(TenantMixin, Base):
    __tablename__ = "research_citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "answer_id"],
            ["research_messages.workspace_id", "research_messages.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("answer_id", "passage_id"),
    )

    answer_id: Mapped[UUID] = mapped_column(nullable=False)
    passage_id: Mapped[UUID] = mapped_column(ForeignKey("document_passages.id", ondelete="CASCADE"))
    quotation: Mapped[str] = mapped_column(Text, nullable=False)


class SavedResearchAnswer(TenantMixin, Base):
    __tablename__ = "saved_research_answers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "answer_id"],
            ["research_messages.workspace_id", "research_messages.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("owner_id", "answer_id"),
    )

    answer_id: Mapped[UUID] = mapped_column(nullable=False)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(80)), nullable=False)
