"""scope idempotency keys and id_map by workspace

Revision ID: b3f7c1d9e2a4
Revises: e9b2d7c4a110
Create Date: 2026-12-11

WP-3 makes two retry-safety ledgers tenant-aware.

``id_map`` gains a workspace boundary, the full tenant/audit contract, forced
RLS, and ``(workspace_id, collection, legacy_id)`` uniqueness. Existing rows are
backfilled by resolving ``new_id`` against the target table. The upgrade is
fail-closed: an unassignable or ambiguous row aborts before any DDL so an
operator can resolve it without the migration guessing or merging.

``idempotency_keys`` gains an operation/principal scope, a short in-progress
lease, and the created record id used to reject stale create replays. Rows are
preserved; the old ``(workspace_id, key)`` uniqueness is replaced by
``(workspace_id, actor_id, method, path, key)``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3f7c1d9e2a4"
down_revision: str | None = "e9b2d7c4a110"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_SETTING = "NULLIF(current_setting('app.workspace_id', true), '')::uuid"
IDEMPOTENCY_LEASE = "interval '5 minutes'"

# Collection -> (table, id column, extra predicate). ``documents`` and ``users``
# are resolved separately below. ``templates`` may resolve to NULL (a system
# template); that row is reported as unassignable rather than guessed.
_ID_LOOKUPS: tuple[tuple[str, str, str, str | None], ...] = (
    ("projects", "projects", "id", None),
    ("milestones", "milestones", "id", None),
    ("hypotheses", "hypotheses", "id", None),
    ("experiments", "experiments", "id", None),
    ("experimentRuns", "experiment_runs", "id", None),
    ("snapshots", "snapshots", "id", None),
    ("decisions", "decisions", "id", None),
    ("folders", "folders", "id", None),
    ("papers", "papers", "id", None),
    ("notebooks", "notebooks", "id", None),
    ("files", "files", "id", None),
    ("tasks", "tasks", "id", None),
    ("evidence", "hypothesis_evidence", "id", None),
    ("graphNodes", "graph_nodes", "id", None),
    ("graphEdges", "graph_edges", "id", None),
    ("citations", "citations", "id", None),
    ("versions", "artifact_versions", "id", None),
    ("comments", "comments", "id", None),
    ("reviews", "reviews", "id", None),
    ("shares", "shares", "id", None),
    ("shareLinks", "share_links", "id", None),
    ("shareInvitations", "share_invitations", "id", None),
    ("researchLog", "research_log_entries", "id", None),
    ("activity", "activity_events", "id", None),
    ("notifications", "notifications", "id", None),
    ("trash", "trash_items", "id", None),
    ("members", "workspace_members", "id", None),
    ("memberInvitations", "member_invitations", "id", None),
    ("templates", "templates", "id", None),
    ("integrations", "integrations", "id", None),
    ("integrationSyncJobs", "integration_sync_jobs", "id", None),
    ("integrationExternalRecords", "integration_external_records", "id", None),
    ("apiKeys", "api_keys", "id", None),
    ("webhooks", "webhooks", "id", None),
    ("webhookDeliveries", "webhook_deliveries", "id", None),
    ("importJobs", "import_jobs", "id", None),
    ("exportJobs", "export_jobs", "id", None),
    ("projectMembers", "project_members", "id", None),
    ("notebookEntries", "notebook_entries", "id", None),
)


def _resolution_cte() -> str:
    """Return a UNION ALL query producing ``(collection, new_id, workspace_id)``."""
    parts = [
        (
            f"SELECT '{collection}'::text AS collection, {id_column} AS new_id, "
            f"workspace_id FROM {table}"
            + (f" WHERE {predicate}" if predicate else "")
        )
        for collection, table, id_column, predicate in _ID_LOOKUPS
    ]
    # Document snapshots have no standalone table; the allocated document id is
    # referenced by a document artifact version.
    parts.append(
        "SELECT 'documents'::text AS collection, artifact_id AS new_id, workspace_id "
        "FROM artifact_versions WHERE artifact_type = 'document'"
    )
    # A source member is mapped to a global user. The workspace is resolved
    # through the membership row; multiple memberships are ambiguous.
    parts.append(
        "SELECT 'users'::text AS collection, user_id AS new_id, workspace_id "
        "FROM workspace_members"
    )
    return "\nUNION ALL\n".join(parts)


def _preflight_id_map() -> None:
    """Abort before DDL when any mapping does not resolve to exactly one workspace."""
    query = f"""
        WITH resolved AS (
            {_resolution_cte()}
        )
        SELECT m.collection, m.legacy_id, m.new_id,
               count(DISTINCT r.workspace_id) AS workspaces
        FROM id_map AS m
        LEFT JOIN resolved AS r
          ON r.collection = m.collection AND r.new_id = m.new_id
        GROUP BY m.collection, m.legacy_id, m.new_id
        HAVING count(DISTINCT r.workspace_id) <> 1
    """
    rows = op.get_bind().execute(sa.text(query)).fetchall()
    if not rows:
        return
    sample = "; ".join(
        f"{collection}:{legacy_id} -> {new_id} resolves to {count} workspace(s)"
        for collection, legacy_id, new_id, count in rows[:20]
    )
    raise RuntimeError(
        f"WP-3 id_map backfill cannot assign exactly one workspace to {len(rows)} "
        f"mapping(s): {sample}. Resolve these rows explicitly; no changes were applied."
    )


def _preflight_id_map_downgrade() -> None:
    query = """
        SELECT count(*) FROM (
            SELECT collection, legacy_id
            FROM id_map
            GROUP BY collection, legacy_id
            HAVING count(*) > 1
        ) AS duplicates
    """
    duplicates = int(op.get_bind().execute(sa.text(query)).scalar_one())
    if duplicates:
        raise RuntimeError(
            f"WP-3 downgrade cannot restore global (collection, legacy_id) uniqueness: "
            f"{duplicates} legacy id(s) exist in more than one workspace. No changes were applied."
        )


def _preflight_idempotency_downgrade() -> None:
    query = """
        SELECT count(*) FROM (
            SELECT workspace_id, key
            FROM idempotency_keys
            GROUP BY workspace_id, key
            HAVING count(*) > 1
        ) AS duplicates
    """
    duplicates = int(op.get_bind().execute(sa.text(query)).scalar_one())
    if duplicates:
        raise RuntimeError(
            f"WP-3 downgrade cannot restore (workspace_id, key) uniqueness: "
            f"{duplicates} key(s) exist for more than one actor/operation. "
            "No changes were applied."
        )


def upgrade() -> None:
    # Fail closed before touching the schema.
    _preflight_id_map()

    # ------------------------------------------------------------------ id_map
    op.add_column("id_map", sa.Column("workspace_id", sa.UUID(), nullable=True))
    op.add_column("id_map", sa.Column("created_by", sa.UUID(), nullable=True))
    op.add_column(
        "id_map",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column("id_map", sa.Column("updated_by", sa.UUID(), nullable=True))
    op.add_column(
        "id_map",
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column("id_map", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("id_map", sa.Column("deleted_by", sa.UUID(), nullable=True))

    op.create_foreign_key(
        "fk_id_map_workspace_id_workspaces",
        "id_map",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_id_map_created_by_users",
        "id_map",
        "users",
        ["created_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_id_map_updated_by_users",
        "id_map",
        "users",
        ["updated_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_id_map_deleted_by_users",
        "id_map",
        "users",
        ["deleted_by"],
        ["id"],
        ondelete="SET NULL",
    )

    op.execute(
        sa.text(
            f"""
            WITH resolved AS (
                {_resolution_cte()}
            )
            UPDATE id_map AS m
            SET workspace_id = r.workspace_id
            FROM (
                SELECT DISTINCT collection, new_id, workspace_id
                FROM resolved
                WHERE workspace_id IS NOT NULL
            ) AS r
            WHERE m.collection = r.collection
              AND m.new_id = r.new_id
              AND m.workspace_id IS NULL
            """
        )
    )
    op.execute(sa.text("UPDATE id_map SET updated_at = created_at"))

    remaining = int(
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM id_map WHERE workspace_id IS NULL"))
        .scalar_one()
    )
    if remaining:
        raise RuntimeError(
            f"WP-3 id_map backfill left {remaining} mapping(s) without a workspace. "
            "Resolve them explicitly; no changes were applied."
        )

    op.alter_column("id_map", "workspace_id", nullable=False)
    op.create_index("ix_id_map_workspace_id", "id_map", ["workspace_id"], unique=False)
    op.drop_constraint("uq_id_map_legacy", "id_map", type_="unique")
    op.create_unique_constraint(
        "uq_id_map_workspace_collection_legacy",
        "id_map",
        ["workspace_id", "collection", "legacy_id"],
    )

    op.execute("ALTER TABLE id_map ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE id_map FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON id_map "
        f"USING (workspace_id = {WORKSPACE_SETTING}) "
        f"WITH CHECK (workspace_id = {WORKSPACE_SETTING})"
    )

    # -------------------------------------------------------- idempotency_keys
    op.add_column(
        "idempotency_keys",
        sa.Column("in_progress_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("idempotency_keys", sa.Column("result_id", sa.UUID(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE idempotency_keys "
            "SET in_progress_until = COALESCE(updated_at, created_at) + "
            + IDEMPOTENCY_LEASE
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE idempotency_keys
            SET result_id = (response_body ->> 'id')::uuid
            WHERE method = 'POST'
              AND response_status = 201
              AND path NOT LIKE '%/batch-mutations'
              AND response_body IS NOT NULL
              AND (response_body ->> 'id') ~*
                  '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
            """
        )
    )
    op.drop_constraint(
        "uq_idempotency_keys_workspace_key", "idempotency_keys", type_="unique"
    )
    op.create_unique_constraint(
        "uq_idempotency_keys_scope",
        "idempotency_keys",
        ["workspace_id", "actor_id", "method", "path", "key"],
    )


def downgrade() -> None:
    _preflight_id_map_downgrade()
    _preflight_idempotency_downgrade()

    # -------------------------------------------------------- idempotency_keys
    op.drop_constraint("uq_idempotency_keys_scope", "idempotency_keys", type_="unique")
    op.create_unique_constraint(
        "uq_idempotency_keys_workspace_key",
        "idempotency_keys",
        ["workspace_id", "key"],
    )
    op.drop_column("idempotency_keys", "result_id")
    op.drop_column("idempotency_keys", "in_progress_until")

    # ------------------------------------------------------------------ id_map
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON id_map")
    op.execute("ALTER TABLE id_map NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE id_map DISABLE ROW LEVEL SECURITY")
    op.drop_constraint(
        "uq_id_map_workspace_collection_legacy", "id_map", type_="unique"
    )
    op.create_unique_constraint(
        "uq_id_map_legacy", "id_map", ["collection", "legacy_id"]
    )
    op.drop_index("ix_id_map_workspace_id", table_name="id_map")
    op.drop_constraint("fk_id_map_workspace_id_workspaces", "id_map", type_="foreignkey")
    op.drop_constraint("fk_id_map_created_by_users", "id_map", type_="foreignkey")
    op.drop_constraint("fk_id_map_updated_by_users", "id_map", type_="foreignkey")
    op.drop_constraint("fk_id_map_deleted_by_users", "id_map", type_="foreignkey")
    op.drop_column("id_map", "deleted_by")
    op.drop_column("id_map", "deleted_at")
    op.drop_column("id_map", "version")
    op.drop_column("id_map", "updated_by")
    op.drop_column("id_map", "updated_at")
    op.drop_column("id_map", "created_by")
    op.drop_column("id_map", "workspace_id")
