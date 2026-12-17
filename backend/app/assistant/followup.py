"""Resolve follow-up questions without treating prior prose as evidence.

The resolver is a pure function. It reads the previous user question, stored
answer points, currently revalidated citations and live document metadata, and
returns an explicit plan: answer directly from revalidated passages, ask for a
clarification, or run fresh retrieval under the preserved scope with optional
passage exclusions/restrictions. Prior assistant prose is only ever used to
formulate a retrieval query, never as evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

FollowUpKind = Literal["none", "clarification", "direct", "retrieval"]

_NUMBER_WORDS = {
    "first": 1,
    "1st": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "seventh": 7,
    "7th": 7,
    "eighth": 8,
    "8th": 8,
    "ninth": 9,
    "9th": 9,
    "tenth": 10,
    "10th": 10,
}
_ORDINAL_LABEL = re.compile(
    r"\b(?:point|item|claim|finding|statement|number)\s*#?\s*(\d{1,2})\b", re.I
)
_ORDINAL_NUMBER = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b", re.I)


@dataclass(frozen=True)
class FollowUpDocument:
    id: UUID
    title: str


@dataclass(frozen=True)
class FollowUpContext:
    question: str
    conversation_scope: str = "workspace"
    conversation_documents: tuple[UUID, ...] = ()
    eligible_documents: tuple[FollowUpDocument, ...] = ()
    previous_question: str | None = None
    previous_answer: str | None = None
    previous_points: tuple[dict[str, Any], ...] = ()
    previous_citations: tuple[dict[str, Any], ...] = ()
    previous_citations_unavailable: bool = False


@dataclass(frozen=True)
class ResolvedFollowUp:
    kind: FollowUpKind = "none"
    intent: str = "none"
    query: str = ""
    clarification: str | None = None
    exclude_passage_ids: tuple[UUID, ...] = ()
    restrict_passage_ids: tuple[UUID, ...] | None = None
    target_document_ids: tuple[UUID, ...] | None = None
    direct_passage_ids: tuple[UUID, ...] = ()
    source_unavailable: bool = False


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _as_uuid(value: object) -> UUID | None:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _citation_passage(citation: dict[str, Any]) -> UUID | None:
    return _as_uuid(citation.get("passageId"))


def _citation_document(citation: dict[str, Any]) -> UUID | None:
    return _as_uuid(citation.get("documentId"))


def _points(context: FollowUpContext) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for raw in context.previous_points:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        index = raw.get("index")
        if not isinstance(index, int) or index < 1:
            index = len(points) + 1
        passage_ids: list[UUID] = []
        for item in raw.get("passageIds", []) or []:
            parsed = _as_uuid(item)
            if parsed is not None:
                passage_ids.append(parsed)
        points.append(
            {
                "index": index,
                "text": text,
                "refs": list(raw.get("refs", []) or []),
                "passageIds": passage_ids,
                "kind": raw.get("kind", "fact"),
            }
        )
    if points:
        return points
    for citation in context.previous_citations:
        passage_id = _citation_passage(citation)
        quote = str(citation.get("quote", "")).strip()
        if passage_id is None or not quote:
            continue
        points.append(
            {
                "index": len(points) + 1,
                "text": quote[:1200],
                "refs": [citation.get("ref")] if citation.get("ref") else [],
                "passageIds": [passage_id],
                "kind": "fact",
            }
        )
    return points


def _ordinal(question: str) -> int | None:
    lowered = question.casefold()
    match = _ORDINAL_LABEL.search(lowered)
    if match:
        return int(match.group(1))
    match = _ORDINAL_NUMBER.search(lowered)
    if match:
        return int(match.group(1))
    for word, value in _NUMBER_WORDS.items():
        if re.search(rf"\b{re.escape(word)}\b", lowered):
            return value
    if re.search(r"\blast\s+(?:point|item|claim|finding|statement)\b", lowered):
        return -1
    return None


def _select_point(
    context: FollowUpContext, question: str
) -> tuple[dict[str, Any] | None, str | None]:
    points = _points(context)
    if not points:
        return None, "There is no previous answer point to refer to."
    ordinal = _ordinal(question)
    if ordinal is None:
        if len(points) == 1:
            return points[0], None
        return (
            None,
            "Which point do you mean? Specify a point number, for example 'point 2'.",
        )
    if ordinal == -1:
        return points[-1], None
    by_index = {point["index"]: point for point in points}
    if ordinal not in by_index:
        if 1 <= ordinal <= len(points):
            return points[ordinal - 1], None
        return None, f"Point {ordinal} is not available in the previous answer."
    return by_index[ordinal], None


def _scope_documents(context: FollowUpContext) -> list[FollowUpDocument]:
    if context.conversation_scope == "workspace":
        return list(context.eligible_documents)
    allowed = set(context.conversation_documents)
    return [document for document in context.eligible_documents if document.id in allowed]


def _document_choice_text(documents: list[FollowUpDocument]) -> str:
    if not documents:
        return "No documents are available in the current conversation scope."
    titles = ", ".join(f"'{document.title}'" for document in documents[:8])
    return f"Available documents in this scope: {titles}."


def _match_target_phrase(
    phrase: str, documents: list[FollowUpDocument]
) -> list[FollowUpDocument]:
    cleaned = phrase.strip().strip("?.!\"'")
    cleaned = re.sub(
        r"^(?:the|a|an|document|paper|source|file|study)\s+", "", cleaned, flags=re.I
    ).strip()
    parsed = _as_uuid(cleaned)
    if parsed is not None:
        return [document for document in documents if document.id == parsed]
    if not cleaned:
        return []
    normalized = cleaned.casefold()
    exact = [document for document in documents if document.title.casefold() == normalized]
    if exact:
        return exact
    partial = [
        document
        for document in documents
        if normalized in document.title.casefold()
        or document.title.casefold() in normalized
    ]
    return partial


def _resolve_show_original(context: FollowUpContext, lowered: str) -> ResolvedFollowUp:
    citations = list(context.previous_citations)
    if not citations:
        if context.previous_citations_unavailable:
            return ResolvedFollowUp(
                kind="direct",
                intent="show_original_passage",
                direct_passage_ids=(),
                source_unavailable=True,
            )
        return ResolvedFollowUp(
            kind="clarification",
            intent="show_original_passage",
            clarification=(
                "There is no previous verified passage to show. Ask a source-grounded "
                "question first."
            ),
        )
    original_filter = None
    match = re.search(r"\bfor\s+(?:point|item|claim|finding|statement)\s+#?\s*(\d{1,2})", lowered)
    ordinal = int(match.group(1)) if match else _ordinal(lowered)
    if ordinal is not None:
        point, error = _select_point(context, context.question)
        if error is not None or point is None:
            return ResolvedFollowUp(
                kind="clarification",
                intent="show_original_passage",
                clarification=error or "Which point do you mean?",
            )
        point_passages = set(point["passageIds"])
        if point_passages:
            current = {
                _citation_passage(citation)
                for citation in citations
                if _citation_passage(citation) in point_passages
            }
            selected = tuple(pid for pid in current if pid is not None)
        else:
            selected = tuple(
                pid
                for pid in (
                    _citation_passage(citation) for citation in citations
                )
                if pid is not None
            )[:1]
        if not selected:
            return ResolvedFollowUp(
                kind="direct",
                intent="show_original_passage",
                direct_passage_ids=(),
                source_unavailable=True,
            )
        return ResolvedFollowUp(
            kind="direct",
            intent="show_original_passage",
            direct_passage_ids=selected,
        )
    # A title or quoted phrase may disambiguate one of several citations.
    for citation in citations:
        title = str(citation.get("title", "")).strip()
        if title and title.casefold() in lowered:
            parsed = _citation_passage(citation)
            if parsed is not None:
                original_filter = parsed
                break
    if original_filter is not None:
        return ResolvedFollowUp(
            kind="direct",
            intent="show_original_passage",
            direct_passage_ids=(original_filter,),
        )
    unique_passages: list[UUID] = []
    for citation in citations:
        parsed = _citation_passage(citation)
        if parsed is not None and parsed not in unique_passages:
            unique_passages.append(parsed)
    if len(unique_passages) == 1:
        return ResolvedFollowUp(
            kind="direct",
            intent="show_original_passage",
            direct_passage_ids=(unique_passages[0],),
        )
    return ResolvedFollowUp(
        kind="clarification",
        intent="show_original_passage",
        clarification=(
            "More than one verified passage is available. Which passage should I "
            "show? Specify a point number or the document title."
        ),
    )


def _resolve_compare(context: FollowUpContext) -> ResolvedFollowUp:
    citations = list(context.previous_citations)
    unique_passages: list[UUID] = []
    for citation in citations:
        parsed = _citation_passage(citation)
        if parsed is not None and parsed not in unique_passages:
            unique_passages.append(parsed)
    if len(unique_passages) < 2:
        return ResolvedFollowUp(
            kind="clarification",
            intent="compare_cited_findings",
            clarification=(
                "At least two verified cited passages are needed for a comparison. "
                "Ask a question that cites multiple sources first."
            ),
        )
    query = context.previous_question or context.question
    return ResolvedFollowUp(
        kind="retrieval",
        intent="compare_cited_findings",
        query=query,
        restrict_passage_ids=tuple(unique_passages),
    )


def _resolve_another_source(context: FollowUpContext, question: str) -> ResolvedFollowUp:
    citations = list(context.previous_citations)
    if not citations:
        return ResolvedFollowUp(
            kind="clarification",
            intent="another_source",
            clarification=(
                "There is no previous cited claim to find another source for. Ask a "
                "source-grounded question first."
            ),
        )
    excluded: list[UUID] = []
    for citation in citations:
        parsed = _citation_passage(citation)
        if parsed is not None and parsed not in excluded:
            excluded.append(parsed)
    query_parts: list[str] = []
    if context.previous_question:
        query_parts.append(context.previous_question[:600])
    ordinal = _ordinal(question)
    if ordinal is not None:
        point, error = _select_point(context, question)
        if error is not None or point is None:
            return ResolvedFollowUp(
                kind="clarification",
                intent="another_source",
                clarification=error or "Which claim do you mean?",
            )
        query_parts.append(point["text"][:500])
    elif not context.previous_question:
        query_parts.append(citations[0].get("quote", "")[:500])
    return ResolvedFollowUp(
        kind="retrieval",
        intent="another_source",
        query=" ".join(part for part in query_parts if part).strip(),
        exclude_passage_ids=tuple(excluded),
    )


def _resolve_explain(context: FollowUpContext) -> ResolvedFollowUp:
    point, error = _select_point(context, context.question)
    if error is not None or point is None:
        return ResolvedFollowUp(
            kind="clarification",
            intent="explain_point",
            clarification=error or "Which point do you mean?",
        )
    query = " ".join(
        part
        for part in (
            context.previous_question or "",
            point["text"],
        )
        if part
    ).strip()
    return ResolvedFollowUp(
        kind="retrieval",
        intent="explain_point",
        query=query,
        restrict_passage_ids=(
            tuple(point["passageIds"]) if point["passageIds"] else None
        ),
    )


def _resolve_author_limitation(
    context: FollowUpContext, question: str
) -> ResolvedFollowUp:
    pieces = [context.previous_question or "", "limitation limitations", question]
    query = " ".join(piece for piece in pieces if piece).strip()
    return ResolvedFollowUp(
        kind="retrieval",
        intent="author_limitation",
        query=query,
    )


def _resolve_another_document(
    context: FollowUpContext, question: str
) -> ResolvedFollowUp:
    scope_documents = _scope_documents(context)
    if not scope_documents:
        return ResolvedFollowUp(
            kind="clarification",
            intent="same_question_another_document",
            clarification=(
                "No live documents are available in the current conversation scope."
            ),
        )
    if context.conversation_scope == "document":
        return ResolvedFollowUp(
            kind="clarification",
            intent="same_question_another_document",
            clarification=(
                "This conversation is scoped to a single document. Start a "
                "workspace or multi-document conversation to ask about another document."
            ),
        )
    if not context.previous_question:
        return ResolvedFollowUp(
            kind="clarification",
            intent="same_question_another_document",
            clarification=(
                "There is no previous question to repeat for another document."
            ),
        )
    cited_documents = {
        parsed
        for parsed in (_citation_document(item) for item in context.previous_citations)
        if parsed is not None
    }
    phrase_match = re.search(
        r"\b(?:same question|repeat(?: the)? question|ask(?: the)? same(?:\s+question)?)\b"
        r".*?\b(?:for|about|on|in|from)\s+(?:the\s+)?(.+)$",
        question,
        re.I,
    )
    phrase = phrase_match.group(1) if phrase_match else None
    if phrase:
        generic = _normalize(phrase).strip("?.!\"' ")
        generic = re.sub(
            r"^(?:the|a|an)\s+", "", generic
        ).strip()
        if generic in {
            "other document",
            "another document",
            "different document",
            "other paper",
            "another paper",
            "different paper",
            "other source",
            "another source",
            "different source",
            "other file",
            "another file",
            "different file",
            "other study",
            "another study",
            "different study",
            "other one",
            "another one",
        }:
            phrase = None
    if phrase:
        matches = _match_target_phrase(phrase, scope_documents)
        if len(matches) == 1:
            target = matches[0]
        elif not matches:
            return ResolvedFollowUp(
                kind="clarification",
                intent="same_question_another_document",
                clarification=(
                    f"I couldn't find that document in the current scope. "
                    f"{_document_choice_text(scope_documents)}"
                ),
            )
        else:
            return ResolvedFollowUp(
                kind="clarification",
                intent="same_question_another_document",
                clarification=(
                    "More than one document matches. Which document should I use? "
                    f"{_document_choice_text(matches)}"
                ),
            )
    else:
        candidates = [
            document for document in scope_documents if document.id not in cited_documents
        ]
        if not cited_documents:
            return ResolvedFollowUp(
                kind="clarification",
                intent="same_question_another_document",
                clarification=(
                    "Which document should I ask the previous question about? "
                    f"{_document_choice_text(scope_documents)}"
                ),
            )
        if len(candidates) == 1:
            target = candidates[0]
        elif not candidates:
            return ResolvedFollowUp(
                kind="clarification",
                intent="same_question_another_document",
                clarification=(
                    "No other selected document is available in the current scope."
                ),
            )
        else:
            return ResolvedFollowUp(
                kind="clarification",
                intent="same_question_another_document",
                clarification=(
                    "Which document should I ask the previous question about? "
                    f"{_document_choice_text(candidates)}"
                ),
            )
    return ResolvedFollowUp(
        kind="retrieval",
        intent="same_question_another_document",
        query=context.previous_question,
        target_document_ids=(target.id,),
    )


def resolve_followup(context: FollowUpContext) -> ResolvedFollowUp:
    """Resolve a follow-up question into a direct, retrieval or clarification plan."""
    question = context.question.strip()
    lowered = _normalize(question)
    if not lowered:
        return ResolvedFollowUp()

    if (
        re.search(
            r"\b(?:show|display|give|view|open|quote)\b.*"
            r"\b(?:original\s+)?(?:passage|quote|excerpt)\b",
            lowered,
        )
        or re.search(r"\boriginal\s+passage\b", lowered)
    ):
        return _resolve_show_original(context, lowered)

    if re.search(r"\bcompare\b", lowered) and re.search(
        r"\b(?:cited|finding|findings|source|sources|result|results|claim|claims|evidence)\b",
        lowered,
    ):
        return _resolve_compare(context)

    if re.search(
        r"\b(?:another|different|other|alternative)\s+(?:source|paper|document|study|evidence)\b",
        lowered,
    ) and ("this claim" in lowered or "that claim" in lowered or "source" in lowered):
        return _resolve_another_source(context, question)

    if re.search(
        r"\b(?:explain|elaborate|clarify|expand|unpack|walk\s+through)\b",
        lowered,
    ) and (
        _ordinal(lowered) is not None
        or re.search(
            r"\b(?:point|point's|finding|claim|statement|answer|previous|above)\b",
            lowered,
        )
    ):
        return _resolve_explain(context)

    if re.search(r"\blimitation(?:s)?\b", lowered) and context.previous_question:
        return _resolve_author_limitation(context, question)

    if (
        re.search(
            r"\b(?:another|other|different)\s+(?:selected\s+)?(?:document|paper|source|file|study)\b",
            lowered,
        )
        and (
            context.previous_question
            and re.search(
                r"\b(?:same|repeat|question|ask|what\s+about|now|also)\b", lowered
            )
            or re.search(r"\bsame\s+question\b", lowered)
            or re.search(r"\brepeat\b", lowered)
        )
    ) or re.search(r"\bsame\s+question\b.*\b(?:for|about|on|in|from)\b", lowered):
        return _resolve_another_document(context, question)

    if context.previous_question and re.search(
        r"\b(?:this|previous|that|above|these|those|it|they|them|second|third)\b",
        lowered,
    ):
        return ResolvedFollowUp(
            kind="retrieval",
            intent="contextual_follow_up",
            query=f"{question} {context.previous_question[:300]}",
        )
    return ResolvedFollowUp(kind="none", query=question)


__all__ = [
    "FollowUpContext",
    "FollowUpDocument",
    "ResolvedFollowUp",
    "resolve_followup",
]
