"""add API key hash and webhook delivery idempotency

Revision ID: e9b2d7c4a110
Revises: c4e8a1f6b920
Create Date: 2026-12-09

WP-9 never stores a provider secret or a full API key. API keys gain a SHA-256
``key_hash`` so a generated token can be verified later without persisting it;
the existing ``prefix``/``last_four`` columns remain the only public metadata.

Webhook delivery retries are idempotent per workspace. ``idempotency_key`` is
nullable for legacy/simulated rows, and the unique constraint permits multiple
NULLs, so existing deliveries are unaffected.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9b2d7c4a110"
down_revision: str | None = "c4e8a1f6b920"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "api_keys",
        sa.Column("key_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "webhook_deliveries",
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
    )
    op.create_unique_constraint(
        "uq_webhook_deliveries_idempotency",
        "webhook_deliveries",
        ["workspace_id", "idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_webhook_deliveries_idempotency",
        "webhook_deliveries",
        type_="unique",
    )
    op.drop_column("webhook_deliveries", "idempotency_key")
    op.drop_column("api_keys", "key_hash")
