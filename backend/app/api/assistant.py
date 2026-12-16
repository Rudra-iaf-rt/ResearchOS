"""Workspace- and owner-scoped Ask ResearchOS endpoints."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.api.concurrency import begin_idempotent, complete_idempotent
from app.api.intelligence import search_documents
from app.assistant.http_provider import compatible_provider
from app.assistant.service import Evidence, get_provider, select_quotes, terms
from app.audit.events import record_change
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.intelligence.embeddings import semantic_rank
from app.models.assistant import (
    ResearchCitation,
    ResearchConversation,
    ResearchMessage,
    SavedResearchAnswer,
)
from app.models.intelligence import DocumentPassage, DocumentProcessingRun
from app.models.knowledge import ResearchFile
from app.permissions import Permission
from app.permissions.artifacts import require_workspace_permission

router = APIRouter(prefix="/workspaces/{workspace_id}/assistant", tags=["Ask ResearchOS"])

Db = Annotated[Session, Depends(get_session)]
Workspace = Annotated[UUID, Depends(require_workspace)]
Actor = Annotated[Principal, Depends(get_principal)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=10000)]
RetryKey = Annotated[str | None, Header(alias="Idempotency-Key")]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ConversationInput(Body):
    title: str = Field(min_length=1, max_length=200)
    scope: Literal["workspace", "document", "selected"] = "workspace"
    documents: list[UUID] = Field(default_factory=list, max_length=25)

    @model_validator(mode="after")
    def validate_scope(self) -> ConversationInput:
        count = len(set(self.documents))
        if count != len(self.documents) or (
            (self.scope == "workspace" and count != 0)
            or (self.scope == "document" and count != 1)
            or (self.scope == "selected" and count < 2)
        ):
            raise ValueError("Document selection does not match the requested scope.")
        return self


class ConversationPatch(Body):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    archived: bool | None = None


class Question(Body):
    question: str = Field(min_length=1, max_length=1200)


def _permit(principal: Principal) -> None:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)


def _live_conversations(
    workspace: UUID,
    principal: Principal,
) -> Select[tuple[ResearchConversation]]:
    return select(ResearchConversation).where(
        ResearchConversation.workspace_id == workspace,
        ResearchConversation.owner_id == principal.user_id,
        ResearchConversation.deleted_at.is_(None),
    )


def _conversation(
    conversation_id: UUID,
    workspace: UUID,
    principal: Principal,
    session: Session,
    *,
    lock: bool = False,
) -> ResearchConversation:
    _permit(principal)
    query = _live_conversations(workspace, principal).where(
        ResearchConversation.id == conversation_id
    )
    result = session.scalar(query.with_for_update() if lock else query)
    if result is None:
        raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.")
    return result


def _conversation_body(row: ResearchConversation) -> dict[str, object]:
    return {
        "id": row.id,
        "title": row.title,
        "scope": row.scope,
        "documents": row.documents,
        "archived": row.archived,
        "createdAt": row.created_at.isoformat().replace("+00:00", "Z"),
        "updatedAt": row.updated_at.isoformat().replace("+00:00", "Z"),
    }


def _usable_passages(
    workspace: UUID, *, historical: bool = False
) -> Select[tuple[DocumentPassage, ResearchFile]]:
    query = (
        select(DocumentPassage, ResearchFile)
        .join(ResearchFile, ResearchFile.id == DocumentPassage.document_id)
        .join(DocumentProcessingRun, DocumentProcessingRun.id == DocumentPassage.run_id)
        .where(
            ResearchFile.workspace_id == workspace,
            ResearchFile.deleted_at.is_(None),
            DocumentPassage.workspace_id == workspace,
            DocumentPassage.deleted_at.is_(None),
            DocumentProcessingRun.workspace_id == workspace,
            DocumentProcessingRun.document_id == ResearchFile.id,
            DocumentProcessingRun.deleted_at.is_(None),
        )
    )
    if not historical:
        query = query.where(DocumentProcessingRun.is_current.is_(True))
    return query


def _validate_documents(session: Session, workspace: UUID, documents: list[UUID]) -> None:
    if documents:
        eligible = set(
            session.scalars(
                _usable_passages(workspace)
                .with_only_columns(ResearchFile.id)
                .where(ResearchFile.id.in_(documents))
                .distinct()
            )
        )
        if eligible != set(documents):
            raise AppError(
                ErrorCode.NOT_FOUND, "One or more documents are unavailable for this scope."
            )


@router.get("/documents")
def eligible_documents(
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    q: Annotated[str, Query(max_length=100)] = "",
    offset: Offset = 0,
    limit: PageSize = 30,
) -> list[dict[str, object]]:
    _permit(principal)
    query = _usable_passages(workspace_id).with_only_columns(ResearchFile.id, ResearchFile.name)
    if q.strip():
        query = query.where(ResearchFile.name.icontains(q.strip(), autoescape=True))
    return [
        {"id": identifier, "title": title}
        for identifier, title in session.execute(
            query.distinct()
            .order_by(ResearchFile.name, ResearchFile.id)
            .offset(offset)
            .limit(limit)
        )
    ]


@router.post("/conversations", status_code=201)
def create_conversation(
    body: ConversationInput,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    _permit(principal)
    _validate_documents(session, workspace_id, body.documents)
    row = ResearchConversation(
        workspace_id=workspace_id,
        owner_id=principal.user_id,
        created_by=principal.user_id,
        updated_by=principal.user_id,
        title=body.title,
        scope=body.scope,
        documents=body.documents,
    )
    session.add(row)
    session.flush()
    record_change(
        session,
        principal=principal,
        workspace_id=workspace_id,
        action="assistant.conversation.create",
        target_type="research_conversation",
        target_id=row.id,
    )
    session.commit()
    return _conversation_body(row)


@router.get("/conversations")
def list_conversations(
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    archived: bool = False,
    offset: Offset = 0,
    limit: PageSize = 30,
) -> list[dict[str, object]]:
    _permit(principal)
    query = _live_conversations(workspace_id, principal).where(
        ResearchConversation.archived == archived
    )
    return [
        _conversation_body(row)
        for row in session.scalars(
            query.order_by(ResearchConversation.updated_at.desc(), ResearchConversation.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ]


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    return _conversation_body(_conversation(conversation_id, workspace_id, principal, session))


@router.patch("/conversations/{conversation_id}")
def patch_conversation(
    conversation_id: UUID,
    body: ConversationPatch,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    row = _conversation(conversation_id, workspace_id, principal, session, lock=True)
    if body.title is not None:
        row.title = body.title
    if body.archived is not None:
        row.archived = body.archived
    row.updated_by = principal.user_id
    row.version += 1
    session.commit()
    return _conversation_body(row)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> Response:
    row = _conversation(conversation_id, workspace_id, principal, session, lock=True)
    row.deleted_at = datetime.now(UTC)
    row.deleted_by = principal.user_id
    record_change(
        session,
        principal=principal,
        workspace_id=workspace_id,
        action="assistant.conversation.delete",
        target_type="research_conversation",
        target_id=row.id,
    )
    session.commit()
    return Response(status_code=204)


def _message_query(workspace: UUID, conversation: UUID) -> Select[tuple[ResearchMessage]]:
    return select(ResearchMessage).where(
        ResearchMessage.workspace_id == workspace,
        ResearchMessage.conversation_id == conversation,
        ResearchMessage.deleted_at.is_(None),
    )


def _citation_body(
    citation: ResearchCitation, source: DocumentPassage, file: ResearchFile
) -> dict[str, object]:
    return {
        "id": citation.id,
        "documentId": file.id,
        "runId": source.run_id,
        "passageId": source.id,
        "title": file.name,
        "page": source.page_number,
        "section": source.section,
        "quote": citation.quotation,
        "extractionMethod": source.extraction_method,
        "provenance": source.provenance,
    }


def _citations(
    session: Session, workspace: UUID, answer_ids: list[UUID]
) -> dict[UUID, list[dict[str, object]]]:
    results: dict[UUID, list[dict[str, object]]] = {}
    if not answer_ids:
        return results
    rows = session.execute(
        _usable_passages(workspace, historical=True)
        .add_columns(ResearchCitation)
        .join(ResearchCitation, ResearchCitation.passage_id == DocumentPassage.id)
        .where(
            ResearchCitation.workspace_id == workspace,
            ResearchCitation.answer_id.in_(answer_ids),
            ResearchCitation.deleted_at.is_(None),
        )
        .order_by(ResearchCitation.created_at, ResearchCitation.id)
    )
    for source, file, citation in rows:
        if citation.quotation in source.text:
            results.setdefault(citation.answer_id, []).append(
                _citation_body(citation, source, file)
            )
    return results


def _message_body(
    row: ResearchMessage,
    citations: list[dict[str, object]],
) -> dict[str, object]:
    status = row.status
    content = row.content
    if row.role == "assistant" and row.status == "completed" and not citations:
        status = "source_unavailable"
        content = "The original evidence is no longer accessible."
    return {
        "id": row.id,
        "role": row.role,
        "content": content,
        "status": status,
        "provider": row.provider,
        "createdAt": row.created_at.isoformat().replace("+00:00", "Z"),
        "citations": citations,
    }


@router.get("/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    offset: Offset = 0,
    limit: PageSize = 40,
) -> list[dict[str, object]]:
    _conversation(conversation_id, workspace_id, principal, session)
    rows = list(
        session.scalars(
            _message_query(workspace_id, conversation_id)
            .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    citations = _citations(
        session, workspace_id, [row.id for row in rows if row.role == "assistant"]
    )
    return [_message_body(row, citations.get(row.id, [])) for row in reversed(rows)]


def _answer(
    answer_id: UUID,
    workspace: UUID,
    principal: Principal,
    session: Session,
) -> ResearchMessage:
    _permit(principal)
    owned = _live_conversations(workspace, principal).with_only_columns(ResearchConversation.id)
    row = session.scalar(
        select(ResearchMessage).where(
            ResearchMessage.id == answer_id,
            ResearchMessage.workspace_id == workspace,
            ResearchMessage.role == "assistant",
            ResearchMessage.deleted_at.is_(None),
            ResearchMessage.conversation_id.in_(owned),
        )
    )
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Answer not found.")
    return row


@router.get("/answers/{answer_id}/evidence")
def inspect_evidence(
    answer_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> list[dict[str, object]]:
    _answer(answer_id, workspace_id, principal, session)
    return _citations(session, workspace_id, [answer_id]).get(answer_id, [])


@router.get("/citations/{citation_id}")
def inspect_citation(
    citation_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    _permit(principal)
    answer_id = session.scalar(
        select(ResearchCitation.answer_id).where(
            ResearchCitation.workspace_id == workspace_id,
            ResearchCitation.id == citation_id,
            ResearchCitation.deleted_at.is_(None),
        )
    )
    if answer_id is not None:
        for item in inspect_evidence(answer_id, workspace_id, principal, session):
            if item["id"] == citation_id:
                return item
    raise AppError(ErrorCode.NOT_FOUND, "Citation is unavailable.")


def _retrieve(
    query: str,
    conversation: ResearchConversation,
    principal: Principal,
    session: Session,
    settings: Settings,
) -> list[Evidence]:
    words = sorted(
        (word for word in terms(query) if len(word) <= 48),
        key=lambda token: (-len(token), token),
    )[:12]
    if not words:
        return []
    hits = search_documents(
        q=" OR ".join(words)[:290],
        workspace_id=conversation.workspace_id,
        principal=principal,
        session=session,
        document_ids=conversation.documents or None,
        document_type=None,
        status=None,
        offset=0,
        limit=18,
    )["items"]
    if not isinstance(hits, list):
        return []
    identifiers = [item["passageId"] for item in hits if isinstance(item, dict)]
    if settings.embeddings_provider == "hash":
        hybrid = semantic_rank(
            session,
            workspace_id=conversation.workspace_id,
            query=query,
            settings=settings,
            document_ids=set(conversation.documents) or None,
            limit=18,
        )
        ranks: dict[UUID, float] = {}
        for group in (identifiers, [UUID(item["passageId"]) for item in hybrid["results"]]):
            for position, identifier in enumerate(group, 1):
                ranks[identifier] = ranks.get(identifier, 0.0) + 1 / (60 + position)
        identifiers = sorted(ranks, key=lambda identifier: (-ranks[identifier], identifier))[:18]
    query_stmt = _usable_passages(conversation.workspace_id).where(
        DocumentPassage.id.in_(identifiers)
    )
    if conversation.documents:
        query_stmt = query_stmt.where(ResearchFile.id.in_(conversation.documents))
    mapped = {
        passage.id: Evidence(
            passage.id,
            file.id,
            passage.run_id,
            file.name,
            passage.page_number,
            passage.text,
            passage.section,
        )
        for passage, file in session.execute(query_stmt)
    }
    return [mapped[identifier] for identifier in identifiers if identifier in mapped]


@router.post("/conversations/{conversation_id}/messages", status_code=201)
def submit_question(
    request: Request,
    conversation_id: UUID,
    body: Question,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    key: RetryKey = None,
) -> dict[str, object]:
    conversation = _conversation(conversation_id, workspace_id, principal, session, lock=True)
    if conversation.archived:
        raise AppError(ErrorCode.CONFLICT, "Unarchive the conversation before asking a question.")
    _validate_documents(session, workspace_id, conversation.documents)
    record, replay = begin_idempotent(
        session,
        principal,
        key,
        "POST",
        str(request.url.path).removesuffix("/stream"),
        body.model_dump(),
    )
    if replay is not None:
        identifier = UUID(replay.body["id"])
        answer = _answer(identifier, workspace_id, principal, session)
        return _message_body(
            answer, _citations(session, workspace_id, [identifier]).get(identifier, [])
        )

    settings: Settings = request.app.state.settings
    provider = (
        compatible_provider(settings)
        if settings.assistant_provider == "http"
        else get_provider(settings.assistant_provider)
    )
    query = body.question
    if re.search(r"\b(this|previous|that|above|second|these)\b", query, re.I):
        previous = session.scalar(
            _message_query(workspace_id, conversation.id)
            .where(ResearchMessage.role == "user")
            .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
            .limit(1)
        )
        if previous is not None:
            query = f"{query} {previous.content[:300]}"
    quotes = select_quotes(
        provider,
        query,
        _retrieve(query, conversation, principal, session, settings),
        settings.assistant_context_chars,
    )
    scope = {
        "workspace_id": workspace_id,
        "conversation_id": conversation_id,
        "created_by": principal.user_id,
        "updated_by": principal.user_id,
    }
    moment = datetime.now(UTC)
    question = ResearchMessage(
        **scope, role="user", content=body.question, status="completed", created_at=moment
    )
    session.add(question)
    session.flush()
    answer = ResearchMessage(
        **scope,
        created_at=moment + timedelta(microseconds=1),
        role="assistant",
        provider=provider.name,
        content=(
            "Relevant excerpts from your sources."
            if quotes
            else "The selected sources did not provide enough matching evidence."
        ),
        status="completed" if quotes else "insufficient_evidence",
    )
    session.add(answer)
    conversation.updated_at = datetime.now(UTC)
    session.flush()
    for source, quote in quotes:
        session.add(
            ResearchCitation(
                workspace_id=workspace_id,
                answer_id=answer.id,
                passage_id=source.passage_id,
                quotation=quote,
                created_by=principal.user_id,
                updated_by=principal.user_id,
            )
        )
    if record is not None:
        complete_idempotent(record, 201, {"id": str(answer.id)}, {}, result_id=answer.id)
    session.commit()
    return _message_body(answer, _citations(session, workspace_id, [answer.id]).get(answer.id, []))


@router.post("/conversations/{conversation_id}/messages/stream")
def stream_question(
    request: Request,
    conversation_id: UUID,
    body: Question,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    key: RetryKey = None,
) -> StreamingResponse:
    _conversation(conversation_id, workspace_id, principal, session)
    session.rollback()

    def deliver() -> Iterator[str]:
        yield "event: accepted\ndata: {}\n\n"
        try:
            with contextmanager(get_session)(request) as scoped:
                result = submit_question(
                    request, conversation_id, body, workspace_id, principal, scoped, key
                )
        except AppError as exc:
            yield (
                "event: error\ndata: "
                + json.dumps({"detail": exc.detail, "code": exc.code})
                + "\n\n"
            )
        else:
            payload = json.dumps(jsonable_encoder(result))
            yield f"event: completed\ndata: {payload}\n\n"

    return StreamingResponse(
        deliver(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


Tag = Annotated[str, Field(min_length=1, max_length=80)]


class SaveInput(Body):
    answer_id: UUID
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=4000)
    tags: list[Tag] = Field(default_factory=list, max_length=20)


class SavePatch(Body):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=4000)
    tags: list[Tag] | None = Field(default=None, max_length=20)


def _saved_query(workspace: UUID, principal: Principal) -> Select[tuple[SavedResearchAnswer]]:
    _permit(principal)
    active_conversations = _live_conversations(workspace, principal).with_only_columns(
        ResearchConversation.id
    )
    return (
        select(SavedResearchAnswer)
        .join(ResearchMessage, ResearchMessage.id == SavedResearchAnswer.answer_id)
        .where(
            SavedResearchAnswer.workspace_id == workspace,
            SavedResearchAnswer.owner_id == principal.user_id,
            SavedResearchAnswer.deleted_at.is_(None),
            ResearchMessage.workspace_id == workspace,
            ResearchMessage.deleted_at.is_(None),
            ResearchMessage.conversation_id.in_(active_conversations),
        )
    )


def _saved_body(row: SavedResearchAnswer) -> dict[str, object]:
    return {
        "id": row.id,
        "answerId": row.answer_id,
        "title": row.title,
        "notes": row.notes,
        "tags": row.tags,
        "createdAt": row.created_at.isoformat().replace("+00:00", "Z"),
    }


def _saved(
    identifier: UUID, workspace: UUID, principal: Principal, session: Session
) -> SavedResearchAnswer:
    row = session.scalar(
        _saved_query(workspace, principal).where(SavedResearchAnswer.id == identifier)
    )
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Saved answer not found.")
    return row


@router.post("/saved-answers", status_code=201)
def create_saved_answer(
    body: SaveInput,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    answer = _answer(body.answer_id, workspace_id, principal, session)
    _conversation(answer.conversation_id, workspace_id, principal, session, lock=True)
    row = session.scalar(
        select(SavedResearchAnswer).where(
            SavedResearchAnswer.workspace_id == workspace_id,
            SavedResearchAnswer.answer_id == answer.id,
            SavedResearchAnswer.owner_id == principal.user_id,
        )
    )
    if row is None:
        row = SavedResearchAnswer(
            workspace_id=workspace_id,
            answer_id=answer.id,
            owner_id=principal.user_id,
            created_by=principal.user_id,
            updated_by=principal.user_id,
            title=body.title,
            notes=body.notes,
            tags=body.tags,
        )
        session.add(row)
    elif row.deleted_at is not None:
        row.deleted_at = None
        row.deleted_by = None
        row.title, row.notes, row.tags = body.title, body.notes, body.tags
    session.commit()
    return _saved_body(row)


@router.get("/saved-answers")
def list_saved_answers(
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    offset: Offset = 0,
    limit: PageSize = 30,
) -> list[dict[str, object]]:
    rows = session.scalars(
        _saved_query(workspace_id, principal)
        .order_by(SavedResearchAnswer.created_at.desc(), SavedResearchAnswer.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [_saved_body(row) for row in rows]


@router.get("/saved-answers/{saved_id}")
def inspect_saved_answer(
    saved_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    row = _saved(saved_id, workspace_id, principal, session)
    answer = _answer(row.answer_id, workspace_id, principal, session)
    original = session.scalar(
        _message_query(workspace_id, answer.conversation_id)
        .where(ResearchMessage.role == "user", ResearchMessage.created_at < answer.created_at)
        .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
        .limit(1)
    )
    return {
        **_saved_body(row),
        "conversationId": answer.conversation_id,
        "question": original.content if original is not None else None,
        "answer": _message_body(
            answer, _citations(session, workspace_id, [answer.id]).get(answer.id, [])
        ),
    }


@router.patch("/saved-answers/{saved_id}")
def patch_saved_answer(
    saved_id: UUID,
    body: SavePatch,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    row = _saved(saved_id, workspace_id, principal, session)
    if body.title is not None:
        row.title = body.title
    if body.notes is not None:
        row.notes = body.notes
    if body.tags is not None:
        row.tags = body.tags
    row.updated_by = principal.user_id
    row.version += 1
    session.commit()
    return _saved_body(row)


@router.delete("/saved-answers/{saved_id}", status_code=204)
def delete_saved_answer(
    saved_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> Response:
    row = _saved(saved_id, workspace_id, principal, session)
    row.deleted_at = datetime.now(UTC)
    row.deleted_by = principal.user_id
    session.commit()
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages/{message_id}")
def inspect_message(
    conversation_id: UUID,
    message_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    _conversation(conversation_id, workspace_id, principal, session)
    row = session.scalar(
        _message_query(workspace_id, conversation_id).where(ResearchMessage.id == message_id)
    )
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Message not found.")
    sources = _citations(session, workspace_id, [row.id]) if row.role == "assistant" else {}
    return _message_body(row, sources.get(row.id, []))


@router.get("/saved-answers/{saved_id}/export")
def export_saved_answer(
    saved_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> Response:
    content = inspect_saved_answer(saved_id, workspace_id, principal, session)
    return Response(
        json.dumps(jsonable_encoder(content), ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="researchos-answer.json"',
            "Cache-Control": "private, no-store",
        },
    )
