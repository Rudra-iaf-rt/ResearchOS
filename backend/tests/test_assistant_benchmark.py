"""Integration tests for the Ask ResearchOS benchmark script."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import benchmark_assistant as bench  # noqa: E402

pytestmark = pytest.mark.integration


def test_benchmark_rejects_non_loopback_database_urls() -> None:
    with pytest.raises(ValueError, match="loopback"):
        bench._assert_local_database(
            "postgresql+psycopg://user:pass@db.example.com:5432/researchos"
        )
    with pytest.raises(ValueError, match="PostgreSQL"):
        bench._assert_local_database("sqlite:///researchos.db")


def test_safe_database_url_removes_credentials() -> None:
    safe = bench._safe_database_url(
        "postgresql+psycopg://user:secret@127.0.0.1:55432/researchos?sslmode=require"
    )
    assert safe == "postgresql+psycopg://127.0.0.1:55432/researchos"
    assert "user" not in safe
    assert "secret" not in safe


def test_benchmark_records_all_metrics_and_checks(
    database_url: str, tmp_path: Path
) -> None:
    options = bench.BenchmarkOptions(
        database_url=database_url,
        storage_root=tmp_path / "benchmark-storage",
        small_documents=2,
        large_documents=4,
        samples=2,
        long_conversation_turns=2,
        concurrency=2,
        concurrent_requests=3,
        failure_attempts=2,
    )
    report = bench.run_benchmark(options)
    serialized = json.dumps(report, sort_keys=True)
    assert "postgresql" in serialized

    assert report["benchmark"] == "ask-researchos"
    assert report["passed"] is True
    assert set(report["checks"]) == {
        "retrieval_returns_evidence",
        "http_ask_grounded",
        "database_queries_counted",
        "streaming_progressive_completion",
        "long_conversation_history",
        "concurrent_requests_succeed",
        "cancellation_terminates_generation",
        "provider_failure_classified",
        "interruption_retry_idempotent",
    }
    for name, check in report["checks"].items():
        assert check["passed"] is True, f"{name}: {check}"

    environment = report["environment"]
    assert environment["mode"] == "loopback-in-process"
    assert environment["syntheticDocumentsOnly"] is True
    assert environment["externalCallsMade"] is False

    metrics = report["metrics"]
    assert metrics["seeding"]["smallDocuments"] == 2
    assert metrics["seeding"]["largeDocuments"] == 4
    assert metrics["retrieval"]["small"]["retrievalMs"]["count"] == 2
    assert metrics["retrieval"]["large"]["retrievalMs"]["count"] == 2
    assert all(count > 0 for count in metrics["retrieval"]["small"]["evidenceCounts"])
    assert all(count > 0 for count in metrics["retrieval"]["large"]["evidenceCounts"])
    assert metrics["httpAsk"]["succeeded"] == 2
    assert metrics["httpAsk"]["latencyMs"]["count"] == 2
    assert metrics["database"]["status"] == 201
    assert metrics["database"]["queryCount"] > 0
    assert metrics["streaming"]["firstDeltaMs"]["count"] == 2
    assert metrics["streaming"]["completedMs"]["count"] == 2
    assert all(count > 1 for count in metrics["streaming"]["deltaCounts"])
    assert metrics["longConversation"]["historyMessages"] == 6
    assert metrics["concurrency"]["failures"] == 0
    assert metrics["concurrency"]["requests"] == 3
    assert metrics["cancellation"]["cancelState"] == "cancelled"
    assert metrics["cancellation"]["terminalEvent"] == "cancelled"
    assert metrics["cancellation"]["cancelLatencyMs"] < 3000.0
    assert metrics["providerFailure"]["statuses"] == [503, 503]
    assert metrics["providerFailure"]["persistedMessages"] == 0
    interrupted = metrics["interruptionAndRetry"]
    assert interrupted["messagesAfterFailure"] == 0
    assert interrupted["messagesAfterRetry"] == 2
    assert interrupted["replayMatchesRetry"] is True
    assert interrupted["messagesAfterReplay"] == 2
