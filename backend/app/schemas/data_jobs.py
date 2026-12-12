"""Typed DTOs for the WP-8 import, export, backup, and restore endpoints.

Wire names are camelCase and mirror ``src/types/index.ts``. Requests reject
unknown fields; the one exception is an imported record's ``status`` and
``mapped`` members, which are accepted for wire compatibility and then ignored
so the server always revalidates from the source values and mapping.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from app.api.requests import StrictRequestModel

ImportSource = Literal["zotero", "bibtex", "csv", "json", "researchos", "folder"]
ImportJobStatus = Literal["ready", "importing", "completed", "cancelled", "failed"]
ImportRecordStatus = Literal["valid", "invalid", "duplicate", "imported", "skipped", "failed"]
ExportScope = Literal[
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
]
ExportFormat = Literal["json", "csv", "bibtex", "markdown"]
RestoreStrategy = Literal["merge", "clean"]


class DataModel(BaseModel):
    """Base for response models read from ORM rows."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        alias_generator=to_camel,
    )


class ImportSourceRecord(StrictRequestModel):
    """One parsed source row.

    ``status`` and ``mapped`` are deliberately accepted and ignored: the server
    derives both from ``values`` and the mapping.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    source_index: int = Field(ge=0)
    values: dict[str, str | None]
    status: str | None = None
    mapped: dict[str, Any] | None = None


class ValidateImportRequest(StrictRequestModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    source: ImportSource | None = None
    mapping: dict[str, str] = Field(default_factory=dict)
    records: list[ImportSourceRecord] = Field(min_length=1, max_length=10_000)
    project_id: UUID | None = None


class CreateImportRequest(ValidateImportRequest):
    source: ImportSource
    file_name: str = Field(default="", max_length=500)


class ExecuteImportRequest(StrictRequestModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    overwrite_duplicates: bool = False


class ImportMappedRecord(DataModel):
    title: str = ""
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    journal: str = ""
    doi: str = ""
    abstract: str = ""
    tags: list[str] = Field(default_factory=list)
    project_id: UUID | None = None
    notes: str = ""
    url: str = ""
    citation: str = ""
    external_id: str = ""


class ImportRecord(DataModel):
    id: str
    source_index: int
    values: dict[str, str]
    mapped: ImportMappedRecord
    status: ImportRecordStatus
    messages: list[str] = Field(default_factory=list)


class ImportSummary(DataModel):
    total: int = 0
    valid: int = 0
    invalid: int = 0
    duplicates: int = 0
    imported: int = 0
    skipped: int = 0
    failed: int = 0


class ImportJobResponse(DataModel):
    id: UUID
    workspace_id: UUID
    source: str
    file_name: str
    project_id: UUID | None = None
    status: ImportJobStatus
    mapping: dict[str, str] = Field(default_factory=dict)
    records: list[ImportRecord] = Field(default_factory=list)
    summary: ImportSummary = Field(default_factory=ImportSummary)
    created_by: UUID | None = None
    created_at: datetime
    completed_at: datetime | None = None
    overwrite_duplicates: bool = False


class ImportValidationResponse(DataModel):
    records: list[ImportRecord] = Field(default_factory=list)
    summary: ImportSummary = Field(default_factory=ImportSummary)
    warnings: list[str] = Field(default_factory=list)


class CreateExportRequest(StrictRequestModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    scope: ExportScope
    format: ExportFormat
    project_id: UUID | None = None


class ExportJobResponse(DataModel):
    id: UUID
    workspace_id: UUID
    scope: str
    format: str
    file_name: str
    included_collections: list[str] = Field(default_factory=list)
    record_counts: dict[str, int] = Field(default_factory=dict)
    bytes: int = 0
    checksum: str = ""
    created_by: UUID | None = None
    created_at: datetime
    simulated: bool = False


class BackupManifestResponse(DataModel):
    id: UUID
    export_job_id: UUID
    workspace_id: UUID
    schema_version: int
    app_version: str
    checksum: str
    checksum_algorithm: str = "SHA-256"
    signature: str | None = None
    signature_algorithm: str = "HMAC-SHA256"
    file_name: str
    included_collections: list[str] = Field(default_factory=list)
    record_counts: dict[str, int] = Field(default_factory=dict)
    bytes: int = 0
    created_by: UUID | None = None
    created_at: datetime
    scope: str | None = None
    complete: bool | None = None
    format: str | None = None
    workspace: dict[str, Any] | None = None
    excluded_collections: list[str] = Field(default_factory=list)
    excluded_fields: dict[str, list[str]] | None = None
    collection_checksums: dict[str, str] | None = None


class ExportResponse(DataModel):
    job: ExportJobResponse
    manifest: BackupManifestResponse | None = None
    content: str
    mime_type: str
    file_name: str


class PreviewRestoreRequest(StrictRequestModel):
    """Preview an uploaded envelope or a stored backup manifest."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    content: str | None = None
    backup_id: UUID | None = None
    remap_workspace: bool = False

    @model_validator(mode="after")
    def _exactly_one_source(self) -> PreviewRestoreRequest:
        if (self.content is None) == (self.backup_id is None):
            raise ValueError("Provide exactly one of content or backupId.")
        return self


class RestoreCollectionPreview(DataModel):
    name: str
    incoming: int = 0
    collisions: int = 0


class RestorePreviewResponse(DataModel):
    schema_version: int
    app_version: str = ""
    checksum_verified: bool
    collections: list[RestoreCollectionPreview] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    total_records: int = 0
    collision_count: int = 0
    duplicate_papers: int = 0
    warnings: list[str] = Field(default_factory=list)
    complete: bool = False
    workspace_match: bool = False


class RestoreRequest(StrictRequestModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    strategy: RestoreStrategy
    confirm: bool = False
    remap_workspace: bool = False


class RestoreResultResponse(DataModel):
    strategy: str
    imported: int = 0
    skipped: int = 0
    collections: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    remapped_workspace: bool = False


__all__ = [
    "BackupManifestResponse",
    "CreateExportRequest",
    "CreateImportRequest",
    "ExecuteImportRequest",
    "ExportFormat",
    "ExportJobResponse",
    "ExportResponse",
    "ExportScope",
    "ImportJobResponse",
    "ImportMappedRecord",
    "ImportRecord",
    "ImportSource",
    "ImportSourceRecord",
    "ImportSummary",
    "ImportValidationResponse",
    "PreviewRestoreRequest",
    "RestoreCollectionPreview",
    "RestorePreviewResponse",
    "RestoreRequest",
    "RestoreResultResponse",
    "RestoreStrategy",
    "ValidateImportRequest",
]
