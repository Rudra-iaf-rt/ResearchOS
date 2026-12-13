"""Record transformation for the v8 to PostgreSQL ETL dry-run.

The transformer is deliberately explicit about source fields. A missing value
that has a server default is left out of the insert; a missing value in a
required foreign key quarantines the source record instead of producing a
dangling row. Embedded person snapshots are copied unchanged, while their live
foreign keys are resolved through the people directory.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from app.data.registry import column_types
from app.etl.spec import (
    ARTIFACT_COLLECTIONS,
    MAPPINGS,
    TRASH_ARTIFACT_COLLECTIONS,
    CollectionMapping,
)


class Quarantined(Exception):
    """A source record cannot be migrated without inventing a relationship."""


@dataclass(frozen=True, slots=True)
class QuarantineRecord:
    collection: str
    legacy_id: str
    reason: str
    index: int = -1
    severity: str = "error"

    def as_dict(self) -> dict[str, object]:
        return {
            "collection": self.collection,
            "legacyId": self.legacy_id,
            "index": self.index,
            "reason": self.reason,
            "severity": self.severity,
        }


@dataclass(slots=True)
class PersonDirectory:
    """Resolve a source Person snapshot to a server users.id when possible."""

    by_legacy_id: dict[str, UUID] = field(default_factory=dict)
    by_identity: dict[tuple[str, str], UUID | None] = field(default_factory=dict)
    stats: Counter[str] = field(default_factory=Counter)
    unresolved: list[dict[str, str]] = field(default_factory=list)

    @staticmethod
    def identity(person: dict[str, Any]) -> tuple[str, str] | None:
        name = str(person.get("name") or "").strip().casefold()
        initials = str(person.get("initials") or "").strip().upper()
        if not name or not initials:
            return None
        return (name, initials)

    def add_user(self, legacy_id: str, user_id: UUID, name: str, initials: str) -> None:
        self.by_legacy_id[legacy_id] = user_id
        key = (name.strip().casefold(), initials.strip().upper())
        if not key[0] or not key[1]:
            return
        existing = self.by_identity.get(key)
        if existing is None and key in self.by_identity:
            # Two users share a name and initials; identity matching is unsafe.
            return
        if existing is not None and existing != user_id:
            self.by_identity[key] = None
            return
        self.by_identity[key] = user_id

    def resolve(self, person: dict[str, Any] | None) -> UUID | None:
        if not isinstance(person, dict):
            return None
        self.stats["snapshots"] += 1
        legacy_id = str(person.get("id") or "")
        if legacy_id and legacy_id in self.by_legacy_id:
            self.stats["resolvedById"] += 1
            return self.by_legacy_id[legacy_id]
        key = self.identity(person)
        if key is not None and key in self.by_identity:
            user_id = self.by_identity[key]
            if user_id is not None:
                self.stats["resolvedByIdentity"] += 1
                if legacy_id:
                    self.by_legacy_id[legacy_id] = user_id
                return user_id
        self.stats["unresolved"] += 1
        self.unresolved.append(
            {
                "legacyId": legacy_id,
                "name": str(person.get("name") or ""),
                "initials": str(person.get("initials") or ""),
            }
        )
        return None


@dataclass(slots=True)
class EtlContext:
    workspace_id: UUID
    operator_id: UUID
    now: datetime
    ids: dict[tuple[str, str], UUID] = field(default_factory=dict)
    people: PersonDirectory = field(default_factory=PersonDirectory)
    nested_counts: Counter[str] = field(default_factory=Counter)
    nested_unresolved: list[dict[str, str]] = field(default_factory=list)
    nested_refs: list[dict[str, str]] = field(default_factory=list)
    field_mismatches: list[dict[str, str]] = field(default_factory=list)
    unknown_fields: Counter[str] = field(default_factory=Counter)
    audit_actor_fallbacks: int = 0
    regenerated_share_tokens: int = 0
    workspace_remapped: int = 0

    def id_for(self, collection: str, legacy_id: str) -> UUID:
        try:
            return self.ids[(collection, legacy_id)]
        except KeyError as exc:
            raise Quarantined(f'no id_map entry for {collection} record "{legacy_id}"') from exc

    def has_id(self, collection: str, legacy_id: str) -> bool:
        return (collection, legacy_id) in self.ids

    def user_for(self, legacy_id: Any) -> UUID | None:
        if not legacy_id:
            return None
        return self.people.by_legacy_id.get(str(legacy_id))

    def audit_user(self, legacy_id: Any) -> UUID:
        resolved = self.user_for(legacy_id)
        if resolved is not None:
            return resolved
        self.audit_actor_fallbacks += 1
        return self.operator_id

    def note_nested(self, name: str, amount: int = 1) -> None:
        self.nested_counts[name] += amount

    def note_unresolved(
        self, *, collection: str, legacy_id: str, target: str, context: str
    ) -> None:
        self.nested_unresolved.append(
            {
                "collection": collection,
                "legacyId": legacy_id,
                "target": target,
                "context": context,
            }
        )

    def note_resolved(self, *, collection: str, target_id: UUID, context: str) -> None:
        self.nested_refs.append(
            {
                "collection": collection,
                "targetId": str(target_id),
                "context": context,
            }
        )


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        result = value
    else:
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise Quarantined(f"invalid timestamp {value!r}") from exc
    if result is not None and result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    return result


def _coerce_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise Quarantined(f"invalid date {value!r}") from exc


def coerce_column(column: Any, value: Any) -> Any:
    """Coerce a JSON value to the column's Python type."""
    if value is None:
        return None
    column_type = column.type
    if isinstance(column_type, PGUUID):
        try:
            return UUID(str(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise Quarantined(f"invalid UUID {value!r}") from exc
    if isinstance(column_type, JSONB):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise Quarantined("invalid JSON value") from exc
        return value
    if isinstance(column_type, ARRAY):
        if isinstance(value, tuple):
            return list(value)
        return value
    if isinstance(column_type, DateTime):
        return _coerce_datetime(value)
    if type(column_type).__name__ == "Date":
        return _coerce_date(value)
    if type(column_type).__name__ == "Boolean":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if type(column_type).__name__ in {"Integer", "BigInteger", "SmallInteger"}:
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise Quarantined(f"expected an integer, got {value!r}") from exc
    if type(column_type).__name__ in {"Float", "Numeric", "DECIMAL"}:
        return Decimal(str(value)) if isinstance(value, str) else value
    if isinstance(value, (dict, list)):
        return value
    return str(value)


def _source_camel(target: str) -> str:
    head, *rest = target.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def rewrite_artifact_ref(ctx: EtlContext, ref: Any, *, context: str) -> Any:
    """Rewrite ``{type, id, ...}`` artifact references to server ids."""
    if not isinstance(ref, dict):
        return ref
    rewritten = dict(ref)
    artifact_type = str(ref.get("type") or "")
    legacy_id = ref.get("id")
    if artifact_type and legacy_id is not None:
        collection = ARTIFACT_COLLECTIONS.get(artifact_type)
        if collection is None:
            ctx.note_unresolved(
                collection=str(legacy_id),
                legacy_id=str(legacy_id),
                target="unknown-artifact-type",
                context=context,
            )
        else:
            ctx.note_nested(f"artifactRefs:{collection}")
            if ctx.has_id(collection, str(legacy_id)):
                target_id = ctx.id_for(collection, str(legacy_id))
                rewritten["id"] = str(target_id)
                ctx.note_resolved(collection=collection, target_id=target_id, context=context)
            else:
                ctx.note_unresolved(
                    collection=collection,
                    legacy_id=str(legacy_id),
                    target=collection,
                    context=context,
                )
    return rewritten


def rewrite_artifact_refs(ctx: EtlContext, refs: Any, *, context: str) -> Any:
    if not isinstance(refs, list):
        return refs
    return [rewrite_artifact_ref(ctx, item, context=context) for item in refs]


def rewrite_metadata(ctx: EtlContext, metadata: Any) -> Any:
    if not isinstance(metadata, dict):
        return metadata
    rewritten = dict(metadata)
    project_id = metadata.get("projectId")
    if project_id is not None:
        if ctx.has_id("projects", str(project_id)):
            target_id = ctx.id_for("projects", str(project_id))
            rewritten["projectId"] = str(target_id)
            ctx.note_resolved(
                collection="projects", target_id=target_id, context="metadata.projectId"
            )
        else:
            ctx.note_unresolved(
                collection="graphNodes",
                legacy_id=str(project_id),
                target="projects",
                context="metadata.projectId",
            )
    artifact_type = str(metadata.get("artifactType") or "")
    artifact_id = metadata.get("artifactId")
    if artifact_type and artifact_id is not None:
        collection = ARTIFACT_COLLECTIONS.get(artifact_type)
        if collection and ctx.has_id(collection, str(artifact_id)):
            target_id = ctx.id_for(collection, str(artifact_id))
            rewritten["artifactId"] = str(target_id)
            ctx.note_resolved(
                collection=collection,
                target_id=target_id,
                context="metadata.artifactId",
            )
        elif collection:
            ctx.note_unresolved(
                collection="graphNodes",
                legacy_id=str(artifact_id),
                target=collection,
                context="metadata.artifactId",
            )
    return rewritten


def rewrite_snapshot_manifest(ctx: EtlContext, manifest: Any) -> Any:
    if not isinstance(manifest, list):
        return manifest
    result: list[Any] = []
    for entry in manifest:
        if not isinstance(entry, dict):
            result.append(entry)
            continue
        rewritten = dict(entry)
        artifact_type = str(entry.get("artifactType") or "")
        artifact_id = entry.get("artifactId")
        collection = ARTIFACT_COLLECTIONS.get(artifact_type)
        if collection and artifact_id is not None:
            if ctx.has_id(collection, str(artifact_id)):
                target_id = ctx.id_for(collection, str(artifact_id))
                rewritten["artifactId"] = str(target_id)
                ctx.note_resolved(
                    collection=collection,
                    target_id=target_id,
                    context="manifest.artifactId",
                )
            else:
                ctx.note_unresolved(
                    collection="snapshots",
                    legacy_id=str(artifact_id),
                    target=collection,
                    context="manifest.artifactId",
                )
        project_id = entry.get("projectId")
        if project_id is not None:
            if ctx.has_id("projects", str(project_id)):
                target_id = ctx.id_for("projects", str(project_id))
                rewritten["projectId"] = str(target_id)
                ctx.note_resolved(
                    collection="projects",
                    target_id=target_id,
                    context="manifest.projectId",
                )
            else:
                ctx.note_unresolved(
                    collection="snapshots",
                    legacy_id=str(project_id),
                    target="projects",
                    context="manifest.projectId",
                )
        result.append(rewritten)
    return result


def rewrite_anchor(ctx: EtlContext, anchor: Any) -> Any:
    if not isinstance(anchor, dict):
        return anchor
    rewritten = dict(anchor)
    entry_id = anchor.get("entryId")
    if entry_id is not None:
        if ctx.has_id("notebookEntries", str(entry_id)):
            target_id = ctx.id_for("notebookEntries", str(entry_id))
            rewritten["entryId"] = str(target_id)
            ctx.note_resolved(
                collection="notebookEntries",
                target_id=target_id,
                context="anchor.entryId",
            )
        else:
            ctx.note_unresolved(
                collection="comments",
                legacy_id=str(entry_id),
                target="notebookEntries",
                context="anchor.entryId",
            )
    return rewritten


def _artifact_id(
    ctx: EtlContext,
    *,
    mapping: CollectionMapping,
    record: dict[str, Any],
    artifact_type: str,
    artifact_id: Any,
) -> UUID:
    collection = ARTIFACT_COLLECTIONS.get(artifact_type)
    if collection is None:
        raise Quarantined(f"unknown artifact type {artifact_type!r}")
    if artifact_id is None:
        raise Quarantined("missing artifact id")
    legacy = str(artifact_id)
    if collection == "documents":
        return ctx.id_for("documents", legacy)
    if not ctx.has_id(collection, legacy):
        raise Quarantined(f'{mapping.source} references missing {collection} record "{legacy}"')
    return ctx.id_for(collection, legacy)


def _trash_artifact_id(ctx: EtlContext, record: dict[str, Any]) -> UUID:
    artifact_type = str(record.get("artifactType") or "")
    collection = TRASH_ARTIFACT_COLLECTIONS.get(artifact_type)
    legacy = record.get("artifactId")
    if collection and legacy is not None and ctx.has_id(collection, str(legacy)):
        return ctx.id_for(collection, str(legacy))
    # Trash only needs a stable pointer for the serialized snapshot. It is not a
    # foreign key, and the artifact may have been removed before the export.
    from uuid import NAMESPACE_URL, uuid5

    ctx.note_unresolved(
        collection="trash",
        legacy_id=str(legacy or ""),
        target=collection or artifact_type,
        context="artifact_id",
    )
    return uuid5(NAMESPACE_URL, f"researchos:trash:{artifact_type}:{legacy}")


def build_row(
    ctx: EtlContext, mapping: CollectionMapping, record: dict[str, Any]
) -> dict[str, Any]:
    """Build one database row using database column names."""
    legacy_id = str(record.get("id") or "")
    if not legacy_id:
        raise Quarantined("missing source id")
    columns = column_types(mapping.model)
    row: dict[str, Any] = {
        "id": ctx.id_for(mapping.source, legacy_id),
        "workspace_id": ctx.workspace_id,
        "version": 1,
        "deleted_at": None,
        "deleted_by": None,
    }
    if mapping.source == "templates" and bool(record.get("system")):
        row["workspace_id"] = None

    for target, source in mapping.direct.items():
        if source not in record:
            continue
        value = record.get(source)
        if value is None:
            continue
        if target not in columns:
            raise AssertionError(f"{mapping.source}.{target} is not a database column")
        row[target] = coerce_column(columns[target], value)

    for target, (source, collection) in mapping.references.items():
        value = record.get(source)
        if value is None:
            if target in mapping.required_references:
                raise Quarantined(f'missing required {target} reference "{source}"')
            row[target] = None
            continue
        legacy = str(value)
        if collection == "users":
            resolved = ctx.user_for(legacy)
            if resolved is None and target in mapping.required_references:
                raise Quarantined(f'missing user record "{legacy}"')
            row[target] = resolved
        elif ctx.has_id(collection, legacy):
            row[target] = ctx.id_for(collection, legacy)
        elif target in mapping.required_references:
            raise Quarantined(f'{mapping.source} references missing {collection} record "{legacy}"')
        else:
            row[target] = None

    for target, (source, snapshot_column) in mapping.people.items():
        person = record.get(source)
        if isinstance(person, dict):
            row[snapshot_column] = person
            row[target] = ctx.people.resolve(person)
        else:
            row[snapshot_column] = None
            row[target] = None

    if mapping.self_reference:
        source = _source_camel(mapping.self_reference)
        value = record.get(source)
        if value is None:
            row[mapping.self_reference] = None
        elif ctx.has_id(mapping.source, str(value)):
            row[mapping.self_reference] = ctx.id_for(mapping.source, str(value))
        else:
            # Optional self-links are cleared rather than creating a dangling FK.
            row[mapping.self_reference] = None
            ctx.note_unresolved(
                collection=mapping.source,
                legacy_id=legacy_id,
                target=mapping.source,
                context=source,
            )

    # Special collection transforms.
    if mapping.source in {"experiments", "experimentRuns"} and "artifactRefs" in record:
        row["artifact_refs"] = rewrite_artifact_refs(
            ctx, record.get("artifactRefs"), context=f"{mapping.source}.artifactRefs"
        )
    if mapping.source == "decisions" and "artifacts" in record:
        row["artifacts"] = rewrite_artifact_refs(
            ctx, record.get("artifacts"), context="decisions.artifacts"
        )
    if mapping.source == "snapshots" and "manifest" in record:
        row["manifest"] = rewrite_snapshot_manifest(ctx, record.get("manifest"))
    if mapping.source == "graphNodes" and "metadata" in record:
        row["metadata"] = rewrite_metadata(ctx, record.get("metadata"))
    if mapping.source == "evidence":
        row["artifact"] = rewrite_artifact_ref(
            ctx, record.get("artifact"), context="evidence.artifact"
        )
    if mapping.source in {"activity", "researchLog"}:
        row["artifact"] = rewrite_artifact_ref(
            ctx, record.get("artifact"), context=f"{mapping.source}.artifact"
        )
    if mapping.source == "versions":
        artifact_type = str(record.get("artifactType") or "")
        row["artifact_id"] = _artifact_id(
            ctx,
            mapping=mapping,
            record=record,
            artifact_type=artifact_type,
            artifact_id=record.get("artifactId"),
        )
    if mapping.source == "comments":
        row["artifact_id"] = _artifact_id(
            ctx,
            mapping=mapping,
            record=record,
            artifact_type=str(record.get("artifactType") or ""),
            artifact_id=record.get("artifactId"),
        )
        row["anchor"] = rewrite_anchor(ctx, record.get("anchor"))
    if mapping.source in {"reviews", "shares", "shareInvitations"}:
        row["artifact_id"] = _artifact_id(
            ctx,
            mapping=mapping,
            record=record,
            artifact_type=str(record.get("artifactType") or ""),
            artifact_id=record.get("artifactId"),
        )
    if mapping.source == "shareLinks":
        row["artifact_id"] = _artifact_id(
            ctx,
            mapping=mapping,
            record=record,
            artifact_type=str(record.get("artifactType") or ""),
            artifact_id=record.get("artifactId"),
        )
        import hashlib
        import secrets

        row["token_hash"] = hashlib.sha256(
            str(record.get("token") or secrets.token_hex(24)).encode("utf-8")
        ).hexdigest()
        if not record.get("token"):
            ctx.regenerated_share_tokens += 1
    if mapping.source == "shares":
        # Prefer the explicit personId alias when the snapshot has no id.
        person = record.get("person")
        if not isinstance(person, dict) and record.get("personId"):
            row["person_id"] = ctx.user_for(record.get("personId"))
    if mapping.source == "trash":
        row["artifact_id"] = _trash_artifact_id(ctx, record)
        deleted_by = record.get("deletedBy")
        if isinstance(deleted_by, dict):
            row["deleted_by_person"] = deleted_by
        else:
            row["deleted_by_person"] = None
    if mapping.source == "notifications":
        row["user_id"] = None

    # Audit columns. The source uses camelCase createdBy/updatedBy and may omit
    # timestamps on older workspace records.
    created_source = record.get(mapping.created_source)
    if created_source is None and mapping.updated_source:
        created_source = record.get(mapping.updated_source)
    created_at = _coerce_datetime(created_source) or ctx.now
    updated_value = record.get(mapping.updated_source)
    updated_at = _coerce_datetime(updated_value) or created_at
    if "created_at" in columns:
        row["created_at"] = created_at
    if "updated_at" in columns:
        row["updated_at"] = updated_at
    if "created_by" in columns:
        row["created_by"] = ctx.audit_user(record.get("createdBy"))
    if "updated_by" in columns:
        row["updated_by"] = ctx.audit_user(record.get("updatedBy") or record.get("createdBy"))

    # Trash.deletedAt describes the trash entry, not a deleted trash row.
    if mapping.source != "trash" and record.get("deletedAt") is not None:
        row["deleted_at"] = coerce_column(columns["deleted_at"], record["deletedAt"])
        if isinstance(record.get("deletedBy"), str):
            row["deleted_by"] = ctx.audit_user(record["deletedBy"])

    # Surface source keys that no rule consumed. Unknown fields are a signal
    # that the frontend schema grew and the ETL needs an explicit decision.
    consumed = set(mapping.direct.values())
    consumed.update(source for source, _ in mapping.references.values())
    consumed.update(source for source, _ in mapping.people.values())
    consumed.update(mapping.extra_consumed)
    consumed.update(
        {
            "id",
            "workspaceId",
            "createdAt",
            "updatedAt",
            "createdBy",
            "updatedBy",
            "deletedAt",
            "deletedBy",
            mapping.created_source,
            mapping.updated_source,
        }
    )
    if mapping.self_reference:
        consumed.add(_source_camel(mapping.self_reference))
    for key in record:
        if key not in consumed:
            ctx.unknown_fields[f"{mapping.source}.{key}"] += 1
    return row


def validate_source(payload: dict[str, list[dict[str, Any]]]) -> list[QuarantineRecord]:
    """Validate relationships before any id is allocated or row is written.

    The check has two passes. The first rejects records without an id or with a
    duplicate id and computes the set of ids that will really be migrated. The
    second pass validates references against that accepted set, so a child does
    not appear valid merely because it points at a parent that was rejected.
    """
    quarantined: list[QuarantineRecord] = []
    rejected: set[tuple[str, int]] = set()

    def reject(
        collection: str,
        legacy_id: str,
        reason: str,
        index: int,
        *,
        severity: str = "error",
    ) -> None:
        revoked = (collection, index)
        if revoked in rejected:
            return
        rejected.add(revoked)
        quarantined.append(
            QuarantineRecord(
                collection=collection,
                legacy_id=legacy_id,
                reason=reason,
                index=index,
                severity=severity,
            )
        )

    # First pass: identity integrity. Repeated ids keep the first record; every
    # later copy is reported and the first copy remains eligible.
    accepted_ids: dict[str, set[str]] = defaultdict(set)
    for mapping in MAPPINGS:
        seen: set[str] = set()
        for index, record in enumerate(payload.get(mapping.source, [])):
            legacy_id = record.get("id")
            if not isinstance(legacy_id, str) or not legacy_id:
                reject(mapping.source, "", "missing source id", index)
                continue
            if legacy_id in seen:
                reject(
                    mapping.source,
                    legacy_id,
                    "duplicate source id within collection",
                    index,
                )
                continue
            seen.add(legacy_id)
            accepted_ids[mapping.source].add(legacy_id)

    member_aliases: set[str] = set()
    member_emails: set[str] = set()
    for index, member in enumerate(payload.get("members", [])):
        if ("members", index) in rejected:
            continue
        legacy_id = member["id"]
        alias = str(member.get("userId") or "").strip()
        email = str(member.get("email") or "").strip().casefold()
        if not alias:
            reject("members", legacy_id, "missing member userId", index)
        elif alias in member_aliases:
            reject("members", legacy_id, "ambiguous member userId", index)
        elif email and email in member_emails:
            reject("members", legacy_id, "ambiguous member email", index)
        member_aliases.add(alias)
        if email:
            member_emails.add(email)

    ids: dict[str, set[str]] = defaultdict(set, accepted_ids)
    ids["users"].update(
        str(record.get("userId"))
        for index, record in enumerate(payload.get("members", []))
        if ("members", index) not in rejected and record.get("userId")
    )
    ids["documents"].update(
        str(record.get("artifactId"))
        for index, record in enumerate(payload.get("versions", []))
        if ("versions", index) not in rejected
        and record.get("artifactType") == "document"
        and record.get("artifactId")
    )
    for notebook_index, notebook in enumerate(payload.get("notebooks", [])):
        if ("notebooks", notebook_index) in rejected:
            continue
        for entry in notebook.get("entries") or []:
            if isinstance(entry, dict) and entry.get("id"):
                ids["notebookEntries"].add(str(entry["id"]))

    def missing_severity(mapping: CollectionMapping) -> str:
        return "warning" if mapping.allow_unresolved_references else "error"

    # Second pass: relationships against the accepted graph.
    for mapping in MAPPINGS:
        for index, record in enumerate(payload.get(mapping.source, [])):
            if (mapping.source, index) in rejected:
                continue
            legacy_id = str(record.get("id") or "")

            for target, (source, collection) in mapping.references.items():
                value = record.get(source)
                if value is None:
                    if target in mapping.required_references:
                        reject(
                            mapping.source,
                            legacy_id,
                            f'missing required {source} reference "{target}"',
                            index,
                        )
                    continue
                if collection == "users":
                    if str(value) not in ids["users"] and target in mapping.required_references:
                        reject(
                            mapping.source,
                            legacy_id,
                            f'user reference "{value}" is not in members',
                            index,
                        )
                elif str(value) not in ids[collection] and target in mapping.required_references:
                    reject(
                        mapping.source,
                        legacy_id,
                        f'{collection} reference "{value}" does not exist',
                        index,
                        severity=missing_severity(mapping),
                    )

            if mapping.source == "versions":
                artifact_type = str(record.get("artifactType") or "")
                artifact_collection = ARTIFACT_COLLECTIONS.get(artifact_type)
                artifact_id = record.get("artifactId")
                if artifact_collection is None:
                    reject(
                        mapping.source,
                        legacy_id,
                        f"unknown artifact type {artifact_type!r}",
                        index,
                    )
                elif (
                    artifact_collection != "documents"
                    and str(artifact_id) not in ids[artifact_collection]
                ):
                    reject(
                        mapping.source,
                        legacy_id,
                        f'{artifact_collection} artifact "{artifact_id}" does not exist',
                        index,
                    )

            if mapping.source in {
                "comments",
                "reviews",
                "shares",
                "shareLinks",
                "shareInvitations",
            }:
                artifact_type = str(record.get("artifactType") or "")
                artifact_collection = ARTIFACT_COLLECTIONS.get(artifact_type)
                artifact_id = record.get("artifactId")
                if artifact_collection is None:
                    reject(
                        mapping.source,
                        legacy_id,
                        f"unknown artifact type {artifact_type!r}",
                        index,
                    )
                elif (
                    artifact_collection != "documents"
                    and str(artifact_id) not in ids[artifact_collection]
                ):
                    reject(
                        mapping.source,
                        legacy_id,
                        f'{artifact_collection} artifact "{artifact_id}" does not exist',
                        index,
                    )

    return quarantined


__all__ = [
    "EtlContext",
    "PersonDirectory",
    "QuarantineRecord",
    "Quarantined",
    "build_row",
    "coerce_column",
    "rewrite_artifact_ref",
    "rewrite_artifact_refs",
    "rewrite_metadata",
    "rewrite_snapshot_manifest",
    "validate_source",
]
