"""Opt-in operator dashboard, JSON status and Prometheus scrape."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from html import escape
from secrets import token_urlsafe
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import QueuePool

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.core.metrics import (
    Alert,
    MetricValues,
    OperationsMetrics,
    evaluate_alerts,
    increment,
    prometheus,
)
from app.db.session import WORKSPACE_SETTING, SessionFactory
from app.etl.report import verify_report
from app.identity.principal import Principal
from app.identity.tenancy import get_principal
from app.models.data_jobs import ImportJob
from app.models.integrations import IntegrationSyncJob
from app.models.outbox import OutboxMessage

router = APIRouter(prefix="/operations", tags=["Operations"], include_in_schema=False)
_HEADERS = {"Cache-Control": "no-store"}
_REPORT_LIMIT_BYTES = 8 * 1024 * 1024


def _operator(request: Request, principal: Principal = Depends(get_principal)) -> Principal:
    settings: Settings = request.app.state.settings
    if not settings.operations_enabled:
        raise AppError(ErrorCode.NOT_FOUND, "Operations endpoints are disabled.")
    if principal.role != "owner":
        raise AppError(ErrorCode.FORBIDDEN, "Operations access requires an owner.")
    return principal


def _database_signals(request: Request, principal: Principal) -> MetricValues:
    settings: Settings = request.app.state.settings
    pool = request.app.state.engine.pool
    values: MetricValues = {"database_signals_available": 0}
    if isinstance(pool, QueuePool):
        values.update(
            database_pool_checked_out=pool.checkedout(),
            database_pool_capacity=pool.size() + settings.database_pool_overflow,
            database_pool_overflow_in_use=max(0, pool.overflow()),
        )

    factory: SessionFactory = request.app.state.session_factory
    workspace_id = principal.workspace_id
    moment = datetime.now(UTC)
    try:
        with factory.begin() as session:
            session.execute(
                text("SELECT set_config(:setting, :workspace, true)"),
                {"setting": WORKSPACE_SETTING, "workspace": str(workspace_id)},
            )
            pending = OutboxMessage.status == "pending"
            count, oldest, dead = session.execute(
                select(
                    func.count().filter(pending),
                    func.min(OutboxMessage.available_at).filter(pending),
                    func.count().filter(OutboxMessage.status == "dead"),
                ).where(
                    OutboxMessage.workspace_id == workspace_id, OutboxMessage.deleted_at.is_(None)
                )
            ).one()
            failed = sum(
                session.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(
                        model.workspace_id == workspace_id,
                        model.deleted_at.is_(None),
                        model.status.in_(("failed", "error")),
                    )
                )
                or 0
                for model in (ImportJob, IntegrationSyncJob)
            )
    except PoolTimeoutError:
        increment("database_pool_timeouts")
        return values
    except SQLAlchemyError:
        return values
    values.update(
        database_signals_available=1,
        outbox_pending=count,
        outbox_dead=dead,
        outbox_oldest_due_seconds=max(0, (moment - oldest).total_seconds()) if oldest else 0,
        failed_jobs=failed + dead,
    )
    return values


def _etl_signals(settings: Settings) -> MetricValues:
    path = settings.operations_etl_report_path
    if path is None:
        return {"etl_report_available": 0}
    try:
        with path.open("rb") as file:
            raw = file.read(_REPORT_LIMIT_BYTES + 1)
        if len(raw) > _REPORT_LIMIT_BYTES:
            return {"etl_report_available": 0}
        report = json.loads(raw)
        if (
            not isinstance(report, dict)
            or report.get("kind") != "researchos.etl_report"
            or not verify_report(report, settings.backup_signing_key)
        ):
            return {"etl_report_available": 0}
        reconciliation = report["reconciliation"]
        failures = reconciliation["failures"]
        errors = report["quarantine"]["criticalCount"]
        if not isinstance(failures, list) or type(errors) is not int or errors < 0:
            return {"etl_report_available": 0}
        generated_at = datetime.fromisoformat(report["generatedAt"])
        report_age = (datetime.now(UTC) - generated_at).total_seconds()
        return {
            "etl_report_available": 1,
            "etl_report_age_seconds": max(0, report_age),
            "etl_reconciliation_discrepancies": max(len(failures) + errors, not report["passed"]),
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {"etl_report_available": 0}


def _snapshot(
    request: Request,
    principal: Principal,
) -> tuple[MetricValues, dict[int, int], dict[float, int], list[Alert]]:
    database = _database_signals(request, principal)
    metrics: OperationsMetrics = request.app.state.operations_metrics
    values, statuses, buckets = metrics.snapshot()
    values.update(database)
    values.update(_etl_signals(request.app.state.settings))
    return values, statuses, buckets, evaluate_alerts(values)


@router.get("/status")
def status(request: Request, principal: Principal = Depends(_operator)) -> JSONResponse:
    values, statuses, _, alerts = _snapshot(request, principal)
    return JSONResponse(
        {
            "metrics": values,
            "httpStatuses": statuses,
            "alerts": [asdict(alert) for alert in alerts],
        },
        headers=_HEADERS,
    )


@router.get("/metrics")
def metrics(request: Request, principal: Principal = Depends(_operator)) -> Response:
    return Response(
        prometheus(*_snapshot(request, principal)),
        media_type="text/plain; version=0.0.4",
        headers=_HEADERS,
    )


_CSS = """
:root{color-scheme:dark;background:#0c141b;color:#eff7f7;font:16px system-ui}
body{max-width:70rem;margin:auto;padding:clamp(1rem,4vw,4rem)}
header{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;align-items:center}
h1{font-size:clamp(2rem,5vw,3.7rem);letter-spacing:-.06em;margin:.2rem 0 1rem}
h2{margin-top:2.2rem}p{color:#b8cbd2;line-height:1.55}
a{color:#95ead8;text-underline-offset:.2em}a:focus-visible{outline:2px solid currentColor}
nav{display:flex;gap:.9rem;flex-wrap:wrap}
.overview{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:.8rem}
.tile,table,.notice{border:1px solid #34505a;border-radius:.8rem;background:#14242d}
.tile{padding:1rem}.tile strong{display:block;font-size:1.75rem}.tile span{color:#b8cbd2}
.notice{padding:.8rem 1rem;margin:.5rem 0}.critical{border-color:#e99388}
.warning{border-color:#d5b77c}
table{width:100%;border-spacing:0;table-layout:fixed}th,td{text-align:left;padding:.7rem 1rem}
tr+tr td,tr+tr th,tbody tr:first-child td,tbody tr:first-child th{border-top:1px solid #34505a}
td{overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
"""


def _table_rows(entries: dict[Any, Any]) -> str:
    return "".join(
        f"<tr><th scope='row'>{escape(str(label).replace('_', ' '))}</th>"
        f"<td>{escape(format(value, '.4g') if isinstance(value, float) else str(value))}</td></tr>"
        for label, value in entries.items()
    )


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, principal: Principal = Depends(_operator)) -> HTMLResponse:
    values, statuses, _, alerts = _snapshot(request, principal)
    nonce = token_urlsafe(18)

    def tile(label: str, value: object) -> str:
        return f"<div class='tile'><strong>{escape(str(value))}</strong><span>{label}</span></div>"

    active = (
        "".join(
            f"<div class='notice {escape(alert.severity)}'><strong>{escape(alert.name)}</strong>"
            f"<p>{escape(alert.detail)}</p></div>"
            for alert in alerts
        )
        or "<p class='notice'>No active alerts in the available data.</p>"
    )
    result = HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>ResearchOS operations</title><style nonce="{nonce}">{_CSS}</style></head>
<body><main><header><h1>Operations</h1>
<nav aria-label="Operations views"><a href="dashboard">Refresh</a>
<a href="status">JSON status</a><a href="metrics">Prometheus metrics</a></nav></header>
<p>HTTP and pool signals cover this process. Job counts cover the active workspace.</p>
<section aria-label="Overview" class="overview">
{tile("HTTP requests", values["http_requests_total"])}
{tile("Recent server errors", f"{values['http_5xx_ratio_recent']:.1%}")}
{tile("Pending outbox", values.get("outbox_pending", "Unavailable"))}
{tile("Database signals", "Available" if values["database_signals_available"] else "Unavailable")}
{tile("Signed ETL report", "Available" if values["etl_report_available"] else "Unavailable")}
</section><section><h2>Active alerts</h2>{active}</section>
<section><h2>HTTP response counts</h2><table aria-label="HTTP response counts">
<thead><tr><th scope="col">Status</th><th scope="col">Count</th></tr></thead>
<tbody>{_table_rows(statuses)}</tbody></table></section>
<section><h2>Operational metrics</h2><table aria-label="Operational metrics">
<thead><tr><th scope="col">Metric</th><th scope="col">Value</th></tr></thead>
<tbody>{_table_rows(values)}</tbody></table></section></main></body></html>""")
    result.headers.update(_HEADERS)
    result.headers["Content-Security-Policy"] = (
        f"default-src 'none'; style-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'"
    )
    return result
