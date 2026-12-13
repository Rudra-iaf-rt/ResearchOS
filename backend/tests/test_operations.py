"""Operations access, metric semantics, alert thresholds and trace propagation."""

from datetime import UTC, datetime

from app.core.logging import JsonFormatter
from app.core.metrics import OperationsMetrics, evaluate_alerts
from app.core.tracing import TRACE_CONTEXT
from app.etl.report import build_report
from app.main import create_app
from fastapi import Request
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings

ROOT = "/api/v1/operations"


def test_operations_access_and_trace_propagation(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.api.v1.operations._database_signals",
        lambda request, principal: {"database_signals_available": 0},
    )
    for enabled, role, status in [(False, "owner", 404), (True, "viewer", 403)]:
        app = create_app(build_test_settings(operations_enabled=enabled, dev_user_role=role))
        with TestClient(app) as client:
            assert client.get(f"{ROOT}/status").status_code == status
    app = create_app(build_test_settings(operations_enabled=True, dev_principal_enabled=False))
    with TestClient(app) as client:
        assert client.get(f"{ROOT}/status").status_code == 401

    app = create_app(build_test_settings(operations_enabled=True))

    @app.get("/api/v1/observe/{identifier}")
    def observe(request: Request, identifier: str) -> dict[str, str | None]:
        trace = TRACE_CONTEXT.get()
        assert trace is not None
        return {"parent": trace.parent_id, "traceId": trace.trace_id, "spanId": trace.span_id}

    parent = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/observe/private-record?token=discard",
            headers={
                "traceparent": parent,
                "tracestate": "private=discard",
                "baggage": "token=discard",
                "X-Request-Id": "test_trace_1234",
            },
        )
        trace_id, span = response.headers["traceparent"].split("-")[1:3]
        assert response.headers["X-Request-Id"] == "test_trace_1234"
        assert trace_id == "0af7651916cd43dd8448eb211c80319c"
        assert span != "b7ad6b7169203331"
        assert response.json()["parent"] == "b7ad6b7169203331"
        assert "baggage" not in response.headers
        bad = client.get("/api/v1/health", headers={"traceparent": "Bearer secret-canary"})
        assert "secret-canary" not in bad.headers["traceparent"]
        assert bad.headers["traceparent"].split("-")[1] != trace_id

        scrape = client.get(f"{ROOT}/metrics")
        assert scrape.status_code == 200
        assert scrape.headers["content-type"].startswith("text/plain; version=0.0.4")
        assert "researchos_http_requests_total 2" in scrape.text
        assert 'researchos_http_responses_total{status="200"} 2' in scrape.text
        assert 'researchos_http_request_duration_seconds_bucket{le="+Inf"} 2' in scrape.text
        assert "private-record" not in scrape.text
        assert "discard" not in scrape.text
        assert "secret-canary" not in scrape.text

        page = client.get(f"{ROOT}/dashboard")
        assert "<h1>Operations</h1>" in page.text
        assert "Database signals" in page.text
        assert "Unavailable" in page.text
        assert "style-src 'nonce-" in page.headers["content-security-policy"]
        assert page.headers["cache-control"] == "no-store"


def test_trace_fields_are_added_to_json_logs_without_propagating_baggage() -> None:
    import json
    import logging

    from app.core.tracing import new_trace

    trace = new_trace("00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01")
    token = TRACE_CONTEXT.set(trace)
    try:
        record = logging.LogRecord("researchos.test", logging.INFO, "", 0, "test", (), None)
        record.authorization = "Bearer secret-canary"
        output = JsonFormatter().format(record)
    finally:
        TRACE_CONTEXT.reset(token)
    assert json.loads(output)["traceId"] == trace.trace_id
    assert json.loads(output)["parentSpanId"] == trace.parent_id
    assert "secret-canary" not in output


def test_recent_alerts_and_sync_age_expire(monkeypatch) -> None:
    metrics = OperationsMetrics()
    monkeypatch.setattr(metrics, "_minute", lambda: 100)
    for _ in range(17):
        metrics.request(200, 0.01)
    metrics.request(409, 0.05)
    metrics.request(409, 0.1)
    metrics.request(503, 1)
    for metric in (
        "database_pool_timeouts",
        "failed_job_attempts",
        "retention_failures",
        "audit_write_failures",
    ):
        metrics.increment(metric)
    metrics.observe_sync(90)
    metrics.observe_sync(1)
    values, _, _ = metrics.snapshot()
    values.update(
        outbox_pending=25,
        outbox_oldest_due_seconds=301,
        etl_reconciliation_discrepancies=1,
    )
    assert values["observed_sync_lag_seconds_recent"] == 90
    assert {alert.name for alert in evaluate_alerts(values)} == {
        "HighServerErrorRate",
        "ElevatedConflicts",
        "DatabasePoolExhausted",
        "OutboxBacklog",
        "FailedBackgroundJobs",
        "RetentionFailure",
        "AuditWriteFailure",
        "EtlReconciliationDiscrepancy",
    }

    monkeypatch.setattr(metrics, "_minute", lambda: 105)
    values, statuses, _ = metrics.snapshot()
    assert evaluate_alerts(values) == []
    assert "observed_sync_lag_seconds_recent" not in values
    assert statuses[503] == 1


def test_only_verified_etl_signal_is_exposed(tmp_path, monkeypatch) -> None:
    import json

    monkeypatch.setattr("app.api.v1.operations._database_signals", lambda *args: {})
    report_path = tmp_path / "etl.json"
    settings = build_test_settings(operations_enabled=True, operations_etl_report_path=report_path)
    report = build_report(
        body={
            "passed": False,
            "source": {"sourceWorkspaceName": "private-test-source"},
            "reconciliation": {"failures": ["private-test-difference"]},
            "quarantine": {"criticalCount": 1},
        },
        key=settings.backup_signing_key,
        generated_at=datetime.now(UTC),
    )
    with TestClient(create_app(settings)) as client:
        report_path.write_text(json.dumps(report), encoding="utf-8")
        valid = client.get(f"{ROOT}/status")
        assert valid.json()["metrics"]["etl_reconciliation_discrepancies"] == 2
        assert "EtlReconciliationDiscrepancy" in valid.text
        assert "private-test" not in valid.text
        report["passed"] = True
        report_path.write_text(json.dumps(report), encoding="utf-8")
        invalid = client.get(f"{ROOT}/status")
        assert invalid.json()["metrics"]["etl_report_available"] == 0
        assert "etl_reconciliation_discrepancies" not in invalid.json()["metrics"]


def test_scheduler_records_retention_and_worker_failures(monkeypatch) -> None:
    import asyncio
    from uuid import uuid4

    from app.db.session import build_session_factory
    from app.jobs import scheduler
    from app.jobs.outbox import DispatchResult
    from app.jobs.retention import PurgeResult
    from sqlalchemy.engine import create_engine

    async def exercise() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        metrics = OperationsMetrics()
        engine = create_engine("sqlite://")

        def retention_failed(*args):
            loop.call_soon_threadsafe(stop.set)
            return scheduler.JobRunResult(
                outbox=DispatchResult(),
                retention={uuid4(): [PurgeResult("test", deleted=0, error="test failure")]},
            )

        def job_failed(*args):
            loop.call_soon_threadsafe(stop.set)
            raise RuntimeError("Synthetic job error")

        try:
            factory = build_session_factory(engine)
            for handler in (retention_failed, job_failed):
                stop.clear()
                monkeypatch.setattr(scheduler, "run_jobs_once", handler)
                await scheduler.run_periodic(factory, 5, stop, metrics=metrics)
            values, _, _ = metrics.snapshot()
            assert values["retention_failures_total"] == 1
            assert values["failed_job_attempts_total"] == 1
        finally:
            engine.dispose()

    asyncio.run(exercise())
