"""Execution runtime for Ask ResearchOS generation, validation and persistence."""

from __future__ import annotations

import asyncio
import json
import logging
import queue
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy import Connection, Select, delete, event, func, select, text
from sqlalchemy.orm import Session, SessionTransaction

from app.api.concurrency import complete_idempotent
from app.api.intelligence import search_documents
from app.assistant.evidence import EvidenceConflict, analyze_conflicts
from app.assistant.followup import (
    FollowUpContext,
    FollowUpDocument,
    ResolvedFollowUp,
    resolve_followup,
)
from app.assistant.http_provider import compatible_provider
from app.assistant.operations import AssistantOperationRegistry
from app.assistant.service import (
    Evidence,
    GenerationRequest,
    LocalExcerptProvider,
    ProviderOutput,
    ProviderResult,
    bounded_evidence,
    get_provider,
    parse_provider_output,
    terms,
)
from app.assistant.validation import (
    VerifiedCitation,
    validate_provider_output,
)
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.session import WORKSPACE_SETTING
from app.identity.principal import Principal
from app.intelligence.embeddings import semantic_rank
from app.models.assistant import (
    ResearchCitation,
    ResearchConversation,
    ResearchMessage,
)
from app.models.idempotency import IdempotencyKey
from app.models.intelligence import DocumentPassage, DocumentProcessingRun
from app.models.knowledge import ResearchFile
from app.permissions import Permission
from app.permissions.artifacts import require_workspace_permission

logger = logging.getLogger("researchos.assistant")
TRASH_RETENTION = timedelta(days=30)
_LOCAL_INSUFFICIENT = "The selected sources did not provide enough matching evidence."


def _canonical(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def usable_passages(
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


def message_query(workspace: UUID, conversation: UUID) -> Select[tuple[ResearchMessage]]:
    return select(ResearchMessage).where(
        ResearchMessage.workspace_id == workspace,
        ResearchMessage.conversation_id == conversation,
        ResearchMessage.deleted_at.is_(None),
    )


def citation_body(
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


def citations_for_answers(
    session: Session, workspace: UUID, answer_ids: list[UUID]
) -> dict[UUID, list[dict[str, object]]]:
    results: dict[UUID, list[dict[str, object]]] = {}
    if not answer_ids:
        return results
    rows = session.execute(
        usable_passages(workspace, historical=True)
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
                citation_body(citation, source, file)
            )
    return results


def _sanitize_public_details(
    details: dict[str, Any], citations: list[dict[str, object]], source_unavailable: bool
) -> dict[str, Any]:
    public = {
        str(key): value
        for key, value in details.items()
        if not str(key).startswith("_")
    }
    if source_unavailable:
        return {}
    accessible_ids = {str(item.get("passageId")) for item in citations}
    conflicts = public.get("conflicts")
    if isinstance(conflicts, list):
        filtered: list[Any] = []
        for conflict in conflicts:
            if not isinstance(conflict, dict):
                continue
            sides = conflict.get("sides")
            if not isinstance(sides, list) or len(sides) < 2:
                continue
            side_ids = [
                str(side.get("passageId")) for side in sides if isinstance(side, dict)
            ]
            if len(side_ids) == len(sides) and all(
                identifier in accessible_ids for identifier in side_ids
            ):
                filtered.append(conflict)
        public["conflicts"] = filtered
    for key in ("points", "claims"):
        items = public.get(key)
        if isinstance(items, list):
            kept: list[Any] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                passage_ids = [str(value) for value in (item.get("passageIds") or [])]
                if not passage_ids or all(value in accessible_ids for value in passage_ids):
                    kept.append(item)
            public[key] = kept
    return _canonical(public)


def message_body(
    row: ResearchMessage, citations: list[dict[str, object]]
) -> dict[str, object]:
    status = row.status
    content = row.content
    source_unavailable = False
    if row.role == "assistant" and (
        row.status == "source_unavailable"
        or (row.status == "completed" and not citations)
    ):
        status = "source_unavailable"
        content = "The original evidence is no longer accessible."
        source_unavailable = True
    details = row.details if isinstance(row.details, dict) else {}
    public = _sanitize_public_details(details, citations, source_unavailable)
    conflicts = public.get("conflicts", []) if isinstance(public, dict) else []
    unsupported = (
        public.get("unsupportedClaims", []) if isinstance(public, dict) else []
    )
    points = public.get("points", []) if isinstance(public, dict) else []
    return {
        "id": row.id,
        "role": row.role,
        "content": content,
        "status": status,
        "provider": row.provider,
        "createdAt": row.created_at.isoformat().replace("+00:00", "Z"),
        "requestId": str(row.request_id) if row.request_id is not None else None,
        "responseMode": row.response_mode,
        "citations": citations,
        "conflicts": conflicts,
        "unsupportedClaims": unsupported,
        "points": points,
        "details": public,
    }


@contextmanager
def session_scope(app: Any, principal: Principal) -> Iterator[Session]:
    """Create a workspace-scoped SQLAlchemy session outside the request thread."""
    factory = app.state.session_factory
    session: Session = factory()
    workspace_id = principal.workspace_id

    @event.listens_for(session, "after_begin")
    def configure(
        _session: Session, transaction: SessionTransaction, connection: Connection
    ) -> None:
        if transaction.nested:
            return
        connection.execute(
            text("SELECT set_config(:setting, :workspace_id, true)"),
            {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_id)},
        )

    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def permit(principal: Principal) -> None:
    require_workspace_permission(principal, Permission.ARTIFACT_READ)


def resolve_provider(
    app: Any, settings: Settings
) -> tuple[Any, bool, bool]:
    """Return (provider, fallback_available, fallback_active)."""
    override = getattr(app.state, "assistant_provider_override", None)
    fallback_available = bool(settings.assistant_fallback_to_local)
    if override is not None:
        return override, fallback_available, False
    if settings.assistant_provider == "http":
        try:
            return compatible_provider(settings), fallback_available, False
        except AppError:
            if fallback_available:
                return LocalExcerptProvider(), True, True
            raise
    if settings.assistant_provider == "local":
        return get_provider("local"), fallback_available, False
    return get_provider(settings.assistant_provider), fallback_available, False


def provider_status(app: Any, settings: Settings) -> dict[str, object]:
    override = getattr(app.state, "assistant_provider_override", None)
    provider: Any | None = None
    configured = False
    fallback_active = False
    error: str | None = None
    if override is not None:
        provider = override
        configured = True
    elif settings.assistant_provider == "http":
        try:
            provider = compatible_provider(settings)
            configured = True
        except AppError as exc:
            if settings.assistant_fallback_to_local:
                provider = LocalExcerptProvider()
                fallback_active = True
            else:
                error = exc.detail
    elif settings.assistant_provider == "local":
        provider = get_provider("local")
        configured = True
    else:
        error = "No ResearchOS assistant provider is configured."
    mode = getattr(provider, "mode", "disabled") if provider is not None else "disabled"
    model = getattr(provider, "model", None) if provider is not None else None
    return {
        "provider": getattr(provider, "name", settings.assistant_provider)
        if provider is not None
        else settings.assistant_provider,
        "mode": mode,
        "generative": mode == "generative",
        "model": model,
        "configured": configured,
        "streaming": bool(
            provider is not None
            and settings.assistant_streaming_enabled
            and getattr(provider, "supports_streaming", False)
        ),
        "cancellation": bool(
            provider is not None and getattr(provider, "supports_cancellation", False)
        ),
        "externalDisclosureAllowed": settings.assistant_external_evidence_allowed,
        "fallbackToLocal": settings.assistant_fallback_to_local,
        "fallbackAvailable": bool(settings.assistant_fallback_to_local),
        "fallbackActive": fallback_active,
        "error": error,
    }


def sse_event(event: str, payload: Any) -> str:
    encoded = json.dumps(jsonable_encoder(payload), ensure_ascii=False)
    return f"event: {event}\ndata: {encoded}\n\n"


class StreamEmitter:
    """Thread-safe SSE queue and ordered raw event log for replay persistence."""

    def __init__(self) -> None:
        self.queue: queue.Queue[str | None] = queue.Queue()
        self.events: list[str] = []

    def emit_raw(self, raw: str) -> None:
        self.events.append(raw)
        self.queue.put(raw)

    def emit(self, event: str, payload: Any) -> None:
        self.emit_raw(sse_event(event, payload))

    def close(self) -> None:
        self.queue.put(None)


@dataclass
class Outcome:
    status: str
    content: str
    provider_name: str
    response_mode: str
    citations: list[VerifiedCitation] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    intent: str = "question"


@dataclass
class ExecutionResult:
    body: dict[str, object] | None = None
    error: AppError | None = None


def _empty_details(mode: str, *, insufficient: bool = False) -> dict[str, Any]:
    return {
        "verified": True,
        "mode": mode,
        "insufficientEvidence": insufficient,
        "claims": [],
        "unsupportedClaims": [],
        "rejectedClaims": 0,
        "conflicts": [],
        "points": [],
        "citationRefs": [],
    }


def _event_detail(
    outcome: Outcome, *, fallback_used: bool, fallback_reason: str | None, model: str | None,
    usage: dict[str, int], followup: bool,
) -> dict[str, Any]:
    details: dict[str, Any] = dict(outcome.details)
    details.update(
        {
            "intent": outcome.intent,
            "followup": followup,
            "fallbackUsed": fallback_used,
            "model": model,
        }
    )
    if fallback_reason:
        details["fallbackReason"] = fallback_reason
    if usage:
        details["usage"] = usage
    return details
def _source_map_for_passages(
    session: Session,
    workspace: UUID,
    passage_ids: list[UUID],
    *,
    document_scope: tuple[UUID, ...] | None,
    historical: bool = False,
) -> dict[UUID, Evidence]:
    if not passage_ids:
        return {}
    query = usable_passages(workspace, historical=historical).where(
        DocumentPassage.id.in_(passage_ids)
    )
    if document_scope:
        query = query.where(ResearchFile.id.in_(document_scope))
    mapped: dict[UUID, Evidence] = {}
    for passage, file in session.execute(query):
        mapped[passage.id] = Evidence(
            passage.id,
            file.id,
            passage.run_id,
            file.name,
            passage.page_number,
            passage.text,
            passage.section,
        )
    return mapped


def _validate_conversation_documents(
    session: Session, workspace: UUID, documents: list[UUID]
) -> None:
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


def retrieve_evidence(
    query: str,
    *,
    workspace: UUID,
    principal: Principal,
    session: Session,
    settings: Settings,
    conversation_documents: tuple[UUID, ...],
    target_document_ids: tuple[UUID, ...] | None = None,
    exclude_passage_ids: tuple[UUID, ...] = (),
    restrict_passage_ids: tuple[UUID, ...] | None = None,
) -> list[Evidence]:
    search_documents_scope = (
        list(target_document_ids)
        if target_document_ids
        else list(conversation_documents)
    )
    scope_override = tuple(search_documents_scope) if search_documents_scope else None
    excluded = set(exclude_passage_ids)
    if restrict_passage_ids is not None:
        mapped = _source_map_for_passages(
            session,
            workspace,
            list(restrict_passage_ids),
            document_scope=scope_override,
        )
        result: list[Evidence] = []
        for identifier in restrict_passage_ids:
            source = mapped.get(identifier)
            if source is not None and identifier not in excluded:
                result.append(source)
        return result[:18]
    words = sorted(
        (word for word in terms(query) if len(word) <= 48),
        key=lambda token: (-len(token), token),
    )[:12]
    if not words:
        return []
    limit = 40 if excluded else 18
    hits = search_documents(
        q=" OR ".join(words)[:290],
        workspace_id=workspace,
        principal=principal,
        session=session,
        document_ids=search_documents_scope or None,
        document_type=None,
        status=None,
        offset=0,
        limit=limit,
    )["items"]
    if not isinstance(hits, list):
        return []
    identifiers = [item["passageId"] for item in hits if isinstance(item, dict)]
    if settings.embeddings_provider == "hash":
        hybrid = semantic_rank(
            session,
            workspace_id=workspace,
            query=query,
            settings=settings,
            document_ids=set(search_documents_scope) or None,
            limit=limit,
        )
        ranks: dict[UUID, float] = {}
        for group in (
            identifiers,
            [UUID(item["passageId"]) for item in hybrid["results"]],
        ):
            for position, identifier in enumerate(group, 1):
                ranks[identifier] = ranks.get(identifier, 0.0) + 1 / (60 + position)
        identifiers = sorted(
            ranks, key=lambda identifier: (-ranks[identifier], identifier)
        )[:limit]
    mapped = _source_map_for_passages(
        session,
        workspace,
        list(identifiers),
        document_scope=scope_override,
    )
    result = [
        mapped[identifier]
        for identifier in identifiers
        if identifier in mapped and identifier not in excluded
    ]
    return result[:18]


def _eligible_documents(session: Session, workspace: UUID) -> list[FollowUpDocument]:
    rows = session.execute(
        usable_passages(workspace)
        .with_only_columns(ResearchFile.id, ResearchFile.name)
        .distinct()
        .order_by(ResearchFile.name, ResearchFile.id)
        .limit(200)
    )
    return [FollowUpDocument(id=row[0], title=row[1]) for row in rows]


def _previous_context(
    session: Session,
    workspace: UUID,
    conversation: ResearchConversation,
) -> tuple[FollowUpContext, list[dict[str, object]], str | None]:
    previous = session.scalar(
        message_query(workspace, conversation.id)
        .where(
            ResearchMessage.role == "assistant",
            ResearchMessage.status.in_(("completed", "insufficient_evidence")),
        )
        .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
        .limit(1)
    )
    previous_question: str | None = None
    previous_citations: list[dict[str, object]] = []
    previous_points: tuple[dict[str, Any], ...] = ()
    previous_answer: str | None = None
    if previous is not None:
        previous_answer = previous.content
        points_raw = (
            previous.details.get("points", [])
            if isinstance(previous.details, dict)
            else []
        )
        if isinstance(points_raw, list):
            previous_points = tuple(
                item for item in points_raw if isinstance(item, dict)
            )
        previous_citations = citations_for_answers(
            session, workspace, [previous.id]
        ).get(previous.id, [])
        question_row = session.scalar(
            message_query(workspace, conversation.id)
            .where(
                ResearchMessage.role == "user",
                ResearchMessage.created_at <= previous.created_at,
            )
            .order_by(ResearchMessage.created_at.desc(), ResearchMessage.id.desc())
            .limit(1)
        )
        if question_row is not None:
            previous_question = question_row.content
    eligible = _eligible_documents(session, workspace)
    stored_citations = 0
    if previous is not None:
        stored_citations = int(
            session.scalar(
                select(func.count())
                .select_from(ResearchCitation)
                .where(
                    ResearchCitation.workspace_id == workspace,
                    ResearchCitation.answer_id == previous.id,
                    ResearchCitation.deleted_at.is_(None),
                )
            )
            or 0
        )
    context = FollowUpContext(
        question="",
        conversation_scope=conversation.scope,
        conversation_documents=tuple(conversation.documents),
        eligible_documents=tuple(eligible),
        previous_question=previous_question,
        previous_answer=previous_answer,
        previous_points=previous_points,
        previous_citations=tuple(previous_citations),
        previous_citations_unavailable=bool(stored_citations and not previous_citations),
    )
    return context, previous_citations, previous_question


def _clarification_outcome(message: str, intent: str) -> Outcome:
    return Outcome(
        status="clarification_required",
        content=message,
        provider_name="researchos",
        response_mode="clarification",
        details={
            **_empty_details("clarification", insufficient=True),
            "verified": False,
            "clarification": True,
            "intent": intent,
        },
        intent=intent,
    )


def _direct_outcome(
    session: Session,
    workspace: UUID,
    conversation: ResearchConversation,
    resolution: ResolvedFollowUp,
    previous_citations: list[dict[str, object]],
) -> Outcome:
    intent = resolution.intent or "show_original_passage"
    if resolution.source_unavailable or not resolution.direct_passage_ids:
        return Outcome(
            status="source_unavailable",
            content="The original passage is no longer accessible.",
            provider_name="direct",
            response_mode="direct",
            details={
                **_empty_details("direct"),
                "verified": False,
                "intent": intent,
            },
            intent=intent,
        )
    selected = set(resolution.direct_passage_ids)
    document_scope = tuple(conversation.documents) if conversation.documents else None
    mapped = _source_map_for_passages(
        session,
        workspace,
        list(resolution.direct_passage_ids),
        document_scope=document_scope,
    )
    citations: list[VerifiedCitation] = []
    for previous in previous_citations:
        try:
            passage_id = UUID(str(previous.get("passageId")))
        except (ValueError, TypeError):
            continue
        if passage_id not in selected:
            continue
        source = mapped.get(passage_id)
        quote = str(previous.get("quote", "")).strip()
        if source is None or not quote or quote not in source.text:
            continue
        if any(item.source.passage_id == passage_id for item in citations):
            continue
        citations.append(
            VerifiedCitation(
                source=source,
                quote=quote,
                ref=f"E{len(citations) + 1}",
            )
        )
    if not citations:
        return Outcome(
            status="source_unavailable",
            content="The original passage is no longer accessible.",
            provider_name="direct",
            response_mode="direct",
            details={
                **_empty_details("direct"),
                "verified": False,
                "intent": intent,
            },
            intent=intent,
        )
    rendered = "\n\n".join(
        f"Original passage from {citation.source.title} (page {citation.source.page}):\n"
        f"{citation.quote}"
        for citation in citations
    )
    claims = [
        {
            "text": citation.quote[:1000],
            "kind": "fact",
            "refs": [citation.ref],
            "passageIds": [str(citation.source.passage_id)],
            "supported": True,
        }
        for citation in citations
    ]
    points = [
        {
            "index": index,
            "text": citation.quote[:1200],
            "refs": [citation.ref],
            "passageIds": [str(citation.source.passage_id)],
            "kind": "fact",
        }
        for index, citation in enumerate(citations, 1)
    ]
    return Outcome(
        status="completed",
        content=rendered,
        provider_name="direct",
        response_mode="direct",
        citations=citations,
        details={
            **_empty_details("direct"),
            "claims": claims,
            "points": points,
            "citationRefs": [citation.ref for citation in citations],
            "intent": intent,
        },
        intent=intent,
    )


@dataclass
class GenerationPlan:
    query: str
    evidence: tuple[Evidence, ...]
    conflicts: list[EvidenceConflict]
    intent: str
    followup: bool
    conversation_documents: tuple[UUID, ...]


def prepare_request(
    app: Any,
    settings: Settings,
    principal: Principal,
    workspace_id: UUID,
    conversation_id: UUID,
    question: str,
) -> Outcome | GenerationPlan:
    with session_scope(app, principal) as session:
        permit(principal)
        conversation = session.scalar(
            select(ResearchConversation).where(
                ResearchConversation.id == conversation_id,
                ResearchConversation.workspace_id == workspace_id,
                ResearchConversation.owner_id == principal.user_id,
                ResearchConversation.deleted_at.is_(None),
            )
        )
        if conversation is None:
            raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.")
        _validate_conversation_documents(session, workspace_id, conversation.documents)
        context, previous_citations, _ = _previous_context(
            session, workspace_id, conversation
        )
        context = FollowUpContext(
            question=question,
            conversation_scope=context.conversation_scope,
            conversation_documents=context.conversation_documents,
            eligible_documents=context.eligible_documents,
            previous_question=context.previous_question,
            previous_answer=context.previous_answer,
            previous_points=context.previous_points,
            previous_citations=context.previous_citations,
            previous_citations_unavailable=context.previous_citations_unavailable,
        )
        resolution = resolve_followup(context)
        if resolution.kind == "clarification":
            return _clarification_outcome(
                resolution.clarification
                or "Please clarify which previous answer or document you mean.",
                resolution.intent,
            )
        if resolution.kind == "direct":
            return _direct_outcome(
                session,
                workspace_id,
                conversation,
                resolution,
                previous_citations,
            )
        query = resolution.query or question
        eligible_ids = {document.id for document in context.eligible_documents}
        target_documents = resolution.target_document_ids
        if target_documents:
            allowed = (
                set(conversation.documents)
                if conversation.documents
                else eligible_ids
            )
            if any(document not in allowed for document in target_documents):
                return _clarification_outcome(
                    "The requested document is no longer available in this conversation scope.",
                    resolution.intent,
                )
        conversation_documents = tuple(conversation.documents)
        evidence = retrieve_evidence(
            query,
            workspace=workspace_id,
            principal=principal,
            session=session,
            settings=settings,
            conversation_documents=conversation_documents,
            target_document_ids=target_documents,
            exclude_passage_ids=resolution.exclude_passage_ids,
            restrict_passage_ids=resolution.restrict_passage_ids,
        )
        bounded = bounded_evidence(evidence, settings.assistant_context_chars)
        conflicts = analyze_conflicts(bounded)
        return GenerationPlan(
            query=query,
            evidence=bounded,
            conflicts=conflicts,
            intent=resolution.intent,
            followup=resolution.intent != "none",
            conversation_documents=conversation_documents,
        )


async def _call_provider(
    provider: Any,
    request: GenerationRequest,
    *,
    stream_mode: bool,
    settings: Settings,
    emit_delta: Any,
) -> ProviderResult:
    supports_stream = bool(getattr(provider, "supports_streaming", False)) and callable(
        getattr(provider, "stream", None)
    )
    if stream_mode and settings.assistant_streaming_enabled and supports_stream:
        result = await provider.stream(request, emit_delta)
    else:
        result = await provider.generate(request)
    if not isinstance(result, ProviderResult):
        raw = getattr(result, "output", result)
        if not isinstance(raw, ProviderOutput):
            raw = parse_provider_output(raw)
        return ProviderResult(
            output=raw,
            raw_text=getattr(result, "raw_text", ""),
            usage=getattr(result, "usage", {}) or {},
            model=getattr(result, "model", None),
        )
    return result
def _requested_identity(app: Any, settings: Settings) -> tuple[str, str]:
    override = getattr(app.state, "assistant_provider_override", None)
    if override is not None:
        return (
            str(getattr(override, "name", "custom")),
            str(getattr(override, "mode", "generative")),
        )
    if settings.assistant_provider == "http":
        return "openai-compatible", "generative"
    if settings.assistant_provider == "local":
        return "local-extractive", "extractive"
    return "disabled", "disabled"


def release_reservation(app: Any, principal: Principal, idempotency_id: UUID | None) -> None:
    if idempotency_id is None:
        return
    try:
        with session_scope(app, principal) as session:
            session.execute(
                delete(IdempotencyKey).where(
                    IdempotencyKey.id == idempotency_id,
                    IdempotencyKey.status == 0,
                )
            )
            session.commit()
    except Exception:
        logger.exception("assistant_idempotency_release_failed")


def _revalidate_outcome_sources(
    session: Session,
    workspace: UUID,
    conversation: ResearchConversation,
    outcome: Outcome,
) -> Outcome:
    if not outcome.citations:
        return outcome
    document_scope = tuple(conversation.documents) if conversation.documents else None
    mapped = _source_map_for_passages(
        session,
        workspace,
        [citation.source.passage_id for citation in outcome.citations],
        document_scope=document_scope,
        historical=False,
    )
    kept: list[VerifiedCitation] = []
    for citation in outcome.citations:
        source = mapped.get(citation.source.passage_id)
        if source is None:
            continue
        if not citation.quote.strip() or citation.quote not in source.text:
            continue
        kept.append(
            VerifiedCitation(
                source=source,
                quote=citation.quote,
                ref=citation.ref,
            )
        )
    if len(kept) == len(outcome.citations):
        return outcome
    if not kept:
        return Outcome(
            status="source_unavailable",
            content="The original evidence is no longer accessible.",
            provider_name=outcome.provider_name,
            response_mode=outcome.response_mode,
            citations=[],
            details={
                **_empty_details(outcome.response_mode),
                "verified": False,
                "intent": outcome.intent,
            },
            intent=outcome.intent,
        )
    accessible = {str(item.source.passage_id) for item in kept}
    details: dict[str, Any] = dict(outcome.details)
    conflicts = details.get("conflicts")
    if isinstance(conflicts, list):
        details["conflicts"] = [
            conflict
            for conflict in conflicts
            if isinstance(conflict, dict)
            and isinstance(conflict.get("sides"), list)
            and all(
                isinstance(side, dict)
                and str(side.get("passageId")) in accessible
                for side in conflict["sides"]
            )
        ]
    for key in ("points", "claims"):
        items = details.get(key)
        if isinstance(items, list):
            details[key] = [
                item
                for item in items
                if isinstance(item, dict)
                and (
                    not item.get("passageIds")
                    or all(str(value) in accessible for value in item.get("passageIds", []))
                )
            ]
    details["citationRefs"] = [item.ref for item in kept]
    return Outcome(
        status=outcome.status,
        content=outcome.content,
        provider_name=outcome.provider_name,
        response_mode=outcome.response_mode,
        citations=kept,
        details=details,
        intent=outcome.intent,
    )


def _complete_idempotency_row(
    session: Session,
    idempotency_id: UUID | None,
    answer_id: UUID,
    status: str,
) -> None:
    if idempotency_id is None:
        return
    row = session.get(IdempotencyKey, idempotency_id)
    if row is not None and row.status == 0:
        complete_idempotent(
            row,
            201,
            {"id": str(answer_id), "status": status},
            {},
            result_id=answer_id,
        )


def persist_completed(
    app: Any,
    principal: Principal,
    workspace_id: UUID,
    conversation_id: UUID,
    question: str,
    request_id: UUID,
    idempotency_id: UUID | None,
    outcome: Outcome,
    stream_mode: bool,
    emitted_events: list[str],
    holder: dict[str, Any],
) -> UUID:
    from app.models.common import uuid7

    with session_scope(app, principal) as session:
        conversation = session.scalar(
            select(ResearchConversation)
            .where(
                ResearchConversation.id == conversation_id,
                ResearchConversation.workspace_id == workspace_id,
                ResearchConversation.owner_id == principal.user_id,
                ResearchConversation.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if conversation is None:
            raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.")
        outcome = _revalidate_outcome_sources(
            session, workspace_id, conversation, outcome
        )
        moment = datetime.now(UTC)
        question_id = uuid7()
        answer_id = uuid7()
        question_row = ResearchMessage(
            id=question_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role="user",
            content=question,
            status="completed",
            provider=None,
            response_mode=None,
            request_id=None,
            details={},
            created_by=principal.user_id,
            updated_by=principal.user_id,
            created_at=moment,
        )
        answer_row = ResearchMessage(
            id=answer_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role="assistant",
            content=outcome.content,
            status=outcome.status,
            provider=outcome.provider_name,
            response_mode=outcome.response_mode,
            request_id=request_id,
            details=dict(outcome.details),
            created_by=principal.user_id,
            updated_by=principal.user_id,
            created_at=moment + timedelta(microseconds=1),
        )
        session.add(question_row)
        session.add(answer_row)
        session.flush()
        for index, citation in enumerate(outcome.citations):
            session.add(
                ResearchCitation(
                    id=uuid7(),
                    workspace_id=workspace_id,
                    answer_id=answer_id,
                    passage_id=citation.source.passage_id,
                    quotation=citation.quote,
                    created_by=principal.user_id,
                    updated_by=principal.user_id,
                    created_at=moment + timedelta(microseconds=2 + index),
                )
            )
        session.flush()
        citations = citations_for_answers(session, workspace_id, [answer_id]).get(
            answer_id, []
        )
        body = message_body(answer_row, citations)
        terminal_event = sse_event("completed", body) if stream_mode else None
        if stream_mode:
            stored_events = list(emitted_events)
            if terminal_event is not None:
                stored_events.append(terminal_event)
            answer_row.details = {
                **dict(outcome.details),
                "_streamEvents": stored_events,
                "_completedEvent": terminal_event,
            }
        conversation.updated_at = datetime.now(UTC)
        _complete_idempotency_row(session, idempotency_id, answer_id, outcome.status)
        holder["body"] = body
        holder["terminalEvent"] = terminal_event
        session.commit()
        return answer_id


def persist_cancelled(
    app: Any,
    principal: Principal,
    workspace_id: UUID,
    conversation_id: UUID,
    question: str,
    request_id: UUID,
    idempotency_id: UUID | None,
    provider_name: str,
    response_mode: str,
    stream_mode: bool,
    emitted_events: list[str],
    holder: dict[str, Any],
) -> UUID:
    from app.models.common import uuid7

    with session_scope(app, principal) as session:
        conversation = session.scalar(
            select(ResearchConversation)
            .where(
                ResearchConversation.id == conversation_id,
                ResearchConversation.workspace_id == workspace_id,
                ResearchConversation.owner_id == principal.user_id,
            )
            .with_for_update()
        )
        if conversation is None:
            raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.")
        moment = datetime.now(UTC)
        question_id = uuid7()
        answer_id = uuid7()
        question_row = ResearchMessage(
            id=question_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role="user",
            content=question,
            status="completed",
            provider=None,
            response_mode=None,
            request_id=None,
            details={},
            created_by=principal.user_id,
            updated_by=principal.user_id,
            created_at=moment,
        )
        answer_row = ResearchMessage(
            id=answer_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role="assistant",
            content="Generation cancelled.",
            status="cancelled",
            provider=provider_name,
            response_mode=response_mode,
            request_id=request_id,
            details={
                **_empty_details(response_mode),
                "verified": False,
                "cancelled": True,
                "intent": "cancelled",
            },
            created_by=principal.user_id,
            updated_by=principal.user_id,
            created_at=moment + timedelta(microseconds=1),
        )
        session.add(question_row)
        session.add(answer_row)
        session.flush()
        body = message_body(answer_row, [])
        cancelled_event = (
            sse_event(
                "cancelled",
                {
                    "requestId": str(request_id),
                    "conversationId": str(conversation_id),
                    "status": "cancelled",
                    "messageId": str(answer_id),
                    "message": body,
                },
            )
            if stream_mode
            else None
        )
        public_details = dict(answer_row.details)
        if stream_mode:
            stored_events = list(emitted_events)
            if cancelled_event is not None:
                stored_events.append(cancelled_event)
            answer_row.details = {
                **public_details,
                "_streamEvents": stored_events,
                "_cancelledEvent": cancelled_event,
            }
        conversation.updated_at = datetime.now(UTC)
        _complete_idempotency_row(session, idempotency_id, answer_id, "cancelled")
        holder["body"] = body
        holder["terminalEvent"] = cancelled_event
        session.commit()
        return answer_id


async def execute_operation(
    app: Any,
    settings: Settings,
    principal: Principal,
    workspace_id: UUID,
    conversation_id: UUID,
    question: str,
    request_id: UUID,
    idempotency_id: UUID | None,
    *,
    stream_mode: bool,
    emitter: StreamEmitter | None,
) -> ExecutionResult:
    registry: AssistantOperationRegistry = app.state.assistant_operations
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    if task is not None:
        registry.bind_execution(request_id, loop=loop, task=task)
    requested_name, requested_mode = _requested_identity(app, settings)
    if emitter is not None:
        emitter.emit(
            "accepted",
            {
                "requestId": str(request_id),
                "provider": requested_name,
                "mode": requested_mode,
                "streaming": bool(stream_mode and settings.assistant_streaming_enabled),
                "verificationPending": True,
            },
        )
    provider_name = requested_name
    resolved_mode = requested_mode
    fallback_used = False
    fallback_reason: str | None = None

    def finalize_cancel() -> ExecutionResult:
        holder: dict[str, Any] = {}
        emitted = list(emitter.events) if emitter is not None else []
        try:
            finalized, _operation = registry.cancel_finalize(
                request_id,
                lambda: persist_cancelled(
                    app,
                    principal,
                    workspace_id,
                    conversation_id,
                    question,
                    request_id,
                    idempotency_id,
                    provider_name,
                    resolved_mode,
                    stream_mode,
                    emitted,
                    holder,
                ),
            )
        except Exception:
            logger.exception("assistant_cancel_persist_failed")
            release_reservation(app, principal, idempotency_id)
            error = AppError(ErrorCode.INTERNAL, "An unexpected error occurred.")
            registry.fail(request_id, error.detail)
            if emitter is not None:
                emitter.emit(
                    "error",
                    {
                        "code": error.code,
                        "detail": error.detail,
                        "requestId": str(request_id),
                        "retryable": True,
                    },
                )
            return ExecutionResult(error=error)
        if finalized and emitter is not None and holder.get("terminalEvent"):
            emitter.emit_raw(str(holder["terminalEvent"]))
        return ExecutionResult(body=holder.get("body"))

    try:
        if registry.cancel_requested(request_id):
            raise asyncio.CancelledError
        provider, fallback_available, fallback_active = resolve_provider(app, settings)
        provider_name = str(getattr(provider, "name", provider_name))
        resolved_mode = str(getattr(provider, "mode", resolved_mode))
        fallback_used = fallback_active
        fallback_reason = (
            "The configured provider was unavailable; using the local extractive provider."
            if fallback_active
            else None
        )
        if fallback_active and emitter is not None:
            emitter.emit("status", {"phase": "fallback", "provider": provider_name})
        if emitter is not None:
            emitter.emit("status", {"phase": "retrieving"})
        prepared = await asyncio.to_thread(
            prepare_request,
            app,
            settings,
            principal,
            workspace_id,
            conversation_id,
            question,
        )
        await asyncio.sleep(0)
        if registry.cancel_requested(request_id):
            raise asyncio.CancelledError
        if isinstance(prepared, Outcome):
            outcome = prepared
            outcome.details = _event_detail(
                outcome,
                fallback_used=fallback_used,
                fallback_reason=fallback_reason,
                model=None,
                usage={},
                followup=outcome.intent != "question",
            )
        else:
            plan = prepared
            usage: dict[str, int] = {}
            model: str | None = getattr(provider, "model", None)
            if not plan.evidence:
                outcome = Outcome(
                    status="insufficient_evidence",
                    content=_LOCAL_INSUFFICIENT,
                    provider_name=provider_name,
                    response_mode=resolved_mode,
                    details=_empty_details(resolved_mode, insufficient=True),
                    intent=plan.intent,
                )
                outcome.details = _event_detail(
                    outcome,
                    fallback_used=fallback_used,
                    fallback_reason=fallback_reason,
                    model=model,
                    usage={},
                    followup=plan.followup,
                )
            else:
                if emitter is not None:
                    emitter.emit("status", {"phase": "generating"})
                request = GenerationRequest(
                    question=plan.query,
                    evidence=plan.evidence,
                    max_output_tokens=settings.assistant_max_output_tokens,
                )
                any_delta = [False]

                async def emit_delta(text: str) -> None:
                    if registry.cancel_requested(request_id):
                        raise asyncio.CancelledError
                    any_delta[0] = True
                    if emitter is not None:
                        emitter.emit("delta", {"text": text, "unverified": True})
                    await asyncio.sleep(0)

                try:
                    result = await _call_provider(
                        provider,
                        request,
                        stream_mode=stream_mode,
                        settings=settings,
                        emit_delta=emit_delta,
                    )
                except asyncio.CancelledError:
                    raise
                except AppError:
                    if (
                        fallback_available
                        and not any_delta[0]
                        and getattr(provider, "mode", None) == "generative"
                        and not registry.cancel_requested(request_id)
                    ):
                        fallback_provider = LocalExcerptProvider()
                        provider = fallback_provider
                        provider_name = fallback_provider.name
                        resolved_mode = "extractive"
                        fallback_used = True
                        fallback_reason = (
                            "The configured provider was unavailable; answered with the "
                            "local extractive provider."
                        )
                        if emitter is not None:
                            emitter.emit(
                                "status",
                                {"phase": "fallback", "provider": provider_name},
                            )
                        result = await _call_provider(
                            fallback_provider,
                            request,
                            stream_mode=stream_mode,
                            settings=settings,
                            emit_delta=emit_delta,
                        )
                    else:
                        raise
                await asyncio.sleep(0)
                if registry.cancel_requested(request_id):
                    raise asyncio.CancelledError
                if emitter is not None:
                    emitter.emit("status", {"phase": "validating"})
                output = result.output
                if not isinstance(output, ProviderOutput):
                    output = parse_provider_output(output)
                validated = validate_provider_output(
                    output,
                    plan.evidence,
                    mode=str(getattr(provider, "mode", "generative")),
                    deterministic_conflicts=plan.conflicts,
                )
                outcome = Outcome(
                    status=(
                        "insufficient_evidence"
                        if validated.insufficient_evidence
                        else "completed"
                    ),
                    content=validated.answer,
                    provider_name=provider_name,
                    response_mode=validated.mode,
                    citations=validated.citations,
                    details=validated.public_details(),
                    intent=plan.intent,
                )
                usage = dict(result.usage or {})
                model = result.model or getattr(provider, "model", None)
                outcome.details = _event_detail(
                    outcome,
                    fallback_used=fallback_used,
                    fallback_reason=fallback_reason,
                    model=model,
                    usage=usage,
                    followup=plan.followup,
                )
        await asyncio.sleep(0)
        if registry.cancel_requested(request_id):
            raise asyncio.CancelledError
        holder: dict[str, Any] = {}
        emitted = list(emitter.events) if emitter is not None else []

        def persist() -> UUID:
            return persist_completed(
                app,
                principal,
                workspace_id,
                conversation_id,
                question,
                request_id,
                idempotency_id,
                outcome,
                stream_mode,
                emitted,
                holder,
            )

        committed, _operation = registry.complete(request_id, persist)
        if not committed:
            raise asyncio.CancelledError
        if emitter is not None and holder.get("terminalEvent"):
            emitter.emit_raw(str(holder["terminalEvent"]))
        return ExecutionResult(body=holder.get("body"))
    except asyncio.CancelledError:
        return finalize_cancel()
    except AppError as exc:
        if registry.cancel_requested(request_id):
            return finalize_cancel()
        release_reservation(app, principal, idempotency_id)
        registry.fail(request_id, exc.detail)
        if emitter is not None:
            emitter.emit(
                "error",
                {
                    "code": exc.code,
                    "detail": exc.detail,
                    "requestId": str(request_id),
                    "retryable": True,
                },
            )
        return ExecutionResult(error=exc)
    except Exception:
        logger.exception("assistant_generation_failed")
        if registry.cancel_requested(request_id):
            return finalize_cancel()
        release_reservation(app, principal, idempotency_id)
        error = AppError(ErrorCode.INTERNAL, "An unexpected error occurred.")
        registry.fail(request_id, error.detail)
        if emitter is not None:
            emitter.emit(
                "error",
                {
                    "code": error.code,
                    "detail": error.detail,
                    "requestId": str(request_id),
                    "retryable": True,
                },
            )
        return ExecutionResult(error=error)
