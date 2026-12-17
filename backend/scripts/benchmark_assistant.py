"""Repeatable Ask ResearchOS performance, concurrency and resilience benchmark.

The benchmark runs the real FastAPI application over a loopback uvicorn server
with an async HTTP client against a disposable local PostgreSQL database and
synthetic documents only. It records:

* direct retrieval and bounded-context assembly latency,
* full HTTP answer latency with SQL query counts,
* streaming first-delta and full-completion latency,
* long-conversation behavior,
* concurrent request latency and throughput,
* slow-provider cancellation endpoint latency and terminal state,
* provider failure classification (503, no persisted messages),
* mid-stream interruption, idempotent retry and replay consistency.

All measurements are in-process loopback timings for regression on a single
machine. They are not production latency guarantees. No external provider or
network endpoint is contacted.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from app.assistant.runtime import (  # noqa: E402
    retrieve_evidence,
    session_scope,
)
from app.assistant.service import (  # noqa: E402
    GenerationRequest,
    ProviderResult,
    bounded_evidence,
)
from app.core.config import Settings  # noqa: E402
from app.core.errors import AppError, ErrorCode  # noqa: E402
from app.identity.principal import Principal  # noqa: E402
from app.identity.roles import WorkspaceRole  # noqa: E402
from app.main import create_app  # noqa: E402
from sqlalchemy import event  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402
from starlette.types import Scope  # noqa: E402

DEFAULT_DATABASE_URL = (
    "postgresql+psycopg://researchos@127.0.0.1:55432/researchos"
)
API = "/api/v1"
QUESTION = "What frequency did the quartz sensor operate at during calibration?"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class BenchmarkOptions:
    database_url: str
    storage_root: Path
    workspace_small: UUID = field(default_factory=uuid4)
    workspace_large: UUID = field(default_factory=uuid4)
    small_documents: int = 4
    large_documents: int = 24
    samples: int = 5
    long_conversation_turns: int = 12
    concurrency: int = 4
    concurrent_requests: int = 8
    failure_attempts: int = 3


class _BenchResolver:
    """Test benchmark resolver selecting a configured workspace by header."""

    def __init__(
        self,
        settings: Settings,
        workspaces: tuple[UUID, ...],
    ) -> None:
        self._settings = settings
        self._workspaces = set(workspaces)

    def resolve(self, scope: Scope) -> Principal:
        headers = Headers(scope=scope)
        raw = headers.get(
            self._settings.workspace_header.lower()
        ) or headers.get(self._settings.workspace_header)
        workspace_id = UUID(raw) if raw else self._settings.dev_workspace_id
        if workspace_id not in self._workspaces:
            raise AppError(ErrorCode.NOT_FOUND, "Workspace not found.")
        return Principal(
            user_id=self._settings.dev_user_id,
            workspace_id=workspace_id,
            display_name=self._settings.dev_user_name,
            role=cast(WorkspaceRole, self._settings.dev_user_role),
            auth_mode="dev",
        )


def _settings_for(options: BenchmarkOptions) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        log_level="CRITICAL",
        log_format="console",
        database_url=options.database_url,
        database_pool_size=10,
        database_pool_overflow=10,
        dev_principal_enabled=True,
        dev_identity_autoprovision=True,
        dev_workspace_id=options.workspace_small,
        dev_workspace_ids=(options.workspace_small, options.workspace_large),
        rate_limit_enabled=False,
        trusted_hosts=("127.0.0.1", "testserver"),
        background_jobs_external=True,
        storage_local_root=options.storage_root,
        assistant_provider="local",
        assistant_streaming_enabled=True,
        assistant_fallback_to_local=False,
    )


def _assert_local_database(database_url: str) -> None:
    """The benchmark writes synthetic documents; refuse remote databases."""
    parsed = urlsplit(database_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"postgresql+psycopg", "postgresql"}:
        raise ValueError("Benchmark requires a PostgreSQL database URL.")
    if host not in LOOPBACK_HOSTS:
        raise ValueError(
            "Benchmark only runs against a loopback disposable PostgreSQL database."
        )


def _safe_database_url(database_url: str) -> str:
    """Return a database URL with credentials removed."""
    parsed = urlsplit(database_url)
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def _stats(values: list[float]) -> dict[str, object]:
    if not values:
        return {
            "count": 0,
            "minMs": 0.0,
            "meanMs": 0.0,
            "p50Ms": 0.0,
            "p95Ms": 0.0,
            "maxMs": 0.0,
        }
    ordered = sorted(values)
    count = len(ordered)

    def percentile(percent: float) -> float:
        rank = max(1, math.ceil(percent / 100.0 * count))
        return ordered[rank - 1]

    return {
        "count": count,
        "minMs": round(ordered[0], 3),
        "meanMs": round(statistics.fmean(ordered), 3),
        "p50Ms": round(percentile(50), 3),
        "p95Ms": round(percentile(95), 3),
        "maxMs": round(ordered[-1], 3),
    }


def _api(workspace: UUID) -> str:
    return f"{API}/workspaces/{workspace}"


def _assistant(workspace: UUID) -> str:
    return f"{_api(workspace)}/assistant"


def _headers(workspace: UUID) -> dict[str, str]:
    return {"X-Workspace-Id": str(workspace)}


def _document_text(index: int) -> str:
    frequency = 6 + index % 5
    return (
        f"Benchmark document {index} reports quartz calibration observations. "
        f"The quartz sensor operated at {frequency} megahertz during calibration "
        f"run {index}. Shielding notes for calibration trial {index} were "
        "recorded separately."
    )


@contextmanager
def _measure_engine_queries(engine: Any) -> Iterator[dict[str, Any]]:
    state: dict[str, Any] = {"count": 0, "timeMs": 0.0}
    lock = threading.Lock()
    key = "_researchos_bench_query_starts"

    def before(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        del cursor, statement, parameters, context, executemany
        conn.info.setdefault(key, []).append(time.perf_counter())

    def after(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        del cursor, statement, parameters, context, executemany
        stack = conn.info.get(key) or []
        started = stack.pop() if stack else time.perf_counter()
        elapsed = (time.perf_counter() - started) * 1000.0
        with lock:
            state["count"] += 1
            state["timeMs"] += elapsed

    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    try:
        yield state
    finally:
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)


class _SSEAccumulator:
    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, text: str) -> list[tuple[str, dict[str, Any]]]:
        self._buffer += text
        events: list[tuple[str, dict[str, Any]]] = []
        while "\n\n" in self._buffer:
            block, self._buffer = self._buffer.split("\n\n", 1)
            parsed = _parse_sse_block(block)
            if parsed is not None:
                events.append(parsed)
        return events


def _parse_sse_block(block: str) -> tuple[str, dict[str, Any]] | None:
    name: str | None = None
    data: dict[str, Any] = {}
    for line in block.splitlines():
        if line.startswith("event: "):
            name = line[len("event: ") :].strip()
        elif line.startswith("data: "):
            loaded = json.loads(line[len("data: ") :])
            if isinstance(loaded, dict):
                data = loaded
    if name is None:
        return None
    return name, data


class SlowBenchProvider:
    name = "benchmark-slow"
    mode = "generative"
    model = "slow-bench-1"
    supports_streaming = True
    supports_cancellation = True

    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancelled = threading.Event()

    async def generate(self, request: GenerationRequest) -> ProviderResult:
        return await self.stream(request, self._ignore)

    async def _ignore(self, text: str) -> None:
        del text
        return None

    async def stream(self, request: GenerationRequest, emit: Any) -> ProviderResult:
        del request
        self.started.set()
        try:
            await emit("partial benchmark output ")
            while True:
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            self.cancelled.set()
            raise


class FailingBenchProvider:
    name = "benchmark-failing"
    mode = "generative"
    model = "failing-bench-1"
    supports_streaming = True
    supports_cancellation = True

    async def generate(self, request: GenerationRequest) -> ProviderResult:
        del request
        raise AppError(ErrorCode.UNAVAILABLE, "Benchmark provider unavailable.")

    async def stream(self, request: GenerationRequest, emit: Any) -> ProviderResult:
        del request, emit
        raise AppError(ErrorCode.UNAVAILABLE, "Benchmark provider unavailable.")


class InterruptingBenchProvider:
    name = "benchmark-interrupting"
    mode = "generative"
    model = "interrupting-bench-1"
    supports_streaming = True
    supports_cancellation = True

    async def generate(self, request: GenerationRequest) -> ProviderResult:
        del request
        raise AppError(
            ErrorCode.UNAVAILABLE,
            "Benchmark provider stream interrupted before completion.",
        )

    async def stream(self, request: GenerationRequest, emit: Any) -> ProviderResult:
        del request
        await emit("partial benchmark output ")
        raise AppError(
            ErrorCode.UNAVAILABLE,
            "Benchmark provider stream interrupted before completion.",
        )


async def _create_conversation(
    http: httpx.AsyncClient, workspace: UUID, title: str
) -> str:
    response = await http.post(
        f"{_assistant(workspace)}/conversations",
        headers=_headers(workspace),
        json={"title": title, "scope": "workspace", "documents": []},
    )
    if response.status_code != 201:
        raise RuntimeError(
            f"Conversation creation failed ({response.status_code}): {response.text}"
        )
    body = response.json()
    return str(body["id"])


async def _upload_document(
    http: httpx.AsyncClient, workspace: UUID, index: int
) -> str:
    headers = _headers(workspace)
    text = _document_text(index)
    uploaded = await http.post(
        f"{_api(workspace)}/files/upload",
        headers=headers,
        files={"file": (f"bench-{index}.txt", text.encode("utf-8"), "text/plain")},
    )
    if uploaded.status_code != 201:
        raise RuntimeError(f"Upload failed ({uploaded.status_code}): {uploaded.text}")
    file_id = str(uploaded.json()["id"])
    processed = await http.post(
        f"{_api(workspace)}/document-intelligence/files/{file_id}/runs",
        headers=headers,
    )
    if processed.status_code != 201 or processed.json().get("status") != "completed":
        raise RuntimeError(
            f"Processing failed ({processed.status_code}): {processed.text}"
        )
    return file_id


async def _seed_workspace(
    http: httpx.AsyncClient, workspace: UUID, count: int
) -> list[str]:
    files: list[str] = []
    for index in range(count):
        files.append(await _upload_document(http, workspace, index))
    return files


def _measure_retrieval(
    app: Any,
    settings: Settings,
    workspace: UUID,
    *,
    samples: int,
) -> dict[str, object]:
    principal = Principal(
        user_id=settings.dev_user_id,
        workspace_id=workspace,
        display_name=settings.dev_user_name,
        role=cast(WorkspaceRole, settings.dev_user_role),
        auth_mode="dev",
    )
    latencies: list[float] = []
    context_latencies: list[float] = []
    evidence_counts: list[int] = []
    context_chars_used: list[int] = []
    context_bytes: list[int] = []
    for _ in range(samples):
        with session_scope(app, principal) as session:
            started = time.perf_counter()
            evidence = retrieve_evidence(
                QUESTION,
                workspace=workspace,
                principal=principal,
                session=session,
                settings=settings,
                conversation_documents=(),
            )
            latencies.append((time.perf_counter() - started) * 1000.0)
            context_started = time.perf_counter()
            bounded = bounded_evidence(evidence, settings.assistant_context_chars)
            payload = json.dumps(
                [
                    {
                        "passageId": str(source.passage_id),
                        "documentId": str(source.document_id),
                        "title": source.title,
                        "page": source.page,
                        "section": source.section,
                        "chars": len(source.text),
                        "text": source.text,
                    }
                    for source in bounded
                ],
                ensure_ascii=False,
            ).encode("utf-8")
            context_latencies.append((time.perf_counter() - context_started) * 1000.0)
            evidence_counts.append(len(evidence))
            context_chars_used.append(sum(len(source.text) for source in bounded))
            context_bytes.append(len(payload))
    return {
        "retrievalMs": _stats(latencies),
        "contextAssemblyMs": _stats(context_latencies),
        "evidenceCounts": evidence_counts,
        "boundedContextChars": context_chars_used,
        "boundedContextBytes": context_bytes,
    }


async def _measure_http_ask(
    http: httpx.AsyncClient, workspace: UUID, title: str
) -> tuple[float, int, dict[str, Any]]:
    conversation_id = await _create_conversation(http, workspace, title)
    started = time.perf_counter()
    response = await http.post(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
        headers={**_headers(workspace), "Idempotency-Key": str(uuid4())},
        json={"question": QUESTION},
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    body = response.json()
    return elapsed_ms, response.status_code, body


async def _stream_answer(
    http: httpx.AsyncClient,
    workspace: UUID,
    conversation_id: str,
    question: str,
    *,
    key: str | None = None,
) -> dict[str, object]:
    started = time.perf_counter()
    first_delta_ms: float | None = None
    completed_ms: float | None = None
    status_code = 0
    events: list[str] = []
    deltas = 0
    error_detail: str | None = None
    terminal_status: str | None = None
    raw = ""
    accumulator = _SSEAccumulator()
    async with http.stream(
        "POST",
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages/stream",
        headers={
            **_headers(workspace),
            "Idempotency-Key": key or str(uuid4()),
        },
        json={"question": question},
    ) as response:
        status_code = response.status_code
        async for chunk in response.aiter_text():
            raw += chunk
            for name, data in accumulator.feed(chunk):
                events.append(name)
                now = time.perf_counter()
                if name == "delta":
                    deltas += 1
                    if first_delta_ms is None:
                        first_delta_ms = (now - started) * 1000.0
                elif name == "completed":
                    completed_ms = (now - started) * 1000.0
                    terminal_status = str(data.get("status", "completed"))
                elif name == "cancelled":
                    terminal_status = str(data.get("status", "cancelled"))
                elif name == "error":
                    error_detail = str(data.get("detail", ""))
    return {
        "statusCode": status_code,
        "events": events,
        "deltas": deltas,
        "firstDeltaMs": first_delta_ms,
        "completedMs": completed_ms,
        "terminalStatus": terminal_status,
        "errorDetail": error_detail,
        "raw": raw,
    }


async def _measure_concurrency(
    http: httpx.AsyncClient,
    workspace: UUID,
    *,
    concurrency: int,
    requests: int,
) -> dict[str, object]:
    semaphore = asyncio.Semaphore(concurrency)

    async def worker(index: int) -> tuple[int, float]:
        async with semaphore:
            elapsed_ms, status, body = await _measure_http_ask(
                http, workspace, f"Bench concurrency {index}"
            )
            citations = body.get("citations") if isinstance(body, dict) else None
            ok = (
                status == 201
                and isinstance(citations, list)
                and len(citations) >= 1
            )
            return (200 if ok else max(status, 500)), elapsed_ms

    wall_started = time.perf_counter()
    results = await asyncio.gather(*(worker(i) for i in range(requests)))
    wall_seconds = time.perf_counter() - wall_started
    latencies = [elapsed for _, elapsed in results]
    failures = sum(1 for status, _ in results if status != 200)
    return {
        "concurrency": concurrency,
        "requests": requests,
        "failures": failures,
        "wallSeconds": round(wall_seconds, 3),
        "requestsPerSecond": round(requests / wall_seconds, 2)
        if wall_seconds > 0
        else 0.0,
        "latencyMs": _stats(latencies),
    }


async def _measure_cancellation(
    http: httpx.AsyncClient,
    app: Any,
    workspace: UUID,
) -> dict[str, object]:
    provider = SlowBenchProvider()
    app.state.assistant_provider_override = provider
    try:
        conversation_id = await _create_conversation(
            http, workspace, "Bench cancellation"
        )
        request_id: str | None = None
        cancel_status: int | None = None
        cancel_latency_ms: float | None = None
        cancel_state: str | None = None
        events: list[str] = []
        terminal: str | None = None
        first_delta_ms: float | None = None
        started = time.perf_counter()
        accumulator = _SSEAccumulator()

        async with asyncio.timeout(15.0):
            async with http.stream(
                "POST",
                f"{_assistant(workspace)}/conversations/"
                f"{conversation_id}/messages/stream",
                headers={
                    **_headers(workspace),
                    "Idempotency-Key": str(uuid4()),
                },
                json={"question": QUESTION},
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise RuntimeError(
                        f"Streaming request failed: {response.status_code}"
                    )
                async for chunk in response.aiter_text():
                    for name, data in accumulator.feed(chunk):
                        events.append(name)
                        if name == "accepted":
                            request_id = str(data.get("requestId"))
                        elif name == "delta" and first_delta_ms is None:
                            first_delta_ms = (
                                time.perf_counter() - started
                            ) * 1000.0
                            if request_id is None:
                                raise RuntimeError("Missing request id before delta.")
                            cancel_started = time.perf_counter()
                            cancelled = await http.post(
                                f"{_assistant(workspace)}/conversations/"
                                f"{conversation_id}/messages/{request_id}/cancel",
                                headers=_headers(workspace),
                            )
                            cancel_latency_ms = (
                                time.perf_counter() - cancel_started
                            ) * 1000.0
                            cancel_status = cancelled.status_code
                            cancel_body = cancelled.json()
                            cancel_state = str(cancel_body.get("state"))
                        elif name in {"completed", "cancelled", "error"}:
                            terminal = name

        messages = await http.get(
            f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
            headers=_headers(workspace),
        )
        rows = messages.json()
        assistant_rows = [
            row for row in rows if isinstance(row, dict) and row.get("role") == "assistant"
        ]
        return {
            "cancelStatus": cancel_status,
            "cancelLatencyMs": (
                round(cancel_latency_ms, 3)
                if cancel_latency_ms is not None
                else None
            ),
            "cancelState": cancel_state,
            "firstDeltaMs": (
                round(first_delta_ms, 3) if first_delta_ms is not None else None
            ),
            "terminalEvent": terminal,
            "events": events,
            "messageStatus": (
                str(assistant_rows[0].get("status"))
                if assistant_rows
                else None
            ),
            "persistedMessages": len(rows),
            "providerStarted": provider.started.is_set(),
            "providerCancelled": provider.cancelled.wait(2.0),
        }
    finally:
        app.state.assistant_provider_override = None


async def _measure_failure_classification(
    http: httpx.AsyncClient,
    app: Any,
    workspace: UUID,
    *,
    attempts: int,
) -> dict[str, object]:
    app.state.assistant_provider_override = FailingBenchProvider()
    try:
        conversation_id = await _create_conversation(
            http, workspace, "Bench provider failure"
        )
        statuses: list[int] = []
        latencies: list[float] = []
        details: list[str] = []
        for _ in range(attempts):
            started = time.perf_counter()
            response = await http.post(
                f"{_assistant(workspace)}/conversations/"
                f"{conversation_id}/messages",
                headers={
                    **_headers(workspace),
                    "Idempotency-Key": str(uuid4()),
                },
                json={"question": QUESTION},
            )
            latencies.append((time.perf_counter() - started) * 1000.0)
            statuses.append(response.status_code)
            body = response.json()
            details.append(str(body.get("detail", "")))
        messages = await http.get(
            f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
            headers=_headers(workspace),
        )
        rows = messages.json()
        return {
            "attempts": attempts,
            "statuses": statuses,
            "classificationRate": sum(1 for code in statuses if code == 503)
            / attempts,
            "latencyMs": _stats(latencies),
            "details": details,
            "persistedMessages": len(rows),
        }
    finally:
        app.state.assistant_provider_override = None


async def _measure_interruption_and_retry(
    http: httpx.AsyncClient,
    app: Any,
    workspace: UUID,
) -> dict[str, object]:
    conversation_id = await _create_conversation(
        http, workspace, "Bench interruption"
    )
    key = str(uuid4())
    app.state.assistant_provider_override = InterruptingBenchProvider()
    try:
        interrupted = await _stream_answer(
            http, workspace, conversation_id, QUESTION, key=key
        )
    finally:
        app.state.assistant_provider_override = None
    after_failure = await http.get(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
        headers=_headers(workspace),
    )
    retry = await _stream_answer(
        http, workspace, conversation_id, QUESTION, key=key
    )
    after_retry = await http.get(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
        headers=_headers(workspace),
    )
    replay = await _stream_answer(
        http, workspace, conversation_id, QUESTION, key=key
    )
    after_replay = await http.get(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
        headers=_headers(workspace),
    )
    return {
        "interruptedStatusCode": interrupted["statusCode"],
        "interruptedEvents": interrupted["events"],
        "interruptedDeltas": interrupted["deltas"],
        "interruptedError": interrupted["errorDetail"],
        "messagesAfterFailure": len(after_failure.json()),
        "retryStatusCode": retry["statusCode"],
        "retryEvents": retry["events"],
        "retryTerminalStatus": retry["terminalStatus"],
        "messagesAfterRetry": len(after_retry.json()),
        "replayStatusCode": replay["statusCode"],
        "replayTerminalStatus": replay["terminalStatus"],
        "replayMatchesRetry": replay["raw"] == retry["raw"],
        "messagesAfterReplay": len(after_replay.json()),
    }


async def _run_measurements(
    app: Any,
    settings: Settings,
    options: BenchmarkOptions,
    base_url: str,
) -> dict[str, object]:
    async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as http:
        started = time.perf_counter()
        small_files = await _seed_workspace(
            http, options.workspace_small, options.small_documents
        )
        large_files = await _seed_workspace(
            http, options.workspace_large, options.large_documents
        )
        seeding_seconds = time.perf_counter() - started

        retrieval = {
            "small": _measure_retrieval(
                app, settings, options.workspace_small, samples=options.samples
            ),
            "large": _measure_retrieval(
                app, settings, options.workspace_large, samples=options.samples
            ),
        }

        http_ask_latencies: list[float] = []
        http_ask_ok = 0
        citation_counts: list[int] = []
        for index in range(options.samples):
            elapsed, status, body = await _measure_http_ask(
                http, options.workspace_small, f"Bench ask {index}"
            )
            http_ask_latencies.append(elapsed)
            citations = body.get("citations")
            if (
                status == 201
                and isinstance(citations, list)
                and len(citations) >= 1
                and body.get("status") == "completed"
            ):
                http_ask_ok += 1
            if isinstance(citations, list):
                citation_counts.append(len(citations))

        db_query: dict[str, object] = {}
        db_latency_ms = 0.0
        db_conversation = await _create_conversation(
            http, options.workspace_small, "Bench db query count"
        )
        with _measure_engine_queries(app.state.engine) as query_state:
            started_query = time.perf_counter()
            db_response = await http.post(
                f"{_assistant(options.workspace_small)}/conversations/"
                f"{db_conversation}/messages",
                headers={
                    **_headers(options.workspace_small),
                    "Idempotency-Key": str(uuid4()),
                },
                json={"question": QUESTION},
            )
            db_latency_ms = (time.perf_counter() - started_query) * 1000.0
        db_query = {
            "status": db_response.status_code,
            "queryCount": query_state["count"],
            "queryTimeMs": round(float(query_state["timeMs"]), 3),
            "requestLatencyMs": round(db_latency_ms, 3),
        }

        stream_first_delta: list[float] = []
        stream_completed: list[float] = []
        stream_deltas: list[int] = []
        stream_terminals: list[str | None] = []
        for index in range(options.samples):
            conversation_id = await _create_conversation(
                http, options.workspace_small, f"Bench stream {index}"
            )
            streamed = await _stream_answer(
                http, options.workspace_small, conversation_id, QUESTION
            )
            if streamed["firstDeltaMs"] is not None:
                stream_first_delta.append(float(streamed["firstDeltaMs"]))
            if streamed["completedMs"] is not None:
                stream_completed.append(float(streamed["completedMs"]))
            stream_deltas.append(int(streamed["deltas"]))
            stream_terminals.append(
                cast(str | None, streamed["terminalStatus"])
            )

        long_conversation_id = await _create_conversation(
            http, options.workspace_small, "Bench long conversation"
        )
        turn_latencies: list[float] = []
        for _ in range(options.long_conversation_turns):
            response = await http.post(
                f"{_assistant(options.workspace_small)}/conversations/"
                f"{long_conversation_id}/messages",
                headers={
                    **_headers(options.workspace_small),
                    "Idempotency-Key": str(uuid4()),
                },
                json={"question": QUESTION},
            )
            if response.status_code != 201:
                raise RuntimeError(f"Long conversation turn failed: {response.text}")
        with _measure_engine_queries(app.state.engine) as long_query_state:
            started_turn = time.perf_counter()
            final_turn = await http.post(
                f"{_assistant(options.workspace_small)}/conversations/"
                f"{long_conversation_id}/messages",
                headers={
                    **_headers(options.workspace_small),
                    "Idempotency-Key": str(uuid4()),
                },
                json={"question": QUESTION},
            )
            final_turn_latency = (time.perf_counter() - started_turn) * 1000.0
        if final_turn.status_code != 201:
            raise RuntimeError(f"Long conversation final turn failed: {final_turn.text}")
        # Record per-turn timing outside the final measurement using one
        # additional request group is unnecessary; the prior turns are already
        # persisted. Report the final turn with its query count.
        turn_latencies.append(final_turn_latency)
        long_messages = await http.get(
            f"{_assistant(options.workspace_small)}/conversations/"
            f"{long_conversation_id}/messages?limit=100",
            headers=_headers(options.workspace_small),
        )
        long_history_count = len(long_messages.json())

        concurrency = await _measure_concurrency(
            http,
            options.workspace_large,
            concurrency=options.concurrency,
            requests=options.concurrent_requests,
        )

        cancellation = await _measure_cancellation(
            http, app, options.workspace_small
        )
        failures = await _measure_failure_classification(
            http,
            app,
            options.workspace_small,
            attempts=options.failure_attempts,
        )
        interruption = await _measure_interruption_and_retry(
            http, app, options.workspace_small
        )

        return {
            "seeding": {
                "seconds": round(seeding_seconds, 3),
                "smallDocuments": len(small_files),
                "largeDocuments": len(large_files),
            },
            "retrieval": retrieval,
            "httpAsk": {
                "samples": options.samples,
                "succeeded": http_ask_ok,
                "citationCounts": citation_counts,
                "latencyMs": _stats(http_ask_latencies),
            },
            "database": db_query,
            "streaming": {
                "samples": options.samples,
                "firstDeltaMs": _stats(stream_first_delta),
                "completedMs": _stats(stream_completed),
                "deltaCounts": stream_deltas,
                "terminalStatuses": stream_terminals,
            },
            "longConversation": {
                "priorTurns": options.long_conversation_turns,
                "finalTurnLatencyMs": round(final_turn_latency, 3),
                "finalTurnQueryCount": long_query_state["count"],
                "finalTurnQueryTimeMs": round(
                    float(long_query_state["timeMs"]), 3
                ),
                "historyMessages": long_history_count,
            },
            "concurrency": concurrency,
            "cancellation": cancellation,
            "providerFailure": failures,
            "interruptionAndRetry": interruption,
        }


def _build_checks(metrics: dict[str, object]) -> dict[str, dict[str, object]]:
    checks: dict[str, dict[str, object]] = {}

    def add(name: str, passed: bool, detail: str) -> None:
        checks[name] = {"passed": bool(passed), "detail": detail}

    retrieval = cast(dict[str, Any], metrics["retrieval"])
    small_counts = [int(v) for v in retrieval["small"]["evidenceCounts"]]
    large_counts = [int(v) for v in retrieval["large"]["evidenceCounts"]]
    add(
        "retrieval_returns_evidence",
        all(count > 0 for count in small_counts + large_counts),
        "Every direct retrieval sample returned bounded source evidence.",
    )

    http_ask = cast(dict[str, Any], metrics["httpAsk"])
    add(
        "http_ask_grounded",
        http_ask["succeeded"] == http_ask["samples"]
        and all(count >= 1 for count in http_ask["citationCounts"]),
        "Every full HTTP question returned a completed answer with citations.",
    )

    database = cast(dict[str, Any], metrics["database"])
    add(
        "database_queries_counted",
        database["status"] == 201 and int(database["queryCount"]) > 0,
        "One full HTTP answer executed counted SQL statements.",
    )

    streaming = cast(dict[str, Any], metrics["streaming"])
    delta_counts = [int(v) for v in streaming["deltaCounts"]]
    terminals = list(streaming["terminalStatuses"])
    first_delta = cast(dict[str, Any], streaming["firstDeltaMs"])
    completed = cast(dict[str, Any], streaming["completedMs"])
    add(
        "streaming_progressive_completion",
        all(count > 1 for count in delta_counts)
        and all(status == "completed" for status in terminals)
        and int(completed["count"]) == int(streaming["samples"])
        and float(first_delta["maxMs"]) <= float(completed["maxMs"])
        and float(first_delta["meanMs"]) < float(completed["meanMs"]),
        "Streaming produced incremental unverified deltas before verified completion.",
    )

    long_conv = cast(dict[str, Any], metrics["longConversation"])
    add(
        "long_conversation_history",
        int(long_conv["historyMessages"])
        == 2 * (int(long_conv["priorTurns"]) + 1),
        "Long conversation persisted each prior turn and answered the final turn.",
    )

    concurrency = cast(dict[str, Any], metrics["concurrency"])
    add(
        "concurrent_requests_succeed",
        int(concurrency["failures"]) == 0
        and int(concurrency["requests"]) >= int(concurrency["concurrency"]),
        "All concurrent grounded requests succeeded.",
    )

    cancellation = cast(dict[str, Any], metrics["cancellation"])
    cancel_events = list(cancellation["events"])
    add(
        "cancellation_terminates_generation",
        cancellation["providerStarted"] is True
        and cancellation["providerCancelled"] is True
        and cancellation["cancelState"] == "cancelled"
        and cancellation["terminalEvent"] == "cancelled"
        and "cancelled" in cancel_events
        and "completed" not in cancel_events
        and cancellation["messageStatus"] == "cancelled"
        and cancellation["cancelLatencyMs"] is not None
        and float(cancellation["cancelLatencyMs"]) < 3000.0
        and int(cancellation["persistedMessages"]) == 2,
        "Cancel endpoint stopped the slow provider and persisted only the cancelled turn.",
    )

    failure = cast(dict[str, Any], metrics["providerFailure"])
    add(
        "provider_failure_classified",
        list(failure["statuses"])
        == [503] * int(failure["attempts"])
        and float(failure["classificationRate"]) == 1.0
        and int(failure["persistedMessages"]) == 0,
        "Provider failures returned classified 503 responses without persisted messages.",
    )

    interrupted = cast(dict[str, Any], metrics["interruptionAndRetry"])
    add(
        "interruption_retry_idempotent",
        "error" in list(interrupted["interruptedEvents"])
        and "completed" not in list(interrupted["interruptedEvents"])
        and int(interrupted["messagesAfterFailure"]) == 0
        and interrupted["retryStatusCode"] == 200
        and interrupted["retryTerminalStatus"] == "completed"
        and int(interrupted["messagesAfterRetry"]) == 2
        and interrupted["replayStatusCode"] == 200
        and interrupted["replayMatchesRetry"] is True
        and int(interrupted["messagesAfterReplay"]) == 2,
        "Interrupted stream persisted nothing; same-key retry completed and replayed identically.",
    )

    return checks


def run_benchmark(options: BenchmarkOptions) -> dict[str, object]:
    """Run the full benchmark against a disposable loopback PostgreSQL database."""
    _assert_local_database(options.database_url)
    options.storage_root.mkdir(parents=True, exist_ok=True)
    settings = _settings_for(options)
    resolver = _BenchResolver(
        settings, (options.workspace_small, options.workspace_large)
    )
    app = create_app(settings, principal_resolver=resolver)
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=0,
        log_level="critical",
        log_config=None,
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        name="assistant-benchmark-server",
        daemon=True,
    )
    started_at = datetime.now(UTC)
    started = time.perf_counter()
    thread.start()
    try:
        deadline = time.monotonic() + 15.0
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            raise RuntimeError("Benchmark loopback server did not start.")
        port = int(server.servers[0].sockets[0].getsockname()[1])
        metrics = asyncio.run(
            _run_measurements(
                app,
                settings,
                options,
                f"http://127.0.0.1:{port}",
            )
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10.0)
        app.state.engine.dispose()

    checks = _build_checks(metrics)
    return {
        "benchmark": "ask-researchos",
        "measuredAt": started_at.isoformat().replace("+00:00", "Z"),
        "durationSeconds": round(time.perf_counter() - started, 3),
        "environment": {
            "mode": "loopback-in-process",
            "transport": "uvicorn 127.0.0.1 + httpx.AsyncClient",
            "database": _safe_database_url(options.database_url),
            "provider": "local-extractive",
            "syntheticDocumentsOnly": True,
            "externalCallsMade": False,
            "note": (
                "In-process loopback measurements on a disposable database for "
                "regression only; not production latency."
            ),
        },
        "options": {
            **{
                key: value
                for key, value in asdict(options).items()
                if key
                not in {
                    "database_url",
                    "storage_root",
                    "workspace_small",
                    "workspace_large",
                }
            },
            "workspaceSmall": str(options.workspace_small),
            "workspaceLarge": str(options.workspace_large),
        },
        "metrics": metrics,
        "checks": checks,
        "passed": all(bool(item["passed"]) for item in checks.values()),
        "limitations": [
            "Single-machine loopback timings include no production network, "
            "reverse proxy or multi-tenant load.",
            "The deterministic local extractive provider is used for latency "
            "measurements; live generative model latency is not measured.",
            "Database timings reflect the disposable local PostgreSQL instance "
            "configured for this run.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark Ask ResearchOS over a loopback server and disposable "
            "local PostgreSQL database using synthetic documents only."
        )
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("RESEARCHOS_TEST_DATABASE_URL")
        or DEFAULT_DATABASE_URL,
        help="Loopback disposable PostgreSQL URL (never a production database).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional path to write the JSON report.",
    )
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--small-documents", type=int, default=4)
    parser.add_argument("--large-documents", type=int, default=24)
    parser.add_argument("--long-conversation-turns", type=int, default=12)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--concurrent-requests", type=int, default=8)
    args = parser.parse_args(argv)
    if args.samples < 1 or args.small_documents < 1 or args.large_documents < 1:
        parser.error("samples and document counts must be positive")
    if args.long_conversation_turns < 1 or args.concurrency < 1:
        parser.error("conversation turns and concurrency must be positive")
    if args.concurrent_requests < args.concurrency:
        parser.error("--concurrent-requests must be >= --concurrency")

    storage_root = Path(tempfile.mkdtemp(prefix="researchos-assistant-benchmark-"))
    options = BenchmarkOptions(
        database_url=args.database_url,
        storage_root=storage_root,
        small_documents=args.small_documents,
        large_documents=args.large_documents,
        samples=args.samples,
        long_conversation_turns=args.long_conversation_turns,
        concurrency=args.concurrency,
        concurrent_requests=args.concurrent_requests,
    )
    try:
        report = run_benchmark(options)
    finally:
        shutil.rmtree(storage_root, ignore_errors=True)
    serialized = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)
    return 0 if report.get("passed") is True else 1


__all__ = [
    "BenchmarkOptions",
    "DEFAULT_DATABASE_URL",
    "QUESTION",
    "main",
    "run_benchmark",
]

if __name__ == "__main__":
    raise SystemExit(main())
