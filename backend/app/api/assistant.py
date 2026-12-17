"""Workspace- and owner-scoped Ask ResearchOS endpoints."""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Select, delete, select
from sqlalchemy.orm import Session

from app.api.concurrency import begin_idempotent
from app.assistant.runtime import (
    TRASH_RETENTION,
    StreamEmitter,
    citations_for_answers,
    execute_operation,
    message_body,
    message_query,
    permit,
    provider_status,
    sse_event,
    usable_passages,
)
from app.audit.events import record_change
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.session import get_session
from app.identity.principal import Principal
from app.identity.tenancy import get_principal, require_workspace
from app.models.assistant import (
    ResearchCitation,
    ResearchConversation,
    ResearchMessage,
    SavedResearchAnswer,
)
from app.models.knowledge import ResearchFile
from app.models.projects import Project
from app.models.trash import TrashItem

logger = logging.getLogger("researchos.assistant.api")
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


def _live_conversations(
    workspace: UUID, principal: Principal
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
    permit(principal)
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


def _validate_documents(session: Session, workspace: UUID, documents: list[UUID]) -> None:
    if not documents:
        return
    eligible = set(
        session.scalars(
            usable_passages(workspace)
            .with_only_columns(ResearchFile.id)
            .where(ResearchFile.id.in_(documents))
            .distinct()
        )
    )
    if eligible != set(documents):
        raise AppError(
            ErrorCode.NOT_FOUND, "One or more documents are unavailable for this scope."
        )


@router.get("/provider")
def assistant_provider(
    request: Request,
    workspace_id: Workspace,
    principal: Actor,
) -> dict[str, object]:
    permit(principal)
    settings: Settings = request.app.state.settings
    return provider_status(request.app, settings)


@router.get("/documents")
def eligible_documents(
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    q: Annotated[str, Query(max_length=100)] = "",
    offset: Offset = 0,
    limit: PageSize = 30,
) -> list[dict[str, object]]:
    permit(principal)
    query = usable_passages(workspace_id).with_only_columns(
        ResearchFile.id, ResearchFile.name
    )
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
    permit(principal)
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
    permit(principal)
    query = _live_conversations(workspace_id, principal).where(
        ResearchConversation.archived == archived
    )
    return [
        _conversation_body(row)
        for row in session.scalars(
            query.order_by(
                ResearchConversation.updated_at.desc(), ResearchConversation.id.desc()
            )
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
    return _conversation_body(
        _conversation(conversation_id, workspace_id, principal, session)
    )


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


def _message_body(
    row: ResearchMessage, citations: list[dict[str, object]]
) -> dict[str, object]:
    return message_body(row, citations)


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
            message_query(workspace_id, conversation_id)
            .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    citations = citations_for_answers(
        session, workspace_id, [row.id for row in rows if row.role == "assistant"]
    )
    return [
        _message_body(row, citations.get(row.id, [])) for row in reversed(rows)
    ]


def _answer(
    answer_id: UUID,
    workspace: UUID,
    principal: Principal,
    session: Session,
) -> ResearchMessage:
    permit(principal)
    owned = _live_conversations(workspace, principal).with_only_columns(
        ResearchConversation.id
    )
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
    return citations_for_answers(session, workspace_id, [answer_id]).get(answer_id, [])


@router.get("/citations/{citation_id}")
def inspect_citation(
    citation_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    permit(principal)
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
        message_query(workspace_id, conversation_id).where(
            ResearchMessage.id == message_id
        )
    )
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Message not found.")
    sources = (
        citations_for_answers(session, workspace_id, [row.id])
        if row.role == "assistant"
        else {}
    )
    return _message_body(row, sources.get(row.id, []))
def _terminal_state(state: str) -> bool:
    return state in {"completed", "cancelled", "failed"}


def _persisted_generation(
    session: Session,
    workspace_id: UUID,
    conversation_id: UUID,
    request_id: UUID,
) -> ResearchMessage | None:
    return session.scalar(
        select(ResearchMessage).where(
            ResearchMessage.workspace_id == workspace_id,
            ResearchMessage.conversation_id == conversation_id,
            ResearchMessage.role == "assistant",
            ResearchMessage.request_id == request_id,
            ResearchMessage.deleted_at.is_(None),
        )
    )


def _cancel_payload(
    operation: dict[str, object],
    row: ResearchMessage | None,
    *,
    workspace_id: UUID,
    session: Session,
) -> dict[str, object]:
    payload: dict[str, object] = dict(operation)
    if row is not None:
        payload["messageId"] = str(row.id)
        payload["status"] = row.status
        citations = citations_for_answers(session, workspace_id, [row.id]).get(row.id, [])
        payload["message"] = message_body(row, citations)
    return payload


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
    path = str(request.url.path).removesuffix("/stream")
    record, replay = begin_idempotent(
        session,
        principal,
        key,
        "POST",
        path,
        body.model_dump(),
    )
    if replay is not None:
        identifier = UUID(str(replay.body["id"]))
        answer = _answer(identifier, workspace_id, principal, session)
        citations = citations_for_answers(session, workspace_id, [identifier]).get(identifier, [])
        return _message_body(answer, citations)
    idempotency_id = record.id if record is not None else None
    session.commit()

    request_id = uuid4()
    registry = request.app.state.assistant_operations
    registry.register(
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        owner_id=principal.user_id,
        request_id=request_id,
    )
    settings: Settings = request.app.state.settings
    result = asyncio.run(
        execute_operation(
            request.app,
            settings,
            principal,
            workspace_id,
            conversation_id,
            body.question,
            request_id,
            idempotency_id,
            stream_mode=False,
            emitter=None,
        )
    )
    if result.error is not None:
        raise result.error
    if result.body is None:
        raise AppError(ErrorCode.INTERNAL, "An unexpected error occurred.")
    return result.body


class _DisconnectAwareStreamingResponse(StreamingResponse):
    """Ensure a client disconnect tears down the backing generation immediately.

    Starlette cancels ``stream_response`` when the client goes away, which may
    interrupt the task outside ``body_iterator.__anext__``. Relying solely on
    the async generator's ``finally`` block can therefore delay or skip the
    cancellation request. A synchronous hook in the response's own ``finally``
    always runs, on both normal completion and disconnect.
    """

    def __init__(
        self,
        content: AsyncIterator[str],
        *,
        on_close: Callable[[], None],
        **kwargs: Any,
    ) -> None:
        super().__init__(content, **kwargs)
        self._on_close = on_close

    async def stream_response(self, send: Any) -> None:
        try:
            await super().stream_response(send)
        finally:
            self._on_close()


def _streaming_response(
    request: Request,
    workspace_id: UUID,
    principal: Principal,
    conversation_id: UUID,
    question: str,
    idempotency_id: UUID | None,
) -> StreamingResponse:
    request_id = uuid4()
    registry = request.app.state.assistant_operations
    settings: Settings = request.app.state.settings
    emitter = StreamEmitter()
    completed = threading.Event()
    registry.register(
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        owner_id=principal.user_id,
        request_id=request_id,
    )

    def worker() -> None:
        try:
            asyncio.run(
                execute_operation(
                    request.app,
                    settings,
                    principal,
                    workspace_id,
                    conversation_id,
                    question,
                    request_id,
                    idempotency_id,
                    stream_mode=True,
                    emitter=emitter,
                )
            )
        except BaseException:
            logger.exception("assistant_stream_worker_failed")
            try:
                emitter.emit(
                    "error",
                    {
                        "code": "INTERNAL",
                        "detail": "An unexpected error occurred.",
                        "requestId": str(request_id),
                        "retryable": True,
                    },
                )
            except Exception:
                logger.exception("assistant_stream_error_emit_failed")
        finally:
            completed.set()
            emitter.close()

    thread = threading.Thread(
        target=worker,
        name=f"assistant-{request_id}",
        daemon=True,
    )
    thread.start()

    def close_operation() -> None:
        if not completed.is_set():
            registry.request_cancel(
                request_id,
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                owner_id=principal.user_id,
            )
            thread.join(timeout=0.2)
        else:
            thread.join(timeout=1.0)

    async def deliver() -> AsyncIterator[str]:
        try:
            while True:
                try:
                    event = emitter.queue.get_nowait()
                except queue.Empty:
                    if completed.is_set() and emitter.queue.empty():
                        break
                    await asyncio.sleep(0.02)
                    continue
                if event is None:
                    break
                yield event
        finally:
            close_operation()

    return _DisconnectAwareStreamingResponse(
        deliver(),
        on_close=close_operation,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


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
    conversation = _conversation(conversation_id, workspace_id, principal, session, lock=True)
    if conversation.archived:
        raise AppError(ErrorCode.CONFLICT, "Unarchive the conversation before asking a question.")
    _validate_documents(session, workspace_id, conversation.documents)
    path = str(request.url.path).removesuffix("/stream")
    record, replay = begin_idempotent(
        session,
        principal,
        key,
        "POST",
        path,
        body.model_dump(),
    )
    if replay is not None:
        identifier = UUID(str(replay.body["id"]))
        answer = _answer(identifier, workspace_id, principal, session)
        details = answer.details if isinstance(answer.details, dict) else {}
        stored = details.get("_streamEvents")
        if isinstance(stored, list) and stored and all(isinstance(item, str) for item in stored):
            events = [str(item) for item in stored]
        else:
            citations = citations_for_answers(session, workspace_id, [identifier]).get(
                identifier, []
            )
            events = [
                sse_event(
                    "accepted",
                    {
                        "requestId": str(answer.request_id) if answer.request_id else None,
                        "provider": answer.provider,
                        "mode": answer.response_mode,
                        "streaming": bool(answer.response_mode != "direct"),
                        "verificationPending": False,
                    },
                ),
                sse_event("completed", _message_body(answer, citations)),
            ]
        return StreamingResponse(
            iter(events),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )
    idempotency_id = record.id if record is not None else None
    session.commit()
    return _streaming_response(
        request,
        workspace_id,
        principal,
        conversation_id,
        body.question,
        idempotency_id,
    )


@router.post("/conversations/{conversation_id}/messages/{request_id}/cancel")
def cancel_generation(
    request: Request,
    response: Response,
    conversation_id: UUID,
    request_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    permit(principal)
    _conversation(conversation_id, workspace_id, principal, session)
    registry = request.app.state.assistant_operations
    operation = registry.request_cancel(
        request_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        owner_id=principal.user_id,
    )
    if operation is not None:
        snapshot = registry.snapshot(operation)
        if not _terminal_state(str(snapshot.get("state"))):
            registry.wait_terminal(operation, timeout=1.0)
            snapshot = registry.snapshot(operation)
        state = str(snapshot.get("state"))
        response.status_code = 200 if _terminal_state(state) else 202
        row = (
            _persisted_generation(session, workspace_id, conversation_id, request_id)
            if _terminal_state(state)
            else None
        )
        return _cancel_payload(
            snapshot,
            row,
            workspace_id=workspace_id,
            session=session,
        )
    row = _persisted_generation(session, workspace_id, conversation_id, request_id)
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Generation not found.")
    state = "cancelled" if row.status == "cancelled" else "completed"
    finished = row.created_at.isoformat().replace("+00:00", "Z")
    snapshot: dict[str, object] = {
        "requestId": str(request_id),
        "conversationId": str(conversation_id),
        "state": state,
        "messageId": str(row.id),
        "cancelRequested": state == "cancelled",
        "createdAt": finished,
        "finishedAt": finished,
    }
    response.status_code = 200
    return _cancel_payload(
        snapshot,
        row,
        workspace_id=workspace_id,
        session=session,
    )


Tag = Annotated[str, Field(min_length=1, max_length=80)]


class SaveInput(Body):
    answer_id: UUID = Field(validation_alias=AliasChoices("answer_id", "answerId"))
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=4000)
    tags: list[Tag] = Field(default_factory=list, max_length=20)
    project_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("project_id", "projectId"),
    )


class SavePatch(Body):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=4000)
    tags: list[Tag] | None = Field(default=None, max_length=20)
    project_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("project_id", "projectId"),
    )
    archived: bool | None = None


SAVED_TRASH_TYPE = "saved_answer"


def _person(principal: Principal) -> dict[str, object]:
    words = [word for word in principal.display_name.split() if word]
    initials = "".join(word[0].upper() for word in words[:2]) or "U"
    return {
        "id": str(principal.user_id),
        "name": principal.display_name,
        "initials": initials,
        "role": principal.role,
    }


def _validated_project(
    session: Session, workspace_id: UUID, project_id: UUID | None
) -> UUID | None:
    if project_id is None:
        return None
    project = session.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.workspace_id == workspace_id,
            Project.deleted_at.is_(None),
        )
    )
    if project is None:
        raise AppError(ErrorCode.NOT_FOUND, "Research project not found.")
    return project.id


def _saved_query(workspace: UUID, principal: Principal) -> Select[tuple[SavedResearchAnswer]]:
    permit(principal)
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


def _saved_any(
    saved_id: UUID, workspace: UUID, principal: Principal, session: Session
) -> SavedResearchAnswer | None:
    permit(principal)
    return session.scalar(
        select(SavedResearchAnswer)
        .where(
            SavedResearchAnswer.id == saved_id,
            SavedResearchAnswer.workspace_id == workspace,
            SavedResearchAnswer.owner_id == principal.user_id,
        )
        .with_for_update()
    )


def _saved_body(row: SavedResearchAnswer) -> dict[str, object]:
    return {
        "id": row.id,
        "answerId": row.answer_id,
        "title": row.title,
        "notes": row.notes,
        "tags": row.tags,
        "projectId": row.project_id,
        "archived": row.archived,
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


def _saved_trash_items(
    session: Session, workspace: UUID, saved_id: UUID
) -> list[TrashItem]:
    return list(
        session.scalars(
            select(TrashItem).where(
                TrashItem.workspace_id == workspace,
                TrashItem.artifact_type == SAVED_TRASH_TYPE,
                TrashItem.artifact_id == saved_id,
            )
        )
    )


def _remove_saved_trash(session: Session, workspace: UUID, saved_id: UUID) -> None:
    session.execute(
        delete(TrashItem).where(
            TrashItem.workspace_id == workspace,
            TrashItem.artifact_type == SAVED_TRASH_TYPE,
            TrashItem.artifact_id == saved_id,
        )
    )


def _add_saved_trash(
    session: Session,
    workspace_id: UUID,
    principal: Principal,
    row: SavedResearchAnswer,
    now: datetime,
) -> None:
    _remove_saved_trash(session, workspace_id, row.id)
    session.add(
        TrashItem(
            workspace_id=workspace_id,
            artifact_type=SAVED_TRASH_TYPE,
            artifact_id=row.id,
            label=row.title,
            project_id=row.project_id,
            deleted_by_person=_person(principal),
            expires_at=now + TRASH_RETENTION,
            artifact={
                "id": str(row.id),
                "answerId": str(row.answer_id),
                "title": row.title,
                "tags": list(row.tags),
            },
            related={},
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
    )


@router.post("/saved-answers", status_code=201)
def create_saved_answer(
    body: SaveInput,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    answer = _answer(body.answer_id, workspace_id, principal, session)
    _conversation(answer.conversation_id, workspace_id, principal, session, lock=True)
    project_id = _validated_project(session, workspace_id, body.project_id)
    row = session.scalar(
        select(SavedResearchAnswer).where(
            SavedResearchAnswer.workspace_id == workspace_id,
            SavedResearchAnswer.answer_id == answer.id,
            SavedResearchAnswer.owner_id == principal.user_id,
        )
    )
    if row is not None and row.deleted_at is not None:
        now = datetime.now(UTC)
        items = _saved_trash_items(session, workspace_id, row.id)
        if row.deleted_at + TRASH_RETENTION <= now or any(
            item.expires_at <= now for item in items
        ):
            raise AppError(
                ErrorCode.GONE,
                "The retention period for restoring this saved answer has expired.",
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
            project_id=project_id,
            archived=False,
        )
        session.add(row)
        action = "assistant.saved_answer.create"
    elif row.deleted_at is not None:
        _remove_saved_trash(session, workspace_id, row.id)
        row.deleted_at = None
        row.deleted_by = None
        row.title = body.title
        row.notes = body.notes
        row.tags = body.tags
        row.project_id = project_id
        row.archived = False
        row.updated_by = principal.user_id
        row.version += 1
        action = "assistant.saved_answer.restore"
    else:
        return _saved_body(row)
    session.flush()
    record_change(
        session,
        principal=principal,
        workspace_id=workspace_id,
        action=action,
        target_type="saved_research_answer",
        target_id=row.id,
        project_id=row.project_id,
    )
    session.commit()
    return _saved_body(row)


@router.get("/saved-answers")
def list_saved_answers(
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    archived: bool = False,
    project_id: UUID | None = Query(default=None, alias="projectId"),
    offset: Offset = 0,
    limit: PageSize = 30,
) -> list[dict[str, object]]:
    query = _saved_query(workspace_id, principal).where(
        SavedResearchAnswer.archived == archived
    )
    if project_id is not None:
        query = query.where(SavedResearchAnswer.project_id == project_id)
    rows = session.scalars(
        query.order_by(
            SavedResearchAnswer.created_at.desc(), SavedResearchAnswer.id.desc()
        )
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
        message_query(workspace_id, answer.conversation_id)
        .where(
            ResearchMessage.role == "user",
            ResearchMessage.created_at < answer.created_at,
        )
        .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
        .limit(1)
    )
    citations = citations_for_answers(session, workspace_id, [answer.id]).get(answer.id, [])
    return {
        **_saved_body(row),
        "conversationId": answer.conversation_id,
        "question": original.content if original is not None else None,
        "answer": _message_body(answer, citations),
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
    changed: list[str] = []
    if body.title is not None and body.title != row.title:
        row.title = body.title
        changed.append("title")
    if body.notes is not None and body.notes != row.notes:
        row.notes = body.notes
        changed.append("notes")
    if body.tags is not None and body.tags != row.tags:
        row.tags = body.tags
        changed.append("tags")
    if "project_id" in body.model_fields_set:
        project_id = _validated_project(session, workspace_id, body.project_id)
        if project_id != row.project_id:
            row.project_id = project_id
            changed.append("projectId")
    if body.archived is not None and body.archived != row.archived:
        row.archived = body.archived
        changed.append("archived")
    if changed:
        row.updated_by = principal.user_id
        row.version += 1
        record_change(
            session,
            principal=principal,
            workspace_id=workspace_id,
            action="assistant.saved_answer.update",
            target_type="saved_research_answer",
            target_id=row.id,
            project_id=row.project_id,
            changed_fields=changed,
        )
        session.commit()
    return _saved_body(row)


@router.post("/saved-answers/{saved_id}/restore")
def restore_saved_answer(
    saved_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> dict[str, object]:
    row = _saved_any(saved_id, workspace_id, principal, session)
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Saved answer not found.")
    _answer(row.answer_id, workspace_id, principal, session)
    if row.deleted_at is None:
        return _saved_body(row)
    now = datetime.now(UTC)
    items = _saved_trash_items(session, workspace_id, row.id)
    if row.deleted_at + TRASH_RETENTION <= now or any(
        item.expires_at <= now for item in items
    ):
        raise AppError(
            ErrorCode.GONE,
            "The retention period for restoring this saved answer has expired.",
        )
    _remove_saved_trash(session, workspace_id, row.id)
    row.deleted_at = None
    row.deleted_by = None
    row.updated_by = principal.user_id
    row.version += 1
    record_change(
        session,
        principal=principal,
        workspace_id=workspace_id,
        action="assistant.saved_answer.restore",
        target_type="saved_research_answer",
        target_id=row.id,
        project_id=row.project_id,
    )
    session.commit()
    return _saved_body(row)


def _permanent_delete_saved(
    saved_id: UUID,
    workspace_id: UUID,
    principal: Principal,
    session: Session,
) -> Response:
    row = _saved_any(saved_id, workspace_id, principal, session)
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Saved answer not found.")
    if row.deleted_at is None:
        raise AppError(
            ErrorCode.CONFLICT,
            "Move the saved answer to Trash before permanently deleting it.",
        )
    now = datetime.now(UTC)
    items = _saved_trash_items(session, workspace_id, row.id)
    retention_elapsed = row.deleted_at + TRASH_RETENTION <= now
    trash_expired = any(item.expires_at <= now for item in items)
    if not retention_elapsed and not trash_expired:
        raise AppError(
            ErrorCode.CONFLICT,
            "This saved answer is still within the Trash retention period.",
        )
    _remove_saved_trash(session, workspace_id, row.id)
    session.delete(row)
    session.flush()
    record_change(
        session,
        principal=principal,
        workspace_id=workspace_id,
        action="assistant.saved_answer.permanent_delete",
        target_type="saved_research_answer",
        target_id=saved_id,
    )
    session.commit()
    return Response(status_code=204)


@router.delete("/saved-answers/{saved_id}")
def delete_saved_answer(
    saved_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
    permanent: bool = False,
) -> Response:
    if permanent:
        return _permanent_delete_saved(saved_id, workspace_id, principal, session)
    row = _saved(saved_id, workspace_id, principal, session)
    now = datetime.now(UTC)
    row.deleted_at = now
    row.deleted_by = principal.user_id
    row.version += 1
    _add_saved_trash(session, workspace_id, principal, row, now)
    record_change(
        session,
        principal=principal,
        workspace_id=workspace_id,
        action="assistant.saved_answer.delete",
        target_type="saved_research_answer",
        target_id=row.id,
        project_id=row.project_id,
    )
    session.commit()
    return Response(status_code=204)


@router.delete("/saved-answers/{saved_id}/permanent")
@router.post("/saved-answers/{saved_id}/permanent")
def permanently_delete_saved_answer(
    saved_id: UUID,
    workspace_id: Workspace,
    principal: Actor,
    session: Db,
) -> Response:
    return _permanent_delete_saved(saved_id, workspace_id, principal, session)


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


__all__ = ["router"]
