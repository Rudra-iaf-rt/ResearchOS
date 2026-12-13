"""WP-10 v8 backup to PostgreSQL staging loader.

The loader is intentionally not exposed as a public HTTP route. It is invoked by
an operator or test through :func:`run_etl` or :mod:`app.etl.cli`, against a
dedicated staging workspace. Names from the source workspace are never trusted
as tenant identifiers: every row is written under the newly allocated staging
workspace, and every rewritten foreign key is taken from ``id_map``.

A dry-run performs the complete write and verification inside one transaction
and then rolls it back. A committed run leaves the staging workspace in place so
the reconciliation report can be inspected. The source workspace's own id is
recorded only as provenance, never reused as the target tenant.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import delete, insert, or_, select, text, tuple_
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.etl.quarantine import review_quarantine
from app.etl.reconcile import Reconciliation, TargetPlan, reconcile
from app.etl.source import EtlSourceError, PreparedSource
from app.etl.spec import (
    INSERT_ORDER,
    MAPPINGS,
    mapping_for,
)
from app.etl.transform import (
    EtlContext,
    Quarantined,
    build_row,
)
from app.models.common import uuid7
from app.models.identity import IdMap, User, Workspace
from app.models.knowledge import NotebookEntry
from app.models.projects import ProjectMember
from app.models.templates import Template

ETL_OPERATOR_ID = uuid5(NAMESPACE_URL, "researchos:etl-operator")
ETL_OPERATOR_EMAIL = "etl-operator@researchos.local"
WORKSPACE_SETTING = "app.workspace_id"
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


class EtlStateError(RuntimeError):
    """The target database is in a state that prevents this staging run."""


@dataclass(slots=True)
class EtlRunResult:
    mode: str
    committed: bool
    workspace_id: UUID
    workspace_name: str
    workspace_slug: str
    operator_id: UUID
    started_at: datetime
    finished_at: datetime
    report: dict[str, Any]
    prepared: PreparedSource
    plan: TargetPlan
    reconciliation: Reconciliation

    @property
    def passed(self) -> bool:
        return bool(self.report.get("passed"))


def _timestamp(value: Any, fallback: datetime) -> datetime:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        result = value
    else:
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return fallback
    return result if result.tzinfo is not None else result.replace(tzinfo=UTC)


def _slug(value: str | None) -> str:
    normalized = _SLUG_PATTERN.sub("-", (value or "").lower()).strip("-")
    return normalized[:80] or "workspace"


def _ensure_operator(session: Session) -> tuple[User, int]:
    user = session.execute(select(User).where(User.id == ETL_OPERATOR_ID)).scalar_one_or_none()
    reused = 0
    if user is None:
        user = session.execute(
            select(User).where(User.email == ETL_OPERATOR_EMAIL)
        ).scalar_one_or_none()
        if user is not None:
            reused = 1
    if user is None:
        user = User(
            id=ETL_OPERATOR_ID,
            name="ETL Migration Operator",
            email=ETL_OPERATOR_EMAIL,
            initials="EO",
            role="owner",
            institution="ResearchOS",
            field="Data migration",
            bio="",
            timezone="UTC",
            avatar_color="teal",
        )
        session.add(user)
        session.flush()
    return user, reused


def _ensure_member_users(
    session: Session, prepared: PreparedSource, ctx: EtlContext
) -> tuple[dict[str, UUID], int]:
    """Create or reuse one global user per source workspace member."""
    mapping: dict[str, UUID] = {}
    reused = 0
    seen_emails: set[str] = set()
    for record in prepared.valid_records.get("members", []):
        legacy_id = str(record.get("userId") or "")
        if not legacy_id:
            raise EtlSourceError("A member record has no userId.")
        email = str(record.get("email") or "").strip()
        if not email:
            email = f"{legacy_id}@etl.invalid"
        normalized_email = email.casefold()
        if normalized_email in seen_emails:
            raise EtlSourceError(
                f"Two workspace members share the email {email!r}; identity is ambiguous."
            )
        seen_emails.add(normalized_email)

        user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None:
            reused += 1
        else:
            user = User(
                id=uuid7(),
                name=str(record.get("name") or "Unknown member"),
                email=email,
                initials=str(record.get("initials") or "??")[:8],
                role=str(record.get("role") or ""),
                institution="",
                field="",
                bio="",
                timezone="UTC",
                avatar_color=str(record.get("avatarColor") or "teal")[:32],
            )
            session.add(user)
            session.flush()

        mapping[legacy_id] = user.id
        ctx.people.add_user(
            legacy_id,
            user.id,
            str(record.get("name") or ""),
            str(record.get("initials") or ""),
        )
    return mapping, reused


def _allocate_ids(
    prepared: PreparedSource,
    *,
    member_user_ids: dict[str, UUID],
    operator_id: UUID,
    workspace_id: UUID,
) -> TargetPlan:
    plan = TargetPlan()
    plan.member_user_ids = dict(member_user_ids)
    plan.user_ids = list(dict.fromkeys(member_user_ids.values()))
    plan.operator_id = operator_id
    plan.id_map_counts["users"] = len(member_user_ids)
    plan.ids_by_collection["users"] = plan.user_ids

    allocated: dict[tuple[str, str], UUID] = {}

    def allocate(collection: str, legacy_id: str) -> UUID:
        key = (collection, legacy_id)
        if key in allocated:
            return allocated[key]
        # Length-prefix the collection to keep this namespace unambiguous.
        new_id = uuid5(workspace_id, f"{len(collection)}:{collection}{legacy_id}")
        allocated[key] = new_id
        plan.ids_by_collection.setdefault(collection, []).append(new_id)
        plan.id_map_counts[collection] = plan.id_map_counts.get(collection, 0) + 1
        return new_id

    for mapping in MAPPINGS:
        for record in prepared.valid_records.get(mapping.source, []):
            legacy_id = str(record.get("id") or "")
            if not legacy_id:
                raise EtlSourceError(f"{mapping.source} record has no id.")
            allocate(mapping.source, legacy_id)
        plan.target_models[mapping.source] = mapping.model

    plan.target_models["projectMembers"] = ProjectMember
    plan.target_models["notebookEntries"] = NotebookEntry
    plan.target_models["users"] = User

    # Derived notebook entry ids.
    for notebook in prepared.valid_records.get("notebooks", []):
        notebook_id = str(notebook.get("id"))
        for entry in notebook.get("entries") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise EtlSourceError(f"Notebook {notebook_id} has an entry without an id.")
            allocate("notebookEntries", str(entry["id"]))

    # Derived project membership ids.
    for project in prepared.valid_records.get("projects", []):
        project_id = str(project.get("id"))
        for person in project.get("members") or []:
            if not isinstance(person, dict):
                continue
            person_id = str(person.get("id") or person.get("name") or "")
            allocate("projectMembers", f"{project_id}:{person_id}")

    # Document snapshots are versioned but have no standalone table.
    for version in prepared.valid_records.get("versions", []):
        if version.get("artifactType") == "document" and version.get("artifactId"):
            allocate("documents", str(version["artifactId"]))

    plan.ids_by_collection.setdefault("projectMembers", [])
    plan.ids_by_collection.setdefault("notebookEntries", [])
    plan.ids_by_collection.setdefault("documents", [])
    for name in ("projectMembers", "notebookEntries", "documents"):
        plan.id_map_counts.setdefault(name, 0)

    plan.allocated = allocated
    return plan


def _id_map_rows(
    plan: TargetPlan,
    *,
    workspace_id: UUID,
    member_user_ids: dict[str, UUID],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (collection, legacy_id), new_id in plan.allocated.items():
        rows.append(
            {
                "id": uuid7(),
                "workspace_id": workspace_id,
                "collection": collection,
                "legacy_id": legacy_id,
                "new_id": new_id,
            }
        )
    for legacy_id, user_id in member_user_ids.items():
        rows.append(
            {
                "id": uuid7(),
                "workspace_id": workspace_id,
                "collection": "users",
                "legacy_id": legacy_id,
                "new_id": user_id,
            }
        )
    return rows


def _insert(session: Session, model: Any, rows: list[dict[str, Any]]) -> None:
    table: Any = getattr(model, "__table__", model)
    for row in rows:
        session.execute(insert(table), row)


def _topological(rows: list[dict[str, Any]], column: str | None) -> list[dict[str, Any]]:
    if not column:
        return rows
    by_id = {str(row["id"]): row for row in rows}
    ordered: list[dict[str, Any]] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(row_id: str) -> None:
        if row_id in visited:
            return
        if row_id in visiting:
            raise EtlStateError(f"Self-reference cycle detected at {row_id}.")
        visiting.add(row_id)
        row = by_id[row_id]
        parent = row.get(column)
        if parent is not None and str(parent) in by_id:
            visit(str(parent))
        visiting.remove(row_id)
        visited.add(row_id)
        ordered.append(row)

    for row in rows:
        visit(str(row["id"]))
    return ordered


def _build_nested_rows(
    ctx: EtlContext, prepared: PreparedSource, plan: TargetPlan
) -> dict[str, list[dict[str, Any]]]:
    nested: dict[str, list[dict[str, Any]]] = {
        "projectMembers": [],
        "notebookEntries": [],
        "documents": [],
    }

    for project in prepared.valid_records.get("projects", []):
        project_id = ctx.id_for("projects", str(project["id"]))
        created_at = _timestamp(project.get("createdAt"), ctx.now)
        updated_at = _timestamp(project.get("updatedAt"), created_at)
        actor = ctx.audit_user(project.get("createdBy"))
        for person in project.get("members") or []:
            if not isinstance(person, dict):
                continue
            person_id = str(person.get("id") or person.get("name") or "")
            member_id = ctx.id_for("projectMembers", f"{project['id']}:{person_id}")
            nested["projectMembers"].append(
                {
                    "id": member_id,
                    "workspace_id": ctx.workspace_id,
                    "project_id": project_id,
                    "user_id": ctx.people.resolve(person),
                    "person": person,
                    "role": "viewer",
                    "version": 1,
                    "deleted_at": None,
                    "deleted_by": None,
                    "created_at": created_at,
                    "updated_at": updated_at,
                    "created_by": actor,
                    "updated_by": ctx.audit_user(
                        project.get("updatedBy") or project.get("createdBy")
                    ),
                }
            )

    for notebook in prepared.valid_records.get("notebooks", []):
        notebook_id = ctx.id_for("notebooks", str(notebook["id"]))
        notebook_created = _timestamp(notebook.get("createdAt"), ctx.now)
        for position, entry in enumerate(notebook.get("entries") or []):
            if not isinstance(entry, dict):
                continue
            entry_id = ctx.id_for("notebookEntries", str(entry["id"]))
            author = entry.get("author")
            created_at = _timestamp(entry.get("createdAt"), notebook_created)
            updated_at = _timestamp(entry.get("updatedAt"), created_at)
            actor = ctx.audit_user(
                entry.get("createdBy") or notebook.get("createdBy") or notebook.get("author")
            )
            nested["notebookEntries"].append(
                {
                    "id": entry_id,
                    "workspace_id": ctx.workspace_id,
                    "notebook_id": notebook_id,
                    "title": str(entry.get("title") or "Untitled entry"),
                    "content_html": str(entry.get("content") or ""),
                    "position": position,
                    "author_id": ctx.people.resolve(author),
                    "author_person": author if isinstance(author, dict) else None,
                    "entry_created_at": created_at,
                    "entry_updated_at": updated_at,
                    "version": 1,
                    "deleted_at": None,
                    "deleted_by": None,
                    "created_at": created_at,
                    "updated_at": updated_at,
                    "created_by": actor,
                    "updated_by": ctx.audit_user(
                        entry.get("updatedBy")
                        or entry.get("createdBy")
                        or notebook.get("updatedBy")
                        or notebook.get("createdBy")
                    ),
                }
            )

    return nested


def _build_rows(
    ctx: EtlContext, prepared: PreparedSource, plan: TargetPlan
) -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = {}
    for source in INSERT_ORDER:
        mapping = mapping_for(source)
        collection_rows: list[dict[str, Any]] = []
        for record in prepared.valid_records.get(source, []):
            try:
                collection_rows.append(build_row(ctx, mapping, record))
            except Quarantined as exc:
                legacy_id = str(record.get("id") or "")
                raise EtlSourceError(
                    f'{source} record "{legacy_id}" cannot be built: {exc}'
                ) from exc
        rows[source] = collection_rows
    rows.update(_build_nested_rows(ctx, prepared, plan))
    return rows


def _next_slug(prepared: PreparedSource, requested: str | None) -> str:
    base = requested or f"etl-staging-{prepared.source_workspace_slug or 'workspace'}"
    return f"{_slug(base)}-{uuid4().hex[:8]}"


def _precheck_id_map(
    session: Session,
    plan: TargetPlan,
    member_user_ids: dict[str, UUID],
    workspace_id: UUID,
) -> None:
    pairs: list[tuple[str, str]] = list(plan.allocated.keys())
    pairs.extend(("users", legacy_id) for legacy_id in member_user_ids)
    if not pairs:
        return
    for start in range(0, len(pairs), 500):
        chunk = pairs[start : start + 500]
        existing = session.execute(
            select(IdMap.collection, IdMap.legacy_id).where(
                IdMap.workspace_id == workspace_id,
                IdMap.deleted_at.is_(None),
                tuple_(IdMap.collection, IdMap.legacy_id).in_(chunk),
            )
        ).first()
        if existing is not None:
            raise EtlStateError(
                "id_map already contains source ids from a previous staging run in this "
                "workspace. Clean the previous staging workspace before repeating the import."
            )


def run_etl(
    session: Session,
    prepared: PreparedSource,
    settings: Settings,
    *,
    commit: bool = False,
    workspace_name: str | None = None,
    workspace_slug: str | None = None,
    source_file: str | None = None,
    staging_id: UUID | None = None,
) -> EtlRunResult:
    """Load a prepared v8 backup into a fresh staging workspace.

    ``commit=False`` performs the full load and reconciliation, then rolls the
    transaction back. Nothing is left behind except the signed report.
    """
    if prepared.critical_quarantine and commit:
        raise EtlSourceError(
            "The source has structural quarantine errors; refusing to commit. "
            "Run a dry-run and inspect the report first."
        )

    started_at = datetime.now(UTC)
    workspace_id = staging_id or uuid7()
    slug = _next_slug(prepared, workspace_slug)
    name = (workspace_name or f"{prepared.source_workspace_name or 'Workspace'} (ETL staging)")[
        :200
    ]
    ctx = EtlContext(workspace_id=workspace_id, operator_id=ETL_OPERATOR_ID, now=started_at)

    transaction = session.begin()
    try:
        if staging_id is not None:
            # Serialize retries for this checkpoint through transaction completion.
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))"),
                {"id": str(staging_id)},
            )
            if session.get(Workspace, staging_id) is not None:
                raise EtlStateError("Staging checkpoint already exists. No rows were written.")
        workspace = Workspace(
            id=workspace_id,
            name=name,
            slug=slug,
            plan="etl-staging",
            description=(
                f"Staging copy of {prepared.source_workspace_id or 'a v8 workspace'} "
                "created by the WP-10 ETL dry-run."
            ),
        )
        session.add(workspace)
        session.flush()
        session.execute(
            text("SELECT set_config(:setting, :workspace_id, true)"),
            {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_id)},
        )

        operator, operator_reused = _ensure_operator(session)
        ctx.operator_id = operator.id
        member_user_ids, users_reused = _ensure_member_users(session, prepared, ctx)
        plan = _allocate_ids(
            prepared,
            member_user_ids=member_user_ids,
            operator_id=operator.id,
            workspace_id=workspace_id,
        )
        ctx.ids.update(plan.allocated)
        _precheck_id_map(session, plan, member_user_ids, workspace_id)
        rows = _build_rows(ctx, prepared, plan)
        plan.planned_rows = {name: rows.get(name, []) for name in plan.target_models}
        plan.nested_rows = {
            name: rows.get(name, []) for name in ("projectMembers", "notebookEntries", "documents")
        }

        for source in INSERT_ORDER:
            mapping = mapping_for(source)
            ordered = _topological(rows.get(source, []), mapping.self_reference)
            _insert(session, mapping.model, ordered)
        _insert(
            session,
            ProjectMember,
            _topological(rows.get("projectMembers", []), None),
        )
        _insert(
            session,
            NotebookEntry,
            _topological(rows.get("notebookEntries", []), None),
        )
        id_map_table: Any = IdMap.__table__
        session.execute(
            insert(id_map_table),
            _id_map_rows(plan, workspace_id=workspace_id, member_user_ids=member_user_ids),
        )

        source_counts = prepared.source_counts
        valid_counts = {
            mapping.source: len(prepared.valid_records.get(mapping.source, []))
            for mapping in MAPPINGS
        }
        quarantine_counts = Counter(record.collection for record in prepared.quarantined)
        reconciliation = reconcile(
            session,
            ctx=ctx,
            plan=plan,
            source_counts=source_counts,
            valid_counts=valid_counts,
            quarantine_counts=dict(quarantine_counts),
            excluded=prepared.excluded,
            source_checksum=prepared.source_checksum,
            collection_checksums=prepared.collection_checksums,
            source_checksum_verified=prepared.source_verified,
        )

        critical = [record.as_dict() for record in prepared.critical_quarantine]
        warnings = [record.as_dict() for record in prepared.warning_quarantine]
        passed = reconciliation.passed and not critical
        persisted = commit and passed
        body: dict[str, Any] = {
            "mode": "commit" if commit else "dry-run",
            "committed": persisted,
            "workspacePersisted": persisted,
            "source": {
                "fileName": source_file,
                "manifestId": prepared.manifest_id,
                "sourceWorkspaceId": prepared.source_workspace_id,
                "sourceWorkspaceName": prepared.source_workspace_name,
                "sourceWorkspaceSlug": prepared.source_workspace_slug,
                "schemaVersion": prepared.envelope.get("schemaVersion"),
                "appVersion": prepared.envelope.get("appVersion"),
                "payloadChecksum": prepared.source_checksum,
                "checksumAlgorithm": "SHA-256",
                "collectionChecksums": prepared.collection_checksums,
                "recordCounts": prepared.record_counts,
                "excludedCollections": prepared.envelope.get("manifest", {}).get(
                    "excludedCollections", []
                ),
                "excludedFields": prepared.envelope.get("manifest", {}).get("excludedFields", {}),
            },
            "staging": {
                "workspaceId": str(workspace_id),
                "workspaceName": name,
                "workspaceSlug": slug,
                "operatorId": str(operator.id),
                "operatorReused": operator_reused,
            },
            "reconciliation": {
                "passed": reconciliation.passed,
                "checks": reconciliation.checks,
                "collections": reconciliation.collections,
                "nested": reconciliation.nested,
                "identity": reconciliation.identity,
                "targetChecksums": reconciliation.target_checksums,
                "failures": reconciliation.failures,
                "fieldMismatches": reconciliation.field_mismatches,
                "unknownFields": dict(ctx.unknown_fields),
            },
            "quarantine": {
                "errors": critical,
                "warnings": warnings,
                "criticalCount": len(critical),
                "warningCount": len(warnings),
                "review": review_quarantine(prepared),
            },
            "warnings": {
                "auditActorFallbacks": ctx.audit_actor_fallbacks,
                "regeneratedShareTokens": ctx.regenerated_share_tokens,
                "workspaceRemapped": sum(
                    1
                    for mapping in MAPPINGS
                    for record in prepared.valid_records.get(mapping.source, [])
                    if record.get("workspaceId")
                ),
                "nestedUnresolved": ctx.nested_unresolved,
                "usersReused": users_reused,
            },
        }
        body["passed"] = passed

        from app.etl.report import build_report

        report = build_report(body=body, key=settings.backup_signing_key, generated_at=started_at)
        finished_at = datetime.now(UTC)
        result = EtlRunResult(
            mode=body["mode"],
            committed=persisted,
            workspace_id=workspace_id,
            workspace_name=name,
            workspace_slug=slug,
            operator_id=operator.id,
            started_at=started_at,
            finished_at=finished_at,
            report=report,
            prepared=prepared,
            plan=plan,
            reconciliation=reconciliation,
        )

        if persisted:
            transaction.commit()
        else:
            transaction.rollback()
        return result
    except Exception:
        with suppress(Exception):  # pragma: no cover - defensive cleanup
            transaction.rollback()
        raise


def cleanup_staging(session: Session, result: EtlRunResult) -> None:
    """Delete a committed staging workspace and its workspace-scoped aliases.

    System templates are global rows (``workspace_id IS NULL``) and do not
    cascade with the workspace, so the templates allocated by this run are
    deleted explicitly. ``id_map`` rows are deleted only for this workspace, so
    an identical legacy id in another staging workspace is preserved.
    """
    template_ids = result.plan.ids_by_collection.get("templates", [])
    with session.begin():
        session.execute(
            text("SELECT set_config(:setting, :workspace_id, true)"),
            {"setting": WORKSPACE_SETTING, "workspace_id": str(result.workspace_id)},
        )
        if template_ids:
            for chunk in range(0, len(template_ids), 500):
                session.execute(
                    delete(Template).where(
                        Template.id.in_(template_ids[chunk : chunk + 500]),
                        or_(
                            Template.workspace_id == result.workspace_id,
                            Template.workspace_id.is_(None),
                        ),
                    )
                )
        session.execute(delete(IdMap).where(IdMap.workspace_id == result.workspace_id))
        session.execute(delete(Workspace).where(Workspace.id == result.workspace_id))


def source_digest(prepared: PreparedSource) -> str:
    """Return a short stable digest of the verified payload checksum."""
    return hashlib.sha256(prepared.source_checksum.encode("utf-8")).hexdigest()[:16]


__all__ = [
    "ETL_OPERATOR_EMAIL",
    "ETL_OPERATOR_ID",
    "EtlRunResult",
    "EtlStateError",
    "cleanup_staging",
    "run_etl",
    "source_digest",
]
