"""Analysis field catalogue and shared enum-like constants."""

from __future__ import annotations

ANALYSIS_FIELDS: tuple[str, ...] = (
    "problem",
    "objectives",
    "questions",
    "methodology",
    "dataset",
    "tools",
    "experimental_setup",
    "findings",
    "contributions",
    "limitations",
    "future_directions",
)

ANALYSIS_FIELD_LABELS: dict[str, str] = {
    "problem": "Problem",
    "objectives": "Objectives",
    "questions": "Research questions",
    "methodology": "Methodology",
    "dataset": "Dataset",
    "tools": "Tools",
    "experimental_setup": "Experimental setup",
    "findings": "Findings",
    "contributions": "Contributions",
    "limitations": "Limitations",
    "future_directions": "Future directions",
}

ANALYSIS_METHODS: tuple[str, ...] = (
    "direct_extraction",
    "machine_interpretation",
    "researcher_verified",
    "unavailable",
)

ANALYSIS_FIELD_STATUSES: tuple[str, ...] = (
    "suggested",
    "approved",
    "rejected",
    "edited",
)

DOCUMENT_STATES: tuple[str, ...] = (
    "uploaded",
    "queued",
    "extracting",
    "metadata_extraction",
    "indexing",
    "embedding",
    "analysis",
    "completed",
    "partially_completed",
    "failed",
    "cancelled",
)

STAGE_OUTCOMES: tuple[str, ...] = (
    "pending",
    "running",
    "succeeded",
    "failed",
    "disabled",
    "unavailable",
    "skipped",
    "cancelled",
)

DATASET_FORMATS: tuple[str, ...] = ("csv", "json", "txt", "zip")


__all__ = [
    "ANALYSIS_FIELDS",
    "ANALYSIS_FIELD_LABELS",
    "ANALYSIS_FIELD_STATUSES",
    "ANALYSIS_METHODS",
    "DATASET_FORMATS",
    "DOCUMENT_STATES",
    "STAGE_OUTCOMES",
]
