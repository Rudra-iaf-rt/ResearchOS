"""Passage embeddings, semantic ranking, and provider-outage handling."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.intelligence.providers import (
    DisabledEmbeddingProvider,
    EmbeddingProvider,
    EmbeddingProviderError,
    build_embedding_provider,
)
from app.models.intelligence import (
    DocumentEmbedding,
    DocumentPassage,
    DocumentProcessingRun,
)
from app.models.knowledge import ResearchFile


def _content_hash(passage: DocumentPassage) -> str:
    return str(passage.checksum_sha256 or "")


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Cosine similarity with defensive dimension handling."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right, strict=False):
        try:
            fa = float(a)
            fb = float(b)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(fa) and math.isfinite(fb)):
            continue
        dot += fa * fb
        left_norm += fa * fa
        right_norm += fb * fb
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    return dot / (math.sqrt(left_norm) * math.sqrt(right_norm))


def embed_run(
    session: Session,
    *,
    workspace_id: UUID,
    document: ResearchFile,
    run: DocumentProcessingRun,
    settings: Settings,
    provider: EmbeddingProvider | None = None,
    actor_id: UUID | None = None,
    batch_size: int = 32,
) -> dict[str, Any]:
    """Embed every passage of one run without duplicate vectors per model.

    Returns a structured outcome rather than raising so the pipeline can record
    disabled/unavailable/failed outcomes separately from core extraction.
    """
    selected = provider or build_embedding_provider(settings)
    if not selected.available or isinstance(selected, DisabledEmbeddingProvider):
        return {
            "status": "disabled",
            "provider": selected.provider_name,
            "model": selected.model,
            "passages": 0,
            "embedded": 0,
            "existing": 0,
            "error": "Embedding provider is not configured.",
            "code": "EMBEDDINGS_DISABLED",
        }
    passages = list(
        session.execute(
            select(DocumentPassage)
            .where(
                DocumentPassage.workspace_id == workspace_id,
                DocumentPassage.document_id == document.id,
                DocumentPassage.run_id == run.id,
                DocumentPassage.deleted_at.is_(None),
            )
            .order_by(DocumentPassage.page_number, DocumentPassage.order_index)
        ).scalars()
    )
    if not passages:
        return {
            "status": "unavailable",
            "provider": selected.provider_name,
            "model": selected.model,
            "passages": 0,
            "embedded": 0,
            "existing": 0,
            "error": "No indexed passages exist to embed.",
            "code": "NO_PASSAGES",
        }
    existing_rows = list(
        session.execute(
            select(DocumentEmbedding).where(
                DocumentEmbedding.workspace_id == workspace_id,
                DocumentEmbedding.run_id == run.id,
                DocumentEmbedding.provider == selected.provider_name,
                DocumentEmbedding.model == selected.model,
                DocumentEmbedding.deleted_at.is_(None),
            )
        ).scalars()
    )
    by_passage = {row.passage_id: row for row in existing_rows}
    embedded = 0
    skipped = 0
    try:
        for offset in range(0, len(passages), max(1, batch_size)):
            batch = passages[offset : offset + max(1, batch_size)]
            pending: list[DocumentPassage] = []
            for passage in batch:
                current = by_passage.get(passage.id)
                if current is not None and current.content_hash == _content_hash(passage):
                    skipped += 1
                    continue
                pending.append(passage)
            if not pending:
                continue
            try:
                vectors = selected.embed([item.text for item in pending])
            except EmbeddingProviderError:
                raise
            except Exception as exc:  # noqa: BLE001 - normalize third-party errors
                raise EmbeddingProviderError("Embedding provider failed.") from exc
            if len(vectors) != len(pending):
                raise EmbeddingProviderError(
                    "Embedding provider returned a mismatched vector count."
                )
            for passage, vector in zip(pending, vectors, strict=True):
                cleaned = [float(value) for value in vector]
                if not cleaned or any(not math.isfinite(value) for value in cleaned):
                    raise EmbeddingProviderError("Embedding provider returned an invalid vector.")
                row = by_passage.get(passage.id)
                if row is None:
                    row = DocumentEmbedding(
                        workspace_id=workspace_id,
                        document_id=document.id,
                        run_id=run.id,
                        passage_id=passage.id,
                        provider=selected.provider_name,
                        model=selected.model,
                        dimensions=len(cleaned),
                        vector=cleaned,
                        content_hash=_content_hash(passage),
                        created_by=actor_id or document.created_by,
                        updated_by=actor_id or document.updated_by,
                    )
                    session.add(row)
                    by_passage[passage.id] = row
                else:
                    row.vector = list(cleaned)
                    row.dimensions = len(cleaned)
                    row.content_hash = _content_hash(passage)
                    row.updated_by = actor_id or document.updated_by
                    row.version = int(row.version) + 1
                embedded += 1
        session.flush()
    except EmbeddingProviderError as exc:
        # Preserve rows that were successfully embedded before the outage; the
        # stage is reported failed so the job can retry without duplicates.
        session.flush()
        return {
            "status": "failed",
            "provider": selected.provider_name,
            "model": selected.model,
            "passages": len(passages),
            "embedded": embedded,
            "existing": skipped,
            "error": str(exc) or "Embedding provider failed.",
            "code": "EMBEDDING_PROVIDER_ERROR",
        }
    return {
        "status": "succeeded",
        "provider": selected.provider_name,
        "model": selected.model,
        "dimensions": selected.dimensions,
        "passages": len(passages),
        "embedded": embedded,
        "existing": skipped,
        "error": None,
        "code": None,
    }


def list_document_embeddings(
    session: Session,
    *,
    workspace_id: UUID,
    document_id: UUID,
    provider: EmbeddingProvider | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return embedding coverage per model/version for a document's current run."""
    from app.intelligence.indexing import current_passages_stmt

    settings_obj = settings or Settings()
    selected = provider or build_embedding_provider(settings_obj)
    passages = list(session.execute(current_passages_stmt(workspace_id, document_id)).scalars())
    if not passages:
        return {
            "provider": selected.provider_name,
            "model": selected.model,
            "available": selected.available,
            "passageCount": 0,
            "models": [],
            "coverage": 0.0,
        }
    passage_ids = [passage.id for passage in passages]
    rows = list(
        session.execute(
            select(DocumentEmbedding).where(
                DocumentEmbedding.workspace_id == workspace_id,
                DocumentEmbedding.document_id == document_id,
                DocumentEmbedding.passage_id.in_(passage_ids),
                DocumentEmbedding.deleted_at.is_(None),
            )
        ).scalars()
    )
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row.provider, row.model)
        entry = grouped.setdefault(
            key,
            {
                "provider": row.provider,
                "model": row.model,
                "dimensions": row.dimensions,
                "count": 0,
                "passageIds": set(),
                "latestUpdatedAt": row.updated_at.isoformat() if row.updated_at else None,
            },
        )
        entry["count"] += 1
        entry["passageIds"].add(row.passage_id)
        if row.updated_at and (
            entry["latestUpdatedAt"] is None
            or row.updated_at.isoformat() > entry["latestUpdatedAt"]
        ):
            entry["latestUpdatedAt"] = row.updated_at.isoformat()
    models = []
    for entry in grouped.values():
        count = len(entry.pop("passageIds"))
        entry["coverage"] = round(count / len(passages), 4) if passages else 0.0
        models.append(entry)
    models.sort(key=lambda item: (item["provider"], item["model"]))
    current_coverage = 0.0
    for entry in models:
        if entry["provider"] == selected.provider_name and entry["model"] == selected.model:
            current_coverage = entry["coverage"]
    return {
        "provider": selected.provider_name,
        "model": selected.model,
        "available": selected.available,
        "passageCount": len(passages),
        "models": models,
        "coverage": current_coverage,
    }


def semantic_rank(
    session: Session,
    *,
    workspace_id: UUID,
    query: str,
    settings: Settings,
    provider: EmbeddingProvider | None = None,
    document_ids: set[UUID] | None = None,
    limit: int = 25,
    min_score: float = 0.05,
) -> dict[str, Any]:
    """Rank current passages by cosine similarity against the query vector."""
    selected = provider or build_embedding_provider(settings)
    if not selected.available or isinstance(selected, DisabledEmbeddingProvider):
        return {
            "status": "disabled",
            "provider": selected.provider_name,
            "model": selected.model,
            "results": [],
            "error": None,
        }
    query = query.strip()
    if not query:
        return {
            "status": "succeeded",
            "provider": selected.provider_name,
            "model": selected.model,
            "results": [],
            "error": None,
        }
    try:
        vectors = selected.embed([query])
        if not vectors:
            raise EmbeddingProviderError("Embedding provider returned no query vector.")
        query_vector = [float(value) for value in vectors[0]]
    except Exception as exc:  # noqa: BLE001 - provider outage is structured
        return {
            "status": "failed",
            "provider": selected.provider_name,
            "model": selected.model,
            "results": [],
            "error": str(exc) or "Embedding provider failed.",
        }
    stmt = (
        select(
            DocumentEmbedding,
            DocumentPassage,
            ResearchFile,
            DocumentProcessingRun,
        )
        .join(
            DocumentPassage,
            (DocumentEmbedding.passage_id == DocumentPassage.id)
            & (DocumentPassage.workspace_id == workspace_id),
        )
        .join(
            DocumentProcessingRun,
            (DocumentPassage.run_id == DocumentProcessingRun.id)
            & (DocumentProcessingRun.workspace_id == workspace_id),
        )
        .join(
            ResearchFile,
            (DocumentPassage.document_id == ResearchFile.id)
            & (ResearchFile.workspace_id == workspace_id),
        )
        .where(
            DocumentEmbedding.workspace_id == workspace_id,
            DocumentEmbedding.provider == selected.provider_name,
            DocumentEmbedding.model == selected.model,
            DocumentEmbedding.deleted_at.is_(None),
            DocumentPassage.deleted_at.is_(None),
            DocumentProcessingRun.is_current.is_(True),
            DocumentProcessingRun.deleted_at.is_(None),
            ResearchFile.deleted_at.is_(None),
        )
    )
    if document_ids is not None:
        if not document_ids:
            return {
                "status": "succeeded",
                "provider": selected.provider_name,
                "model": selected.model,
                "results": [],
                "error": None,
            }
        stmt = stmt.where(DocumentEmbedding.document_id.in_(sorted(document_ids)))
    rows = session.execute(stmt.limit(10_000)).all()
    ranked: list[dict[str, Any]] = []
    for embedding, passage, file_row, run_row in rows:
        vector = embedding.vector
        if not isinstance(vector, list):
            continue
        score = cosine_similarity(
            query_vector, [float(v) for v in vector if isinstance(v, (int, float))]
        )
        if score < min_score:
            continue
        ranked.append(
            {
                "documentId": str(file_row.id),
                "file": file_row,
                "passageId": str(passage.id),
                "passage": passage,
                "pageNumber": passage.page_number,
                "section": passage.section,
                "text": passage.text,
                "score": round(score, 5),
                "provider": embedding.provider,
                "model": embedding.model,
                "runId": str(run_row.id),
            }
        )
    ranked.sort(key=lambda item: (-item["score"], item["documentId"], item["passageId"]))
    return {
        "status": "succeeded",
        "provider": selected.provider_name,
        "model": selected.model,
        "results": ranked[: max(1, limit)],
        "error": None,
    }


def semantic_search(
    session: Session,
    *,
    workspace_id: UUID,
    query: str,
    settings: Settings,
    provider: EmbeddingProvider | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Public semantic retrieval result with document metadata summary."""
    outcome = semantic_rank(
        session,
        workspace_id=workspace_id,
        query=query,
        settings=settings,
        provider=provider,
        limit=limit,
    )
    items = []
    for entry in outcome["results"]:
        file_row: ResearchFile = entry["file"]
        items.append(
            {
                "documentId": str(file_row.id),
                "name": file_row.name,
                "kind": file_row.kind,
                "pageNumber": entry["pageNumber"],
                "section": entry["section"],
                "passageId": entry["passageId"],
                "snippet": entry["text"][:400],
                "score": entry["score"],
                "provider": entry["provider"],
                "model": entry["model"],
            }
        )
    outcome["items"] = items
    return outcome


__all__ = [
    "cosine_similarity",
    "embed_run",
    "list_document_embeddings",
    "semantic_rank",
    "semantic_search",
]
