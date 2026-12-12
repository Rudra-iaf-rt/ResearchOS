"""Reconciliation for the WP-10 ETL dry-run.

Reconciliation answers five questions with measured evidence rather than
assertions:

1. Did every source id either reach a target row or get quarantined with a
   reason?
2. Does every target collection have the expected row count?
3. Are the rows that were read back identical to the rows the transformer
   planned to write?
4. Does every foreign key and every rewritten nested reference point at a row
   that exists in the staging workspace?
5. Are all rows tenant-scoped and free of duplicate ids?

Source checksums are verified by :mod:`app.etl.source` with JavaScript
semantics. Target checksums are computed from the rows read back out of
PostgreSQL and recorded in the signed report.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.data.envelope import payload_checksum
from app.data.registry import serialize_row
from app.etl.spec import ARTIFACT_COLLECTIONS, MAPPINGS
from app.etl.transform import EtlContext


def _normal(value: Any) -> Any:
    """Normalize a planned value the same way ``serialize_row`` normalizes a DB row."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _normal(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_normal(item) for item in value]
    return str(value)


def _chunks(values: list[UUID], size: int = 500) -> list[list[UUID]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def read_rows(session: Session, model: Any, ids: list[UUID]) -> list[Any]:
    """Read target rows by id in bounded batches."""
    rows: list[Any] = []
    for chunk in _chunks(ids):
        statement = select(model).where(model.id.in_(chunk))
        rows.extend(session.execute(statement).scalars())
    return rows


def checksum_rows(rows: list[Any]) -> str:
    """Return a deterministic checksum of serialized rows ordered by id."""
    serialized = [serialize_row(row) for row in rows]
    serialized.sort(key=lambda row: str(row["id"]))
    return payload_checksum(serialized)


def compare_rows(planned: list[dict[str, Any]], actual: list[Any]) -> list[dict[str, Any]]:
    """Return field-level differences between planned and persisted rows."""
    actual_by_id = {str(row.id): serialize_row(row) for row in actual}
    mismatches: list[dict[str, Any]] = []
    for row in planned:
        row_id = str(row["id"])
        stored = actual_by_id.get(row_id)
        if stored is None:
            mismatches.append(
                {
                    "id": row_id,
                    "field": "<row>",
                    "expected": "present",
                    "actual": "missing",
                }
            )
            continue
        for key, value in row.items():
            expected = _normal(value)
            received = stored.get(key)
            if expected != received:
                mismatches.append(
                    {
                        "id": row_id,
                        "field": key,
                        "expected": expected,
                        "actual": received,
                    }
                )
    return mismatches


@dataclass(slots=True)
class TargetPlan:
    """Everything the loader allocated before writing."""

    ids_by_collection: dict[str, list[UUID]] = field(default_factory=dict)
    id_map_counts: dict[str, int] = field(default_factory=dict)
    planned_rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    nested_rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    target_models: dict[str, Any] = field(default_factory=dict)
    user_ids: list[UUID] = field(default_factory=list)
    member_user_ids: dict[str, UUID] = field(default_factory=dict)
    allocated: dict[tuple[str, str], UUID] = field(default_factory=dict)
    operator_id: UUID | None = None
    users_reused: int = 0


@dataclass(slots=True)
class Reconciliation:
    collections: dict[str, dict[str, Any]]
    checks: dict[str, bool]
    failures: list[str]
    field_mismatches: list[dict[str, Any]]
    nested: dict[str, Any]
    identity: dict[str, Any]
    target_checksums: dict[str, str]

    @property
    def passed(self) -> bool:
        return all(self.checks.values()) and not self.failures


def _target_rows(session: Session, plan: TargetPlan, name: str) -> list[Any]:
    model = plan.target_models[name]
    return read_rows(session, model, plan.ids_by_collection.get(name, []))


def _count_rows(session: Session, model: Any, ids: list[UUID]) -> int:
    total = 0
    for chunk in _chunks(ids):
        total += int(
            session.execute(
                select(func.count()).select_from(model).where(model.id.in_(chunk))
            ).scalar_one()
        )
    return total


def _reference_failures(
    *,
    name: str,
    planned_rows: list[dict[str, Any]],
    actual_rows: list[Any],
    id_sets: dict[str, set[str]],
) -> list[str]:
    """Check mapped foreign-key columns and non-FK artifact pointers."""
    failures: list[str] = []
    mapping = next(mapping for mapping in MAPPINGS if mapping.source == name)
    actual_by_id = {str(row.id): row for row in actual_rows}
    for row in planned_rows:
        row_id = str(row["id"])
        stored = actual_by_id.get(row_id)
        if stored is None:
            failures.append(f"{name}:{row_id} is missing after insert")
            continue
        for column, (_, collection) in mapping.references.items():
            value = getattr(stored, column, None)
            if value is None:
                continue
            target = id_sets.get(collection, set())
            if str(value) not in target:
                failures.append(f"{name}:{row_id}.{column} -> {collection}:{value} is dangling")
        for column in mapping.people:
            value = getattr(stored, column, None)
            if value is not None and str(value) not in id_sets.get("users", set()):
                failures.append(f"{name}:{row_id}.{column} -> users:{value} is dangling")
        for column in ("created_by", "updated_by", "deleted_by"):
            value = getattr(stored, column, None)
            if value is not None and str(value) not in id_sets.get("users", set()):
                failures.append(f"{name}:{row_id}.{column} -> users:{value} is dangling")
        if mapping.self_reference:
            value = getattr(stored, mapping.self_reference, None)
            if value is not None and str(value) not in id_sets.get(name, set()):
                failures.append(
                    f"{name}:{row_id}.{mapping.self_reference} -> {name}:{value} is dangling"
                )

        artifact_type = getattr(stored, "artifact_type", None)
        if name == "trash":
            # The trash pointer is intentionally not a foreign key; the
            # serialized snapshot is what restore uses.
            continue
        artifact_id = getattr(stored, "artifact_id", None)
        if artifact_type and artifact_id is not None:
            artifact_collection = ARTIFACT_COLLECTIONS.get(str(artifact_type))
            if artifact_collection == "documents":
                if str(artifact_id) not in id_sets.get("documents", set()):
                    failures.append(
                        f"{name}:{row_id}.artifact_id -> documents:{artifact_id} is dangling"
                    )
            elif artifact_collection is not None and str(artifact_id) not in id_sets.get(
                artifact_collection, set()
            ):
                failures.append(
                    f"{name}:{row_id}.artifact_id -> "
                    f"{artifact_collection}:{artifact_id} is dangling"
                )
    return failures


def reconcile(
    session: Session,
    *,
    ctx: EtlContext,
    plan: TargetPlan,
    source_counts: dict[str, int],
    valid_counts: dict[str, int],
    quarantine_counts: dict[str, int],
    excluded: dict[str, str],
    source_checksum: str,
    collection_checksums: dict[str, str],
    source_checksum_verified: bool,
) -> Reconciliation:
    """Measure the loaded staging workspace against the prepared plan."""
    fields: list[dict[str, Any]] = []
    collections: dict[str, dict[str, Any]] = {}
    target_checksums: dict[str, str] = {}
    checks: dict[str, bool] = {}
    failures: list[str] = []

    actual_rows: dict[str, list[Any]] = {}
    id_sets: dict[str, set[str]] = {
        name: {str(value) for value in values} for name, values in plan.ids_by_collection.items()
    }
    for name in plan.target_models:
        if name == "documents":
            continue
        actual_rows[name] = _target_rows(session, plan, name)
        id_sets[name] = {str(row.id) for row in actual_rows[name]}
    if plan.operator_id is not None:
        id_sets.setdefault("users", set()).add(str(plan.operator_id))

    # Top-level collections, including excluded ones which have no target.
    for mapping in MAPPINGS:
        name = mapping.source
        source_count = source_counts.get(name, 0)
        valid_count = valid_counts.get(name, 0)
        quarantined = quarantine_counts.get(name, 0)
        ids = plan.ids_by_collection.get(name, [])
        target_rows = actual_rows.get(name, [])
        target_count = len(target_rows)
        expected_checksum = collection_checksums.get(name)

        mismatches = compare_rows(plan.planned_rows.get(name, []), target_rows)
        fields.extend({"collection": name, **mismatch} for mismatch in mismatches)
        if target_rows:
            target_checksums[name] = checksum_rows(target_rows)

        accounted = valid_count + quarantined == source_count
        ids_complete = valid_count == len(ids) == plan.id_map_counts.get(name, 0) == target_count
        collections[name] = {
            "target": mapping.target,
            "sourceCount": source_count,
            "acceptedCount": valid_count,
            "quarantinedCount": quarantined,
            "allocatedCount": len(ids),
            "idMapCount": plan.id_map_counts.get(name, 0),
            "targetCount": target_count,
            "sourceChecksum": expected_checksum,
            "sourceChecksumVerified": source_checksum_verified and expected_checksum is not None,
            "targetChecksum": target_checksums.get(name),
            "fieldMismatchCount": len(mismatches),
            "status": "loaded" if target_count == valid_count and ids_complete else "mismatch",
        }
        if not accounted:
            failures.append(
                f"{name}: {source_count} source records != {valid_count} accepted + "
                f"{quarantined} quarantined"
            )
        if not ids_complete:
            failures.append(
                f"{name}: accepted {valid_count}, allocated {len(ids)}, id_map "
                f"{plan.id_map_counts.get(name, 0)}, target {target_count}"
            )
        if mismatches:
            failures.append(f"{name}: {len(mismatches)} persisted field mismatches")

    for name, reason in excluded.items():
        collections[name] = {
            "target": None,
            "sourceCount": source_counts.get(name, 0),
            "acceptedCount": 0,
            "quarantinedCount": 0,
            "allocatedCount": 0,
            "idMapCount": 0,
            "targetCount": 0,
            "status": "excluded",
            "reason": reason,
        }

    # Nested rows created by the loader rather than a top-level collection.
    nested: dict[str, Any] = {}
    for name in ("projectMembers", "notebookEntries", "documents"):
        ids = plan.ids_by_collection.get(name, [])
        target_count = 0 if name == "documents" else len(actual_rows.get(name, []))
        nested[name] = {
            "expectedCount": len(plan.nested_rows.get(name, [])),
            "allocatedCount": len(ids),
            "idMapCount": plan.id_map_counts.get(name, 0),
            "targetCount": target_count,
            "targetChecksum": checksum_rows(actual_rows.get(name, []))
            if name != "documents" and actual_rows.get(name)
            else None,
        }
        if name != "documents":
            mismatches = compare_rows(plan.nested_rows.get(name, []), actual_rows.get(name, []))
            fields.extend({"collection": name, **mismatch} for mismatch in mismatches)
            if mismatches:
                failures.append(f"{name}: {len(mismatches)} persisted field mismatches")
            if not (
                len(plan.nested_rows.get(name, []))
                == len(ids)
                == plan.id_map_counts.get(name, 0)
                == target_count
            ):
                failures.append(f"{name}: nested counts do not reconcile")
            if any(
                str(row.workspace_id) != str(ctx.workspace_id) for row in actual_rows.get(name, [])
            ):
                failures.append(f"{name}: row outside the staging workspace")
        else:
            if len(ids) != plan.id_map_counts.get(name, 0):
                failures.append("documents: alias counts do not reconcile")

    # Foreign keys and nested artifact references.
    dangling: list[str] = []
    for mapping in MAPPINGS:
        name = mapping.source
        dangling.extend(
            _reference_failures(
                name=name,
                planned_rows=plan.planned_rows.get(name, []),
                actual_rows=actual_rows.get(name, []),
                id_sets=id_sets,
            )
        )
    failures.extend(dangling)
    missing_nested = [
        reference
        for reference in ctx.nested_refs
        if reference["targetId"] not in id_sets.get(reference["collection"], set())
    ]
    for reference in missing_nested:
        failures.append(
            f"nested reference {reference['context']} -> "
            f"{reference['collection']}:{reference['targetId']} is dangling"
        )
    unresolved_nested = [
        reference for reference in ctx.nested_unresolved if reference["collection"] != "trash"
    ]

    # Tenant and duplicate checks.
    cross_tenant: list[str] = []
    for mapping in MAPPINGS:
        for row in actual_rows.get(mapping.source, []):
            workspace_id = getattr(row, "workspace_id", None)
            if mapping.source == "templates" and bool(getattr(row, "is_system", False)):
                if workspace_id is not None:
                    cross_tenant.append(f"templates:{row.id} system template has a workspace")
                continue
            if str(workspace_id) != str(ctx.workspace_id):
                cross_tenant.append(f"{mapping.source}:{row.id} has workspace {workspace_id}")
    failures.extend(cross_tenant)

    all_ids = [str(value) for values in plan.ids_by_collection.values() for value in values]
    duplicates = [key for key, count in Counter(all_ids).items() if count > 1]

    identity = {
        "sourceMemberCount": len(plan.member_user_ids),
        "sourceUserIds": len(plan.member_user_ids),
        "mappedUserIds": len({str(value) for value in plan.user_ids}),
        "idMapCount": plan.id_map_counts.get("users", 0),
        "targetCount": len(actual_rows.get("users", [])),
        "usersReused": plan.users_reused,
        "personSnapshots": dict(ctx.people.stats),
        "aliases": [
            {"legacyId": legacy_id, "userId": str(user_id)}
            for legacy_id, user_id in sorted(ctx.people.by_legacy_id.items())
            if legacy_id not in plan.member_user_ids
        ],
        "unresolvedSnapshots": list(ctx.people.unresolved),
    }

    checks.update(
        {
            "sourceChecksumVerified": source_checksum_verified,
            "sourceIdsAccountedFor": all(
                valid_counts.get(mapping.source, 0) + quarantine_counts.get(mapping.source, 0)
                == source_counts.get(mapping.source, 0)
                for mapping in MAPPINGS
            ),
            "countsMatch": all(
                entry["targetCount"] == entry["acceptedCount"]
                for name, entry in collections.items()
                if entry["status"] != "excluded"
            )
            and all(
                entry["expectedCount"] == entry["targetCount"]
                for name, entry in nested.items()
                if name != "documents"
            ),
            "idsComplete": all(
                collections[mapping.source]["acceptedCount"]
                == collections[mapping.source]["allocatedCount"]
                == collections[mapping.source]["idMapCount"]
                == collections[mapping.source]["targetCount"]
                for mapping in MAPPINGS
            ),
            "noFieldMismatches": not fields,
            "noDanglingForeignKeys": not dangling,
            "nestedReferencesResolved": not missing_nested and not unresolved_nested,
            "noCrossTenantRows": not cross_tenant,
            "noDuplicateIds": not duplicates,
            "personSnapshotsPreserved": not ctx.people.unresolved
            and not any(field["field"].endswith("_person") for field in fields),
            "unknownFieldsAbsent": not ctx.unknown_fields,
        }
    )
    checks["checksumsReconciled"] = (
        checks["sourceChecksumVerified"]
        and checks["noFieldMismatches"]
        and all(
            entry["targetChecksum"] is not None
            for entry in collections.values()
            if entry["status"] == "loaded" and entry["targetCount"] > 0
        )
    )

    return Reconciliation(
        collections=collections,
        checks=checks,
        failures=failures,
        field_mismatches=fields,
        nested=nested,
        identity=identity,
        target_checksums=target_checksums,
    )


__all__ = [
    "Reconciliation",
    "TargetPlan",
    "checksum_rows",
    "compare_rows",
    "read_rows",
    "reconcile",
]
