"""Enable tenant row-level security.

Revision ID: 8f1c2b7a4d90
Revises: 2d5f833c0997
Create Date: 2026-12-07

Policies read the active workspace from the connection-local
``app.workspace_id`` setting. WP-3 sets that value from the authenticated
principal. A missing setting yields NULL, so an unauthenticated connection sees
no tenant rows.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "8f1c2b7a4d90"
down_revision: str | None = "2d5f833c0997"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_SETTING = "NULLIF(current_setting('app.workspace_id', true), '')::uuid"

TENANT_TABLES = (
    "activity_events",
    "api_keys",
    "artifact_versions",
    "backup_manifests",
    "citations",
    "comments",
    "decisions",
    "experiment_runs",
    "experiments",
    "export_jobs",
    "files",
    "folders",
    "graph_edges",
    "graph_nodes",
    "hypotheses",
    "hypothesis_evidence",
    "import_jobs",
    "integration_external_records",
    "integration_sync_jobs",
    "integrations",
    "member_invitations",
    "milestones",
    "notebook_entries",
    "notebooks",
    "notifications",
    "papers",
    "project_members",
    "projects",
    "research_log_entries",
    "reviews",
    "share_invitations",
    "share_links",
    "shares",
    "snapshots",
    "tasks",
    "trash_items",
    "webhook_deliveries",
    "webhooks",
    "workspace_members",
)


def _enable(table: str, using: str, check: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    op.execute(f'CREATE POLICY tenant_isolation ON "{table}" USING ({using}) WITH CHECK ({check})')


def _disable(table: str) -> None:
    op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON "{table}"')
    op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')


def upgrade() -> None:
    for table in TENANT_TABLES:
        _enable(
            table,
            f"workspace_id = {WORKSPACE_SETTING}",
            f"workspace_id = {WORKSPACE_SETTING}",
        )

    # System templates are global read-only records. A tenant can read them but
    # can only write rows that belong to its own workspace.
    _enable(
        "templates",
        f"workspace_id IS NULL OR workspace_id = {WORKSPACE_SETTING}",
        f"workspace_id = {WORKSPACE_SETTING}",
    )


def downgrade() -> None:
    _disable("templates")
    for table in reversed(TENANT_TABLES):
        _disable(table)
