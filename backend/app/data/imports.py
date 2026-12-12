"""Server-side library import validation and execution (WP-8).

The client may send source rows, a target-field mapping, and a file name. It
may **not** choose a record status, mapped values, or the resulting paper
fields: both creation and execution derive those on the server. Duplicate keys
mirror ``src/features/import/lib/mapping.ts`` (normalized DOI, external id,
then normalized title + year).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode, FieldError
from app.identity.principal import Principal
from app.models.common import uuid7
from app.models.data_jobs import ImportJob
from app.models.knowledge import Paper
from app.models.projects import Project

IMPORT_SOURCES = {"zotero", "bibtex", "csv", "json", "researchos", "folder"}
TARGET_FIELDS = {
    "title",
    "authors",
    "year",
    "journal",
    "doi",
    "abstract",
    "tags",
    "notes",
    "url",
    "citation",
    "externalId",
}
STATUS_VALUES = {"valid", "invalid", "duplicate", "imported", "skipped", "failed"}
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)
LIST_SPLIT_RE = re.compile(r"\s*(?:;|\||\n|,\s*(?=[A-Z][a-z]))\s*")
AUTHOR_SPLIT_RE = re.compile(r"\s+and\s+|;", re.IGNORECASE)
YEAR_RE = re.compile(r"\d{4}")


@dataclass(slots=True)
class ValidationResult:
    records: list[dict[str, Any]]
    summary: dict[str, int]
    warnings: list[str]


def _invalid(detail: str, field: str = "body") -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        detail,
        errors=[FieldError(field=field, code="INVALID", message=detail)],
    )


def normalize_doi(value: str) -> str:
    return _normalize_doi(value)


def _normalize_doi(value: str) -> str:
    text = value.strip()
    text = re.sub(r"^https?://(dx\.)?doi\.org/", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^doi:\s*", "", text, flags=re.IGNORECASE)
    return text.strip()


def split_list(value: str) -> list[str]:
    return [item.strip() for item in LIST_SPLIT_RE.split(value) if item.strip()]


def normalize_authors(value: str) -> list[str]:
    if not value.strip():
        return []
    authors: list[str] = []
    for author in AUTHOR_SPLIT_RE.split(value):
        cleaned = author.strip()
        if not cleaned:
            continue
        if "," in cleaned:
            last, rest = cleaned.split(",", 1)
            cleaned = f"{rest.strip()} {last.strip()}".strip()
        authors.append(cleaned)
    return authors


def map_record(
    values: dict[str, str], mapping: dict[str, str], project_id: UUID | None
) -> dict[str, Any]:
    def read(field: str) -> str:
        column = mapping.get(field)
        return values.get(column, "").strip() if column else ""

    year_text = read("year")
    year_match = YEAR_RE.search(year_text)
    return {
        "title": read("title"),
        "authors": normalize_authors(read("authors")),
        "year": int(year_match.group(0)) if year_match else None,
        "journal": read("journal"),
        "doi": _normalize_doi(read("doi")),
        "abstract": read("abstract"),
        "tags": split_list(read("tags")),
        "projectId": str(project_id) if project_id else None,
        "notes": read("notes"),
        "url": read("url"),
        "citation": read("citation"),
        "externalId": read("externalId"),
    }


def _title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def duplicate_keys(mapped: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    if mapped.get("doi"):
        keys.append(f"doi:{_normalize_doi(str(mapped['doi'])).lower()}")
    if mapped.get("externalId"):
        keys.append(f"ext:{str(mapped['externalId']).strip()}")
    if mapped.get("title"):
        year = mapped.get("year")
        keys.append(f"title:{_title_key(str(mapped['title']))}:{year if year is not None else ''}")
    return keys


def _paper_keys(paper: Paper) -> list[str]:
    keys: list[str] = []
    if paper.doi:
        keys.append(f"doi:{_normalize_doi(paper.doi).lower()}")
    if paper.external_id:
        keys.append(f"ext:{paper.external_id.strip()}")
    if paper.title:
        keys.append(f"title:{_title_key(paper.title)}:{paper.year}")
    return keys


def existing_keys(papers: list[Paper]) -> set[str]:
    keys: set[str] = set()
    for paper in papers:
        keys.update(_paper_keys(paper))
    return keys


def active_papers(session: Session, workspace_id: UUID) -> list[Paper]:
    return list(
        session.execute(
            select(Paper).where(
                Paper.workspace_id == workspace_id,
                Paper.deleted_at.is_(None),
            )
        ).scalars()
    )


def validate_records(
    source_records: list[dict[str, Any]],
    mapping: dict[str, str],
    project_id: UUID | None,
    papers: list[Paper],
) -> ValidationResult:
    """Validate server-side. Any client status/mapped values are ignored."""
    keys = existing_keys(papers)
    batch_keys: set[str] = set()
    warnings: list[str] = []
    records: list[dict[str, Any]] = []

    for index, source in enumerate(source_records):
        source_index = source.get("sourceIndex", index)
        if not isinstance(source_index, int) or isinstance(source_index, bool):
            raise _invalid("Each import record needs a numeric sourceIndex.", "records")
        values = source.get("values")
        if not isinstance(values, dict):
            raise _invalid("Each import record needs a values object.", "records")
        cleaned_values = {
            str(key): "" if value is None else str(value) for key, value in values.items()
        }
        mapped = map_record(cleaned_values, mapping, project_id)
        messages: list[str] = []
        if not mapped["title"]:
            messages.append("Title is required.")
        year = mapped["year"]
        if year is not None and not 1800 <= year <= 2100:
            messages.append("Publication year must be between 1800 and 2100.")
        if mapped["doi"] and not DOI_RE.match(mapped["doi"]):
            messages.append("DOI does not look like a valid DOI (10.xxxx/...).")

        if messages:
            status = "invalid"
        else:
            candidates = duplicate_keys(mapped)
            existing_match = next((key for key in candidates if key in keys), None)
            batch_match = next((key for key in candidates if key in batch_keys), None)
            if existing_match or batch_match:
                status = "duplicate"
                messages.append(
                    "A matching paper already exists in the library."
                    if existing_match
                    else "A matching record appears earlier in this import."
                )
            else:
                status = "valid"
                batch_keys.update(candidates)

        records.append(
            {
                "id": source.get("id") or str(uuid7()),
                "sourceIndex": source_index,
                "values": cleaned_values,
                "mapped": mapped,
                "status": status,
                "messages": messages,
            }
        )

    summary = _summarize(records)
    if summary["invalid"]:
        warnings.append(
            f"{summary['invalid']} record{'s' if summary['invalid'] != 1 else ''} "
            "need correction or will be skipped."
        )
    if summary["duplicates"]:
        warnings.append(
            f"{summary['duplicates']} duplicate record{'s' if summary['duplicates'] != 1 else ''} "
            "will be skipped unless you explicitly allow overwrite."
        )
    return ValidationResult(records=records, summary=summary, warnings=warnings)


def _empty_summary(total: int = 0) -> dict[str, int]:
    return {
        "total": total,
        "valid": 0,
        "invalid": 0,
        "duplicates": 0,
        "imported": 0,
        "skipped": 0,
        "failed": 0,
    }


def _summarize(records: list[dict[str, Any]]) -> dict[str, int]:
    summary = _empty_summary(len(records))
    for record in records:
        status = record.get("status")
        if status == "valid":
            summary["valid"] += 1
        elif status == "invalid":
            summary["invalid"] += 1
        elif status == "duplicate":
            summary["duplicates"] += 1
        elif status == "imported":
            summary["imported"] += 1
        elif status == "skipped":
            summary["skipped"] += 1
        elif status == "failed":
            summary["failed"] += 1
    return summary


def _validate_mapping(mapping: Any) -> dict[str, str]:
    if mapping is None:
        return {}
    if not isinstance(mapping, dict):
        raise _invalid("Mapping must be an object of target field to source column.", "mapping")
    result: dict[str, str] = {}
    for key, value in mapping.items():
        if key not in TARGET_FIELDS:
            raise _invalid(f"Unknown import target field: {key}.", "mapping")
        if not isinstance(value, str) or not value:
            raise _invalid("Each mapping value must be a non-empty source column.", "mapping")
        result[str(key)] = value
    return result


def _resolve_project(session: Session, workspace_id: UUID, project_id: UUID | None) -> UUID | None:
    if project_id is None:
        return None
    project = session.execute(
        select(Project.id).where(
            Project.id == project_id,
            Project.workspace_id == workspace_id,
            Project.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if project is None:
        raise _invalid("Choose a project in this workspace.", "projectId")
    return project


def create_import_job(
    session: Session,
    principal: Principal,
    *,
    source: str,
    file_name: str,
    mapping: dict[str, str] | None,
    records: list[dict[str, Any]],
    project_id: UUID | None,
) -> ImportJob:
    """Create a ready-to-execute job with server-derived statuses and mappings."""
    if source not in IMPORT_SOURCES:
        raise _invalid("Unsupported import source.", "source")
    if not isinstance(records, list) or not records:
        raise _invalid("No records are ready to import.", "records")
    if len(records) > 10_000:
        raise AppError(ErrorCode.PAYLOAD_TOO_LARGE, "Import contains too many records.")
    clean_mapping = _validate_mapping(mapping)
    resolved_project = _resolve_project(session, principal.workspace_id, project_id)
    papers = active_papers(session, principal.workspace_id)
    validation = validate_records(records, clean_mapping, resolved_project, papers)

    stored: list[dict[str, Any]] = []
    for record in validation.records:
        stored.append(
            {
                "id": _record_id(),
                "sourceIndex": record["sourceIndex"],
                "values": record["values"],
                "mapped": record["mapped"],
                "status": record["status"],
                "messages": record["messages"],
            }
        )

    job = ImportJob(
        workspace_id=principal.workspace_id,
        source=source,
        file_name=file_name or "",
        project_id=resolved_project,
        status="ready",
        mapping=clean_mapping,
        records=stored,
        summary=validation.summary,
        completed_at=None,
        overwrite_duplicates=False,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(job)
    session.flush()
    session.refresh(job)
    return job


def _record_id() -> str:
    return str(uuid7())


def validate_import(
    session: Session,
    principal: Principal,
    *,
    mapping: dict[str, str] | None,
    records: list[dict[str, Any]],
    project_id: UUID | None,
) -> ValidationResult:
    clean_mapping = _validate_mapping(mapping)
    resolved_project = _resolve_project(session, principal.workspace_id, project_id)
    papers = active_papers(session, principal.workspace_id)
    return validate_records(records, clean_mapping, resolved_project, papers)


def _find_existing(papers: list[Paper], mapped: dict[str, Any]) -> Paper | None:
    wanted = set(duplicate_keys(mapped))
    for paper in papers:
        if wanted.intersection(_paper_keys(paper)):
            return paper
    return None


def _paper_payload(
    *,
    workspace_id: UUID,
    principal: Principal,
    job: ImportJob,
    mapped: dict[str, Any],
    values: dict[str, str],
    project_id: UUID | None,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "workspace_id": workspace_id,
        "title": mapped["title"],
        "authors": mapped["authors"],
        "year": mapped["year"] if mapped["year"] is not None else now.year,
        "journal": mapped["journal"],
        "doi": mapped["doi"],
        "abstract": mapped["abstract"],
        "tags": mapped["tags"],
        "project_id": project_id,
        "read_status": "unread",
        "favorite": False,
        "citations": 0,
        "added_at": now,
        "notes": mapped["notes"] or None,
        "url": mapped["url"] or None,
        "citation": mapped["citation"] or None,
        "external_id": mapped["externalId"] or None,
        "provenance": {
            "source": job.source,
            "sourceFile": job.file_name,
            "importedAt": now.isoformat(),
            "importJobId": str(job.id),
            "sourceExternalId": mapped["externalId"] or None,
            "originalValues": values,
            "mapping": dict(job.mapping or {}),
        },
        "created_by": principal.user_id,
        "updated_by": principal.user_id,
    }


def execute_import(
    session: Session,
    principal: Principal,
    job: ImportJob,
    *,
    overwrite_duplicates: bool = False,
) -> dict[str, int]:
    """Revalidate durable source rows and import new papers in one transaction."""
    if job.status in {"completed", "cancelled"}:
        return cast(dict[str, int], job.summary or {})

    source_records = [
        {
            "id": record.get("id"),
            "sourceIndex": record.get("sourceIndex", index),
            "values": record.get("values", {}),
        }
        for index, record in enumerate(job.records or [])
    ]
    # Revalidate from the server-owned source rows and mapping. Client status
    # and mapped values are never read here.
    validation = validate_records(
        source_records,
        cast(dict[str, str], job.mapping or {}),
        job.project_id,
        active_papers(session, principal.workspace_id),
    )
    records = validation.records
    job.status = "importing"
    job.overwrite_duplicates = bool(overwrite_duplicates)
    job.completed_at = None

    project_id = job.project_id
    if project_id is not None:
        project_id = session.execute(
            select(Project.id).where(
                Project.id == project_id,
                Project.workspace_id == principal.workspace_id,
                Project.deleted_at.is_(None),
            )
        ).scalar_one_or_none()

    papers = active_papers(session, principal.workspace_id)
    for record in records:
        mapped = record["mapped"]
        status = record["status"]
        if status == "invalid":
            record["status"] = "skipped"
            record["messages"] = [*record["messages"], "Skipped during import."]
            continue
        if status == "duplicate":
            if not overwrite_duplicates:
                record["status"] = "skipped"
                record["messages"] = [
                    *record["messages"],
                    "Duplicate skipped. No existing paper was changed.",
                ]
                continue
            existing = _find_existing(papers, mapped)
            if existing is None:
                record["status"] = "failed"
                record["messages"] = [
                    *record["messages"],
                    "The duplicate could not be matched for overwrite.",
                ]
                continue
            existing.title = mapped["title"] or existing.title
            existing.authors = mapped["authors"]
            existing.year = mapped["year"] if mapped["year"] is not None else existing.year
            existing.journal = mapped["journal"] or existing.journal
            existing.doi = mapped["doi"] or existing.doi
            existing.abstract = mapped["abstract"] or existing.abstract
            existing.tags = mapped["tags"]
            existing.project_id = project_id
            existing.notes = mapped["notes"] or existing.notes
            existing.url = mapped["url"] or existing.url
            existing.citation = mapped["citation"] or existing.citation
            existing.external_id = mapped["externalId"] or existing.external_id
            existing.provenance = _paper_payload(
                workspace_id=principal.workspace_id,
                principal=principal,
                job=job,
                mapped=mapped,
                values=record["values"],
                project_id=project_id,
            )["provenance"]
            existing.updated_by = principal.user_id
            existing.version = int(existing.version) + 1
            record["status"] = "imported"
            record["messages"] = [
                *record["messages"],
                "Existing paper overwritten after confirmation.",
            ]
            continue
        if status == "valid":
            paper = Paper(
                **_paper_payload(
                    workspace_id=principal.workspace_id,
                    principal=principal,
                    job=job,
                    mapped=mapped,
                    values=record["values"],
                    project_id=project_id,
                )
            )
            session.add(paper)
            papers.append(paper)
            record["status"] = "imported"
            continue
        record["status"] = "skipped"

    for record in records:
        if record["status"] in {"valid", "duplicate", "invalid"}:
            record["status"] = "skipped"
            if not any("Skipped" in message for message in record["messages"]):
                record["messages"] = [*record["messages"], "Skipped during import."]

    summary = _summarize(records)
    job.records = [
        {
            "id": record.get("id") or _record_id(),
            "sourceIndex": record["sourceIndex"],
            "values": record["values"],
            "mapped": record["mapped"],
            "status": record["status"],
            "messages": record["messages"],
        }
        for record in records
    ]
    job.summary = cast(dict[str, object], summary)
    job.status = "completed"
    job.completed_at = datetime.now(UTC)
    session.flush()
    session.refresh(job)
    return summary


def cancel_import(session: Session, job: ImportJob) -> bool:
    """Persist cancellation. Returns whether the job changed."""
    if job.status == "completed":
        return False
    if job.status == "cancelled":
        return False
    job.status = "cancelled"
    job.completed_at = datetime.now(UTC)
    job.summary = cast(dict[str, object], _summarize(job.records or []))
    session.flush()
    session.refresh(job)
    return True


def decode_records(raw: Any) -> list[dict[str, Any]]:
    """Return the stored JSONB record list with a stable shape."""
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict)]


__all__ = [
    "IMPORT_SOURCES",
    "STATUS_VALUES",
    "TARGET_FIELDS",
    "ValidationResult",
    "active_papers",
    "cancel_import",
    "create_import_job",
    "decode_records",
    "duplicate_keys",
    "execute_import",
    "existing_keys",
    "map_record",
    "normalize_authors",
    "normalize_doi",
    "split_list",
    "validate_import",
    "validate_records",
]
