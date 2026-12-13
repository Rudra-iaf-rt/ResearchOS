"""Prove operations signals with real request, PostgreSQL and worker paths."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.db.session import get_session
from app.jobs.outbox import enqueue
from app.main import create_app
from app.models.audit import AuditEvent
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import insert
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration


def test_operations_observes_real_http_database_and_queue_events(database_url: str) -> None:
    mine, other = uuid4(), uuid4()
    settings = build_test_settings(
        operations_enabled=True,
        database_url=database_url,
        database_pool_size=1,
        database_pool_overflow=0,
        database_pool_timeout_seconds=0.2,
        dev_workspace_id=mine,
        dev_workspace_ids=(mine, other),
        dev_identity_autoprovision=True,
    )
    app = create_app(settings)

    @app.get("/api/v1/rejected-audit")
    def rejected_audit(session: Session = Depends(get_session)) -> None:
        session.execute(insert(AuditEvent).values(workspace_id=mine))

    with TestClient(app, raise_server_exceptions=False) as client:
        with app.state.session_factory.begin() as session:
            for workspace in (mine, other):
                enqueue(
                    session,
                    workspace_id=workspace,
                    actor_id=settings.dev_user_id,
                    topic="test.operations",
                    dedupe_key=str(uuid4()),
                    payload={},
                    available_at=datetime.now(UTC) - timedelta(minutes=8),
                )

        root = f"/api/v1/workspaces/{mine}"
        before = client.get(f"{root}/sync/snapshot")
        assert before.status_code == 200, before.text
        payload = {
            "title": "Observability test",
            "startDate": "2026-01-01",
            "targetDate": "2026-12-31",
        }
        headers = {"Idempotency-Key": str(uuid4())}
        created = client.post(f"{root}/projects", json=payload, headers=headers)
        assert created.status_code == 201, created.text
        repeated = client.post(f"{root}/projects", json=payload, headers=headers)
        assert repeated.headers["Idempotency-Replayed"] == "true"
        conflict = client.patch(
            f"{root}/projects/{created.json()['id']}",
            json={"title": "Stale change"},
            headers={"If-Match": '"99"'},
        )
        assert conflict.status_code == 409, conflict.text
        feed = client.get(f"{root}/sync", params={"cursor": before.json()["cursor"]})
        assert feed.status_code == 200, feed.text
        assert any(change["collection"] == "projects" for change in feed.json()["changes"])

        bad = client.get("/api/v1/rejected-audit")
        assert bad.status_code == 500
        assert bad.headers["Traceparent"].startswith("00-")
        with app.state.engine.connect():
            unavailable = client.get("/api/v1/operations/status").json()
            assert unavailable["metrics"]["database_signals_available"] == 0
            assert unavailable["metrics"]["database_pool_checked_out"] == 1
            assert "outbox_pending" not in unavailable["metrics"]
            assert "DatabasePoolExhausted" in {alert["name"] for alert in unavailable["alerts"]}

        data = client.get("/api/v1/operations/status").json()
        values = data["metrics"]
        assert values["database_signals_available"] == 1
        assert values["outbox_pending"] == 1
        assert values["outbox_oldest_due_seconds"] >= 480
        assert values["database_transaction_failures_total"] == 1
        assert values["database_pool_timeouts_total"] == 1
        assert values["audit_write_failures_total"] == 1
        assert values["idempotency_replays_total"] == 1
        assert values["conflicts_total"] == 1
        assert values["observed_sync_lag_seconds_recent"] >= 0
        assert data["httpStatuses"]["500"] == 1
        assert values["http_4xx_ratio_recent"] > 0
        assert values["http_5xx_ratio_recent"] > 0
