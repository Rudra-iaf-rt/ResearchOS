"""Versioned structured analysis with server-verified source references."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.intelligence.constants import ANALYSIS_FIELDS
from app.intelligence.providers import AnalysisContext, ProviderError, build_analysis_provider
from app.models.intelligence import (
    DocumentAnalysis,
    DocumentAnalysisField,
    DocumentPassage,
    DocumentProcessingRun,
)
from app.models.knowledge import ResearchFile


def analyze_run(
    session: Session,
    document: ResearchFile,
    run: DocumentProcessingRun,
    passages: list[DocumentPassage],
    settings: Settings,
    actor_id: UUID,
) -> str:
    provider = build_analysis_provider(settings)
    if not provider.available:
        return "disabled"
    version = session.scalar(
        select(func.max(DocumentAnalysis.version_number)).where(
            DocumentAnalysis.workspace_id == document.workspace_id,
            DocumentAnalysis.document_id == document.id,
        )
    )
    result = DocumentAnalysis(
        workspace_id=document.workspace_id,
        document_id=document.id,
        run_id=run.id,
        version_number=(version or 0) + 1,
        provider=provider.provider_name,
        model=provider.model,
        status="succeeded",
        is_current=True,
        completed_at=datetime.now(UTC),
        created_by=actor_id,
        updated_by=actor_id,
    )
    source = {str(passage.id): passage for passage in passages}
    try:
        suggestions = provider.analyze(
            AnalysisContext(
                document_id=str(document.id),
                filename=document.name,
                passages=[
                    {
                        "id": str(passage.id),
                        "page_number": passage.page_number,
                        "text": passage.text,
                    }
                    for passage in passages
                ],
            )
        )
    except ProviderError:
        result.status = "failed"
        result.error_code = "ANALYSIS_UNAVAILABLE"
        result.is_current = False
        session.add(result)
        return result.status
    previous = session.scalar(
        select(DocumentAnalysis).where(
            DocumentAnalysis.workspace_id == document.workspace_id,
            DocumentAnalysis.document_id == document.id,
            DocumentAnalysis.is_current.is_(True),
        )
    )
    if previous is not None:
        previous.is_current = False
    session.add(result)
    session.flush()
    seen: set[str] = set()
    for suggestion in suggestions:
        passage = source.get(str(suggestion.source_passage_id))
        if (
            passage is None
            or suggestion.field_name not in ANALYSIS_FIELDS
            or suggestion.field_name in seen
            or not suggestion.value
        ):
            continue
        seen.add(suggestion.field_name)
        session.add(
            DocumentAnalysisField(
                workspace_id=document.workspace_id,
                analysis_id=result.id,
                field_name=suggestion.field_name,
                value=suggestion.value,
                machine_value=suggestion.value,
                source_page=passage.page_number,
                source_passage_id=passage.id,
                source_text=passage.text,
                method=suggestion.method,
                confidence=suggestion.confidence,
                status="suggested",
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    if not seen:
        result.status = "unavailable"
    return result.status
