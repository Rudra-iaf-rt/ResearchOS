"""Source loading and integrity checks for the v8 ETL dry-run.

The loader accepts only a complete ``researchos.backup`` workspace envelope. It
verifies every checksum the browser wrote with JavaScript-compatible
serialization, compares manifest counts with the payload, and validates the
relationship graph before anything is written to the database.

A source record that cannot be migrated without inventing a relationship is
quarantined with its legacy id and a reason. Structural problems (a missing id,
a duplicate id, a required reference to a missing record) are errors; the two
collections that legitimately point at namespaced artifacts which were never
persisted (graph edges and citations) produce warnings so the dry-run can still
account for every dropped row explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.data.envelope import parse_envelope
from app.data.registry import BACKUP_KIND, BACKUP_SCHEMA_VERSION
from app.etl.jsjson import js_checksum
from app.etl.spec import EXCLUDED_COLLECTIONS, FULL_BACKUP_COLLECTIONS
from app.etl.transform import QuarantineRecord, validate_source


class EtlSourceError(ValueError):
    """The submitted backup cannot be accepted as a migration source."""


@dataclass(slots=True)
class PreparedSource:
    """A verified v8 backup and the accepted records for each collection."""

    payload: dict[str, list[dict[str, Any]]]
    envelope: dict[str, Any]
    valid_records: dict[str, list[dict[str, Any]]]
    quarantined: list[QuarantineRecord]
    rejected: set[tuple[str, int]]
    source_checksum: str
    collection_checksums: dict[str, str]
    record_counts: dict[str, int]
    source_workspace_id: str | None
    source_workspace_name: str | None
    source_workspace_slug: str | None
    manifest_id: str | None
    source_verified: bool = True

    @property
    def source_counts(self) -> dict[str, int]:
        return {name: len(rows) for name, rows in self.payload.items()}

    @property
    def critical_quarantine(self) -> list[QuarantineRecord]:
        return [record for record in self.quarantined if record.severity == "error"]

    @property
    def warning_quarantine(self) -> list[QuarantineRecord]:
        return [record for record in self.quarantined if record.severity == "warning"]

    @property
    def excluded(self) -> dict[str, str]:
        return dict(EXCLUDED_COLLECTIONS)


def load_backup(path: Path | str) -> dict[str, Any]:
    """Read a backup envelope from disk and parse it defensively."""
    file_path = Path(path)
    try:
        content = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EtlSourceError(f"Cannot read backup file {file_path}: {exc}") from exc
    try:
        return parse_envelope(content)
    except Exception as exc:  # AppError carries the validation detail
        raise EtlSourceError(str(exc)) from exc


def _require_complete_backup(envelope: dict[str, Any]) -> None:
    if envelope.get("kind") != BACKUP_KIND:
        raise EtlSourceError(
            f"ETL requires a complete {BACKUP_KIND} envelope, not {envelope.get('kind')!r}."
        )
    if envelope.get("schemaVersion") != BACKUP_SCHEMA_VERSION:
        raise EtlSourceError(
            f"ETL requires backup schema v{BACKUP_SCHEMA_VERSION}, got "
            f"{envelope.get('schemaVersion')!r}."
        )
    manifest = envelope.get("manifest") or {}
    if manifest.get("complete") is not True:
        raise EtlSourceError("ETL requires a complete workspace backup.")
    if manifest.get("scope") != "workspace":
        raise EtlSourceError("ETL requires a workspace-scoped backup.")


def _verify_payload_checksums(envelope: dict[str, Any]) -> tuple[str, dict[str, str]]:
    manifest = envelope.get("manifest") or {}
    payload = envelope["payload"]
    expected = manifest.get("checksum")
    if not isinstance(expected, str) or not expected:
        raise EtlSourceError("The backup manifest is missing its payload checksum.")
    actual = js_checksum(payload)
    if actual != expected:
        raise EtlSourceError(
            "Backup payload checksum does not match. The file was modified or is incomplete."
        )
    raw_collection_checksums = manifest.get("collectionChecksums")
    if not isinstance(raw_collection_checksums, dict):
        raise EtlSourceError("The backup manifest is missing per-collection checksums.")
    collection_checksums: dict[str, str] = {}
    for name in FULL_BACKUP_COLLECTIONS:
        expected_collection = raw_collection_checksums.get(name)
        if not isinstance(expected_collection, str) or not expected_collection:
            raise EtlSourceError(f"The backup manifest has no checksum for {name!r}.")
        actual_collection = js_checksum(payload[name])
        if actual_collection != expected_collection:
            raise EtlSourceError(
                f"Backup collection {name!r} checksum does not match its manifest."
            )
        collection_checksums[name] = expected_collection
    return actual, collection_checksums


def _verify_collections_and_counts(
    envelope: dict[str, Any],
) -> tuple[dict[str, int], dict[str, Any]]:
    payload = envelope["payload"]
    present = set(payload)
    required = set(FULL_BACKUP_COLLECTIONS)
    missing = sorted(required - present)
    extra = sorted(present - required)
    if missing or extra:
        raise EtlSourceError(
            "A complete v8 backup must contain exactly the documented collections; "
            f"missing={missing}, unexpected={extra}."
        )
    included = envelope.get("manifest", {}).get("includedCollections")
    if isinstance(included, list) and set(included) != required:
        raise EtlSourceError("Manifest includedCollections does not match the payload.")
    record_counts = envelope.get("manifest", {}).get("recordCounts")
    counts = {name: len(payload[name]) for name in FULL_BACKUP_COLLECTIONS}
    if isinstance(record_counts, dict):
        mismatched = {
            name: (counts[name], record_counts.get(name))
            for name in FULL_BACKUP_COLLECTIONS
            if record_counts.get(name) != counts[name]
        }
        if mismatched:
            raise EtlSourceError(f"Manifest record counts do not match the payload: {mismatched}.")
    return counts, envelope.get("manifest", {})


def prepare_source(envelope: dict[str, Any]) -> PreparedSource:
    """Verify a parsed envelope and return accepted records per collection."""
    _require_complete_backup(envelope)
    source_checksum, collection_checksums = _verify_payload_checksums(envelope)
    record_counts, manifest = _verify_collections_and_counts(envelope)
    payload = envelope["payload"]

    quarantined = validate_source(payload)
    rejected = {(record.collection, record.index) for record in quarantined}
    valid_records = {
        name: [
            record
            for index, record in enumerate(payload.get(name, []))
            if (name, index) not in rejected
        ]
        for name in FULL_BACKUP_COLLECTIONS
    }

    workspace = manifest.get("workspace")
    if not isinstance(workspace, dict):
        workspace = {}
    source_workspace_id = manifest.get("workspaceId")
    if not isinstance(source_workspace_id, str):
        source_workspace_id = workspace.get("id") if isinstance(workspace.get("id"), str) else None
    source_workspace_name = (
        workspace.get("name") if isinstance(workspace.get("name"), str) else None
    )
    source_workspace_slug = (
        workspace.get("slug") if isinstance(workspace.get("slug"), str) else None
    )

    return PreparedSource(
        payload=payload,
        envelope=envelope,
        valid_records=valid_records,
        quarantined=quarantined,
        rejected=rejected,
        source_checksum=source_checksum,
        collection_checksums=collection_checksums,
        record_counts=record_counts,
        source_workspace_id=source_workspace_id,
        source_workspace_name=source_workspace_name,
        source_workspace_slug=source_workspace_slug,
        manifest_id=manifest.get("id") if isinstance(manifest.get("id"), str) else None,
    )


def prepare_backup(path: Path | str) -> PreparedSource:
    """Read and verify a backup file."""
    return prepare_source(load_backup(path))


__all__ = [
    "EtlSourceError",
    "PreparedSource",
    "load_backup",
    "prepare_backup",
    "prepare_source",
]
