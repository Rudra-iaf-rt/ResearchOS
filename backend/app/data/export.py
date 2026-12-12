"""Export and backup artifact creation (WP-8)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.data.envelope import payload_checksum, payload_signature
from app.data.registry import (
    BACKUP_FORMAT,
    BACKUP_KIND,
    BACKUP_SCHEMA_VERSION,
    EXCLUDED_COLLECTIONS,
    EXPORT_FORMATS,
    PARTIAL_EXPORT_KIND,
    collect_scope_payload,
    payload_checksums,
    payload_counts,
    sanitize_payload,
    workspace_identity,
)
from app.identity.principal import Principal
from app.models.data_jobs import BackupManifest, ExportJob

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


@dataclass(slots=True)
class ExportResult:
    job: ExportJob
    manifest: BackupManifest | None
    content: str
    mime_type: str
    file_name: str


def sanitize_csv_cell(value: str) -> str:
    """Prefix spreadsheet-formula cells with an apostrophe."""
    return f"'{value}" if value.startswith(FORMULA_START) else value


def escape_csv_cell(value: str) -> str:
    safe = sanitize_csv_cell(value)
    return f'"{safe.replace(chr(34), chr(34) * 2)}"'


def to_csv(rows: list[list[str]]) -> str:
    return "\r\n".join(",".join(escape_csv_cell(cell) for cell in row) for row in rows)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def papers_to_csv(papers: list[dict[str, Any]]) -> str:
    header = [
        "Title",
        "Authors",
        "Year",
        "Journal",
        "DOI",
        "Tags",
        "Project",
        "Read status",
        "Added",
    ]
    rows = [header]
    for paper in papers:
        rows.append(
            [
                _text(paper.get("title")),
                "; ".join(_text(item) for item in (paper.get("authors") or [])),
                _text(paper.get("year")),
                _text(paper.get("journal")),
                _text(paper.get("doi")),
                "; ".join(_text(item) for item in (paper.get("tags") or [])),
                _text(paper.get("project_id")),
                _text(paper.get("read_status")),
                _text(paper.get("added_at")),
            ]
        )
    return to_csv(rows)


def _bibtex_key(title: str, paper_id: str) -> str:
    normalized = "".join(character.lower() for character in title if character.isalnum())
    return (normalized[:24] or paper_id) or "researchos"


def papers_to_bibtex(papers: list[dict[str, Any]]) -> str:
    entries: list[str] = []
    for paper in papers:
        fields = [
            ("title", _text(paper.get("title"))),
            ("author", " and ".join(_text(item) for item in (paper.get("authors") or []))),
            ("year", _text(paper.get("year"))),
            ("journal", _text(paper.get("journal"))),
            ("doi", _text(paper.get("doi"))),
            ("abstract", _text(paper.get("abstract"))),
            ("keywords", ", ".join(_text(item) for item in (paper.get("tags") or []))),
            ("url", _text(paper.get("url"))),
        ]
        body = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields if value.strip())
        key = _bibtex_key(_text(paper.get("title")), _text(paper.get("id")))
        entries.append(f"@article{{{key},\n{body}\n}}")
    return "\n\n".join(entries)


def _strip_html(value: str) -> str:
    import re

    text = re.sub(r"<[^>]+>", " ", value).replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", text).strip()


def notebooks_to_markdown(notebooks: list[dict[str, Any]], entries: list[dict[str, Any]]) -> str:
    by_notebook: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        by_notebook.setdefault(_text(entry.get("notebook_id")), []).append(entry)
    for rows in by_notebook.values():
        rows.sort(key=lambda item: (int(item.get("position") or 0), _text(item.get("id"))))

    sections: list[str] = []
    for notebook in notebooks:
        rows = by_notebook.get(_text(notebook.get("id")), [])
        rendered: list[str] = []
        for entry in rows:
            body = _strip_html(_text(entry.get("content_html")))
            updated = _text(entry.get("entry_updated_at"))
            rendered.append(f"### {_text(entry.get('title'))}\n\n{body}\n\n_Updated {updated}_")
        entries_text = "\n\n".join(rendered)
        title = _text(notebook.get("title"))
        description = _text(notebook.get("description"))
        sections.append(f"# {title}\n\n{description}\n\n{entries_text}")
    return "\n\n---\n\n".join(sections)


def _file_base(scope: str, project_id: UUID | None) -> str:
    stamp = datetime.now(UTC).date().isoformat()
    if scope == "project" and project_id is not None:
        return f"researchos-project-{project_id}-{stamp}"
    return f"researchos-{scope}-{stamp}"


def _manifest_wire(manifest: BackupManifest) -> dict[str, Any]:
    return {
        "id": str(manifest.id),
        "exportJobId": str(manifest.export_job_id),
        "workspaceId": str(manifest.workspace_id),
        "schemaVersion": manifest.schema_version,
        "appVersion": manifest.app_version,
        "checksum": manifest.checksum,
        "checksumAlgorithm": manifest.checksum_algorithm,
        "signature": manifest.signature,
        "signatureAlgorithm": "HMAC-SHA256",
        "fileName": manifest.file_name,
        "includedCollections": list(manifest.included_collections or []),
        "recordCounts": dict(manifest.record_counts or {}),
        "bytes": manifest.bytes,
        "createdBy": str(manifest.created_by) if manifest.created_by else None,
        "createdAt": (manifest.created_at or datetime.now(UTC)).isoformat(),
        "scope": manifest.scope,
        "complete": manifest.complete,
        "format": manifest.format,
        "workspace": dict(manifest.workspace or {}),
        "excludedCollections": list(manifest.excluded_collections or []),
        "excludedFields": dict(manifest.excluded_fields or {}),
        "collectionChecksums": dict(manifest.collection_checksums or {}),
    }


def manifest_wire(manifest: BackupManifest) -> dict[str, Any]:
    """Public helper used by the API response model."""
    return _manifest_wire(manifest)


def create_export(
    session: Session,
    principal: Principal,
    settings: Settings,
    *,
    scope: str,
    format: str,
    project_id: UUID | None = None,
) -> ExportResult:
    """Create an export job and (for JSON) a signed backup manifest."""
    if format not in EXPORT_FORMATS:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Unsupported export format.")
    if scope not in {
        "workspace",
        "project",
        "notebook",
        "library",
        "experiments",
        "hypotheses",
        "decisions",
        "snapshots",
        "comments",
        "files",
        "activity",
    }:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Unsupported export scope.")
    if scope == "project" and project_id is None:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Choose a project to export.")

    raw_payload = collect_scope_payload(session, principal.workspace_id, scope, project_id)
    payload, excluded_fields = sanitize_payload(raw_payload)
    counts = payload_counts(payload)
    base = _file_base(scope, project_id)

    if format in {"csv", "bibtex"} and not payload.get("papers"):
        detail = (
            "This scope has no library papers to export as CSV or BibTeX."
            if format == "csv"
            else "This scope has no library papers to export as BibTeX."
        )
        raise AppError(ErrorCode.VALIDATION_ERROR, detail)
    if format == "markdown" and not payload.get("notebooks"):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "This scope has no notebooks to export as Markdown.",
        )

    extension = {"json": "json", "csv": "csv", "bibtex": "bib", "markdown": "md"}[format]
    mime_type = {
        "json": "application/json",
        "csv": "text/csv",
        "bibtex": "application/x-bibtex",
        "markdown": "text/markdown",
    }[format]
    file_name = f"{base}.{extension}"

    complete = scope == "workspace" and format == "json"
    kind = BACKUP_KIND if complete else PARTIAL_EXPORT_KIND
    checksum = payload_checksum(payload)
    signature = payload_signature(payload, settings.backup_signing_key)
    collection_checksums = payload_checksums(payload)

    job = ExportJob(
        workspace_id=principal.workspace_id,
        scope=scope,
        format=format,
        file_name=file_name,
        included_collections=list(payload.keys()),
        record_counts=counts,
        bytes=0,
        checksum="",
        simulated=False,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(job)
    session.flush()

    manifest: BackupManifest | None = None
    if format == "json":
        manifest = BackupManifest(
            workspace_id=principal.workspace_id,
            export_job_id=job.id,
            schema_version=BACKUP_SCHEMA_VERSION,
            app_version=settings.app_version,
            checksum=checksum,
            checksum_algorithm="SHA-256",
            file_name=file_name,
            included_collections=list(payload.keys()),
            record_counts=counts,
            bytes=0,
            scope=scope,
            complete=complete,
            format=BACKUP_FORMAT,
            workspace=workspace_identity(session, principal.workspace_id),
            excluded_collections=list(EXCLUDED_COLLECTIONS) if complete else [],
            excluded_fields=excluded_fields,
            collection_checksums=collection_checksums,
            payload=payload,
            signature=signature,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(manifest)
        session.flush()

        envelope = {
            "kind": kind,
            "schemaVersion": BACKUP_SCHEMA_VERSION,
            "appVersion": settings.app_version,
            "manifest": _manifest_wire(manifest),
            "payload": payload,
        }
        content = json.dumps(envelope, indent=2)
        mime_type = "application/json"
    elif format == "csv":
        content = papers_to_csv(payload.get("papers", []))
    elif format == "bibtex":
        content = papers_to_bibtex(payload.get("papers", []))
    else:
        content = notebooks_to_markdown(
            payload.get("notebooks", []), payload.get("notebookEntries", [])
        )

    byte_length = len(content.encode("utf-8"))
    job.bytes = byte_length
    job.checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if manifest is not None:
        manifest.bytes = byte_length
        # Rebuild the envelope so its manifest reflects the final byte length.
        envelope = {
            "kind": kind,
            "schemaVersion": BACKUP_SCHEMA_VERSION,
            "appVersion": settings.app_version,
            "manifest": _manifest_wire(manifest),
            "payload": payload,
        }
        content = json.dumps(envelope, indent=2)
        job.bytes = len(content.encode("utf-8"))
        job.checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()
        manifest.bytes = job.bytes

    session.flush()
    return ExportResult(
        job=job,
        manifest=manifest,
        content=content,
        mime_type=mime_type,
        file_name=file_name,
    )


__all__ = [
    "ExportResult",
    "create_export",
    "escape_csv_cell",
    "manifest_wire",
    "notebooks_to_markdown",
    "papers_to_bibtex",
    "papers_to_csv",
    "sanitize_csv_cell",
    "to_csv",
]
