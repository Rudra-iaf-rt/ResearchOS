"""Deterministic passage indexing for full-text and semantic retrieval."""

from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.intelligence import DocumentPage, DocumentPassage, DocumentProcessingRun
from app.models.knowledge import ResearchFile


def _checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_long_text(text: str, max_chars: int, overlap: int) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else []
    chunks: list[str] = []
    start = 0
    length = len(cleaned)
    safety_overlap = min(overlap, max_chars // 2)
    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            window = cleaned[start:end]
            boundary = max(window.rfind(". "), window.rfind("; "), window.rfind(" "))
            if boundary > max_chars // 2:
                end = start + boundary + 1
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        next_start = max(end - safety_overlap, start + 1)
        start = next_start
    return chunks


def build_passage_specs(pages: list[DocumentPage], settings: Settings) -> list[dict[str, Any]]:
    """Build ordered, page/section-attributed passage specs for one run."""
    specs: list[dict[str, Any]] = []
    current_section = ""
    max_chars = settings.extraction_passage_chars
    overlap = settings.extraction_passage_overlap
    for page in sorted(pages, key=lambda item: item.page_number):
        page_text = page.text or ""
        cursor = 0
        order = 0
        blocks = list(page.blocks or [])
        if not blocks:
            blocks = [
                {"order": index, "type": "paragraph", "text": text}
                for index, text in enumerate(
                    part.strip() for part in re.split(r"\n\s*\n", page_text) if part.strip()
                )
            ]
        for block in blocks:
            if not isinstance(block, dict):
                continue
            text = str(block.get("text") or "").strip()
            if not text:
                continue
            if block.get("type") == "heading":
                current_section = re.sub(r"\s+", " ", text).strip()[:500]
                # A heading itself is still indexed as a short passage.
            chunks = _split_long_text(text, max_chars, overlap)
            for chunk in chunks:
                if not chunk:
                    continue
                found = page_text.find(chunk, cursor)
                start_offset = max(found, 0)
                end_offset = found + len(chunk) if found >= 0 else 0
                if found >= 0:
                    cursor = max(found + 1, end_offset - overlap)
                specs.append(
                    {
                        "page_number": page.page_number,
                        "section": current_section,
                        "order_index": order,
                        "text": chunk,
                        "start_offset": max(0, start_offset),
                        "end_offset": max(0, end_offset),
                        "extraction_method": page.extraction_method,
                        "provenance": (
                            f"page:{page.page_number}:block:{block.get('order', order)}"
                            + (":ocr" if page.ocr_used else "")
                        ),
                        "checksum_sha256": _checksum(chunk),
                    }
                )
                order += 1
    return specs


def index_passages(
    session: Session,
    *,
    workspace_id: UUID,
    document: ResearchFile,
    run: DocumentProcessingRun,
    settings: Settings,
    actor_id: UUID | None = None,
) -> list[DocumentPassage]:
    """Replace one run's passages deterministically (idempotent re-execution)."""
    pages = list(
        session.execute(
            select(DocumentPage)
            .where(
                DocumentPage.workspace_id == workspace_id,
                DocumentPage.document_id == document.id,
                DocumentPage.run_id == run.id,
                DocumentPage.deleted_at.is_(None),
            )
            .order_by(DocumentPage.page_number)
        ).scalars()
    )
    session.execute(
        delete(DocumentPassage).where(
            DocumentPassage.workspace_id == workspace_id,
            DocumentPassage.document_id == document.id,
            DocumentPassage.run_id == run.id,
        )
    )
    session.flush()
    page_by_number = {page.page_number: page for page in pages}
    specs = build_passage_specs(pages, settings)
    rows: list[DocumentPassage] = []
    for spec in specs:
        page = page_by_number[spec["page_number"]]
        row = DocumentPassage(
            workspace_id=workspace_id,
            document_id=document.id,
            run_id=run.id,
            page_id=page.id,
            page_number=spec["page_number"],
            section=spec["section"],
            order_index=spec["order_index"],
            text=spec["text"],
            start_offset=spec["start_offset"],
            end_offset=spec["end_offset"],
            extraction_method=spec["extraction_method"],
            provenance=spec["provenance"],
            checksum_sha256=spec["checksum_sha256"],
            created_by=actor_id or document.created_by,
            updated_by=actor_id or document.updated_by,
        )
        session.add(row)
        rows.append(row)
    session.flush()
    return rows


def current_passages_stmt(workspace_id: UUID, document_id: UUID) -> Any:
    """Select passages belonging to the current processing run of a document."""
    from app.models.knowledge import ResearchFile

    return (
        select(DocumentPassage)
        .join(
            DocumentProcessingRun,
            (DocumentPassage.run_id == DocumentProcessingRun.id)
            & (DocumentPassage.workspace_id == workspace_id),
        )
        .join(
            ResearchFile,
            (DocumentPassage.document_id == ResearchFile.id)
            & (ResearchFile.workspace_id == workspace_id),
        )
        .where(
            DocumentPassage.workspace_id == workspace_id,
            DocumentPassage.document_id == document_id,
            DocumentPassage.deleted_at.is_(None),
            DocumentProcessingRun.is_current.is_(True),
            DocumentProcessingRun.deleted_at.is_(None),
            ResearchFile.deleted_at.is_(None),
        )
        .order_by(DocumentPassage.page_number, DocumentPassage.order_index)
    )


__all__ = [
    "build_passage_specs",
    "current_passages_stmt",
    "index_passages",
]
