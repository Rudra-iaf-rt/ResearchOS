"""Bounded, single-process operational metrics and alert evaluation."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from threading import Lock

LATENCY_BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)
WINDOW_MINUTES = 5
COUNTERS = (
    "database_transaction_failures",
    "database_pool_timeouts",
    "idempotency_replays",
    "conflicts",
    "outbox_delivery_failures",
    "failed_job_attempts",
    "retention_failures",
    "audit_write_failures",
)
MetricValues = dict[str, int | float]


@dataclass(frozen=True, slots=True)
class Alert:
    name: str
    severity: str
    detail: str


class OperationsMetrics:
    def __init__(self) -> None:
        self._lock = Lock()
        self._statuses: Counter[int] = Counter()
        self._latencies: Counter[float] = Counter()
        self._latency_sum = 0.0
        self._totals: Counter[str] = Counter()
        self._recent: dict[int, Counter[str]] = {}
        self._sync_lag: dict[int, float] = {}

    def _minute(self) -> int:
        return int(time.monotonic() // 60)

    def _prune(self, now: int) -> None:
        for buckets in (self._recent, self._sync_lag):
            for minute in tuple(buckets):
                if minute <= now - WINDOW_MINUTES:
                    del buckets[minute]

    def request(self, status: int, seconds: float, *, replay: bool = False) -> None:
        with self._lock:
            minute = self._minute()
            self._prune(minute)
            recent = self._recent.setdefault(minute, Counter())
            self._statuses[status] += 1
            recent["requests"] += 1
            if 400 <= status < 600:
                recent[f"http_{status // 100}xx"] += 1
            if status == 409:
                self._totals["conflicts"] += 1
                recent["conflicts"] += 1
            if replay:
                self._totals["idempotency_replays"] += 1
            self._latency_sum += seconds
            bucket = next((bound for bound in LATENCY_BUCKETS if seconds <= bound), None)
            if bucket is not None:
                self._latencies[bucket] += 1

    def increment(self, metric: str, value: int = 1) -> None:
        with self._lock:
            minute = self._minute()
            self._prune(minute)
            self._totals[metric] += value
            self._recent.setdefault(minute, Counter())[metric] += value

    def observe_sync(self, seconds: float) -> None:
        with self._lock:
            minute = self._minute()
            self._prune(minute)
            self._sync_lag[minute] = max(seconds, self._sync_lag.get(minute, 0))

    def snapshot(self) -> tuple[MetricValues, dict[int, int], dict[float, int]]:
        with self._lock:
            self._prune(self._minute())
            recent: Counter[str] = Counter()
            for bucket in self._recent.values():
                recent.update(bucket)
            requests = sum(self._statuses.values())
            values: MetricValues = {
                "http_requests_total": requests,
                "http_request_duration_seconds_count": requests,
                "http_request_duration_seconds_sum": self._latency_sum,
                "http_requests_recent": recent["requests"],
                "http_4xx_ratio_recent": recent["http_4xx"] / max(1, recent["requests"]),
                "http_5xx_ratio_recent": recent["http_5xx"] / max(1, recent["requests"]),
                "conflicts_recent": recent["conflicts"],
            }
            if self._sync_lag:
                values["observed_sync_lag_seconds_recent"] = max(self._sync_lag.values())
            for name in COUNTERS:
                values[f"{name}_total"] = self._totals[name]
                values[f"{name}_recent"] = recent[name]
            buckets = {}
            cumulative = 0
            for boundary in LATENCY_BUCKETS:
                cumulative += self._latencies[boundary]
                buckets[boundary] = cumulative
            return values, dict(self._statuses), buckets


ACTIVE_METRICS: ContextVar[OperationsMetrics | None] = ContextVar(
    "operations_metrics", default=None
)


def increment(metric: str, value: int = 1) -> None:
    sink = ACTIVE_METRICS.get()
    if sink is not None:
        sink.increment(metric, value)


def evaluate_alerts(values: Mapping[str, int | float]) -> list[Alert]:
    def value(name: str) -> int | float:
        return values.get(name, 0)

    volume = value("http_requests_recent")
    rules = [
        (
            volume >= 20 and value("http_5xx_ratio_recent") >= 0.05,
            "HighServerErrorRate",
            "critical",
            "The recent 5xx rate is at least 5%.",
        ),
        (
            volume >= 20 and value("conflicts_recent") / max(1, volume) >= 0.10,
            "ElevatedConflicts",
            "warning",
            "Conflicts reached 10% across at least 20 requests.",
        ),
        (
            value("database_pool_timeouts_recent") > 0,
            "DatabasePoolExhausted",
            "critical",
            "A database pool checkout timed out.",
        ),
        (
            value("outbox_pending") >= 25 and value("outbox_oldest_due_seconds") >= 300,
            "OutboxBacklog",
            "warning",
            "A queue of 25 or more has overdue work.",
        ),
        (
            value("failed_job_attempts_recent") > 0 or value("failed_jobs") > 0,
            "FailedBackgroundJobs",
            "warning",
            "Failed job attempts or dead work were found.",
        ),
        (
            value("retention_failures_recent") > 0,
            "RetentionFailure",
            "warning",
            "A retention category failed.",
        ),
        (
            value("audit_write_failures_recent") > 0,
            "AuditWriteFailure",
            "critical",
            "An audit write failed.",
        ),
        (
            value("etl_reconciliation_discrepancies") > 0,
            "EtlReconciliationDiscrepancy",
            "critical",
            "The selected ETL report has discrepancies.",
        ),
    ]
    return [Alert(name, level, detail) for active, name, level, detail in rules if active]


def prometheus(
    values: MetricValues, statuses: dict[int, int], buckets: dict[float, int], alerts: list[Alert]
) -> str:
    prefix = "researchos_"
    lines = [f"# TYPE {prefix}http_request_duration_seconds histogram"]
    for boundary, count in buckets.items():
        lines.append(f'{prefix}http_request_duration_seconds_bucket{{le="{boundary:g}"}} {count}')
    lines.append(
        f'{prefix}http_request_duration_seconds_bucket{{le="+Inf"}} '
        f"{values['http_request_duration_seconds_count']}"
    )
    for name in ("http_request_duration_seconds_sum", "http_request_duration_seconds_count"):
        lines.append(f"{prefix}{name} {values[name]}")
    lines.append(f"# TYPE {prefix}http_responses_total counter")
    for status, count in sorted(statuses.items()):
        lines.append(f'{prefix}http_responses_total{{status="{status}"}} {count}')
    for name, value in sorted(values.items()):
        if name.startswith("http_request_duration_seconds_"):
            continue
        kind = "counter" if name.endswith("_total") else "gauge"
        lines.extend((f"# TYPE {prefix}{name} {kind}", f"{prefix}{name} {value}"))
    lines.append(f"# TYPE {prefix}alerts_active gauge")
    lines.append(f"{prefix}alerts_active {len(alerts)}")
    for alert in alerts:
        lines.append(f'{prefix}alert_active{{name="{alert.name}",severity="{alert.severity}"}} 1')
    return "\n".join(lines) + "\n"
