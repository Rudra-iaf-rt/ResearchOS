#!/usr/bin/env python
"""Deterministic qualification for the Ask ResearchOS generative provider.

The default qualification exercises the real OpenAI-compatible HTTP provider
(:class:`app.assistant.http_provider.CompatibleProvider`) against a loopback
mock OpenAI-compatible server using synthetic research passages. It covers:

* a valid grounded request and SSE streaming deltas,
* invalid credentials, timeout, unavailable, malformed JSON and rate limit retry,
* interrupted streaming and mid-stream task cancellation,
* post-generation citation/claim validation,
* the disclosure gate (no network request when external disclosure is disabled),
* endpoint policy and secret redaction.

No external provider is contacted unless live qualification is explicitly
approved and configured. The live status check never prints secret values.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.assistant.http_provider import CompatibleProvider, compatible_provider  # noqa: E402
from app.assistant.runtime import provider_status  # noqa: E402
from app.assistant.service import (  # noqa: E402
    DraftCitation,
    DraftClaim,
    Evidence,
    GenerationRequest,
    ProviderOutput,
)
from app.assistant.validation import validate_provider_output  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.errors import AppError, ErrorCode  # noqa: E402

TEST_TOKEN = "researchos-qualify-loopback-key"


def synthetic_evidence() -> tuple[Evidence, ...]:
    """Return two synthetic research passages; no real documents are used."""
    return (
        Evidence(
            passage_id=uuid4(),
            document_id=uuid4(),
            run_id=uuid4(),
            title="Quartz calibration report",
            page=1,
            section="Results",
            text=(
                "The quartz calibration sensor operated at 7 megahertz during "
                "trial one."
            ),
        ),
        Evidence(
            passage_id=uuid4(),
            document_id=uuid4(),
            run_id=uuid4(),
            title="Quartz calibration protocol",
            page=2,
            section="Methods",
            text="The calibration protocol used a sealed reference chamber.",
        ),
    )


def synthetic_request(evidence: tuple[Evidence, ...] | None = None) -> GenerationRequest:
    selected = evidence or synthetic_evidence()
    return GenerationRequest(
        question="What frequency did the quartz calibration sensor operate at during trial one?",
        evidence=selected,
        max_output_tokens=300,
    )


def settings_for_endpoint(
    base_url: str,
    *,
    token: str | None = TEST_TOKEN,
    timeout: float = 0.6,
    retries: int = 0,
    external_evidence_allowed: bool = True,
    model: str = "qualify-model",
) -> Settings:
    return Settings(
        _env_file=None,
        assistant_provider="http",
        assistant_base_url=base_url,
        assistant_model=model,
        assistant_api_key=token,
        assistant_external_evidence_allowed=external_evidence_allowed,
        assistant_timeout_seconds=timeout,
        assistant_max_output_tokens=300,
        assistant_retries=retries,
        assistant_retry_backoff_seconds=0.0,
        assistant_max_response_bytes=262_144,
    )


def _completion_content(payload: dict[str, Any]) -> str:
    messages = payload.get("messages")
    user: dict[str, Any] = {}
    if isinstance(messages, list):
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") == "user":
                user = message
                break
    context = json.loads(str(user.get("content") or "{}"))
    sources = context.get("sources") if isinstance(context, dict) else None
    if not isinstance(sources, list) or not sources:
        raise ValueError("mock provider received no sources")
    source = sources[0]
    ref = str(source.get("ref", "E1"))
    text = str(source["text"]).rstrip(".")
    structured = {
        "answer": f"{text} [{ref}].",
        "citations": [
            {
                "ref": ref,
                "passage_id": str(source["passage_id"]),
                "quote": str(source["text"]),
            }
        ],
        "claims": [
            {
                "text": str(source["text"]),
                "kind": "fact",
                "passage_ids": [ref],
            }
        ],
        "insufficient_evidence": False,
    }
    return json.dumps(structured)


def _fabricated_content() -> str:
    return json.dumps(
        {
            "answer": "The sensor was invented [E99].",
            "citations": [
                {
                    "ref": "E99",
                    "passage_id": "00000000-0000-4000-8000-000000000099",
                    "quote": "invented quotation not in any source",
                }
            ],
            "claims": [
                {
                    "text": "The sensor was invented",
                    "kind": "fact",
                    "passage_ids": ["E99"],
                }
            ],
            "insufficient_evidence": False,
        }
    )


@dataclass
class _MockState:
    mode: str
    token: str
    requests: list[dict[str, object]] = field(default_factory=list)
    statuses: list[int] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    stream_started: threading.Event = field(default_factory=threading.Event)

    def record(self, path: str, authorization: str | None, payload: object) -> None:
        with self.lock:
            # Never expose the credential beyond this internal request record.
            self.requests.append(
                {
                    "path": path,
                    "authorizationPresent": authorization is not None,
                    "authorizationMatches": authorization == f"Bearer {self.token}",
                    "payload": payload,
                }
            )

    def record_status(self, status: int) -> None:
        with self.lock:
            self.statuses.append(status)


@dataclass(frozen=True)
class MockEndpoint:
    base_url: str
    state: _MockState


class _MockHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], state: _MockState) -> None:
        self.state = state
        super().__init__(address, _MockHandler)  # type: ignore[arg-type]


class _MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server: _MockHTTPServer

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: object) -> None:
        state = self.server.state
        state.record_status(status)
        data = json.dumps(payload).encode("utf-8")
        with contextlib.suppress(OSError):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()

    def _start_sse(self) -> None:
        state = self.server.state
        state.record_status(200)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.flush()

    def _completion_payload(self, content: str) -> dict[str, object]:
        return {
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        }

    def _stream_content(self, content: str) -> None:
        self._start_sse()
        pieces = [content[index : index + 19] for index in range(0, len(content), 19)]
        try:
            for piece in pieces:
                line = "data: " + json.dumps(
                    {"choices": [{"delta": {"content": piece}}]}
                ) + "\n\n"
                self.wfile.write(line.encode("utf-8"))
                self.wfile.flush()
            final = "data: " + json.dumps(
                {
                    "choices": [{"delta": {}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 11,
                        "completion_tokens": 7,
                        "total_tokens": 18,
                    },
                }
            ) + "\n\n"
            self.wfile.write(final.encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except OSError:
            return

    def _slow_stream(self) -> None:
        self._start_sse()
        partial = '{"answer": "The quartz calibration sensor'
        line = "data: " + json.dumps(
            {"choices": [{"delta": {"content": partial}}]}
        ) + "\n\n"
        try:
            self.wfile.write(line.encode("utf-8"))
            self.wfile.flush()
            self.server.state.stream_started.set()
            for _ in range(15):
                time.sleep(0.04)
                self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except OSError:
            return

    def do_POST(self) -> None:  # noqa: N802
        state = self.server.state
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b""
        try:
            payload: Any = json.loads(raw) if raw else {}
        except ValueError:
            payload = {}
        authorization = self.headers.get("Authorization")
        state.record(self.path, authorization, payload)
        with state.lock:
            request_index = len(state.requests)
        if self.path != "/v1/chat/completions":
            self._send_json(404, {"error": {"message": "not found"}})
            return
        if authorization != f"Bearer {state.token}":
            self._send_json(401, {"error": {"message": "invalid credentials"}})
            return
        mode = state.mode
        if mode == "timeout":
            time.sleep(0.45)
            with contextlib.suppress(OSError):
                self._send_json(
                    200,
                    self._completion_payload(_completion_content(payload)),
                )
            return
        if mode == "unavailable":
            self._send_json(503, {"error": {"message": "unavailable"}})
            return
        if mode == "malformed":
            self._send_json(
                200, {"choices": [{"message": {"content": "not-valid-json"}}]}
            )
            return
        if mode == "rate_limit" and request_index == 1:
            self._send_json(429, {"error": {"message": "rate limit exceeded"}})
            return
        if mode == "interrupted":
            self._start_sse()
            try:
                # Send a partial structured answer then end the HTTP response
                # without finish_reason or [DONE].
                content = _completion_content(payload)
                line = "data: " + json.dumps(
                    {"choices": [{"delta": {"content": content[:45]}}]}
                ) + "\n\n"
                self.wfile.write(line.encode("utf-8"))
                self.wfile.flush()
            except OSError:
                return
            return
        if mode == "slow_stream":
            self._slow_stream()
            return
        content = (
            _fabricated_content()
            if mode == "fabricated"
            else _completion_content(payload)
        )
        if bool(payload.get("stream")):
            self._stream_content(content)
        else:
            self._send_json(200, self._completion_payload(content))


@contextmanager
def mock_provider_endpoint(
    mode: str = "valid", *, token: str = TEST_TOKEN
) -> Iterator[MockEndpoint]:
    """Run a real loopback HTTP mock OpenAI-compatible endpoint."""
    state = _MockState(mode=mode, token=token)
    server = _MockHTTPServer(("127.0.0.1", 0), state)
    host, port = server.server_address[:2]
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.02},
        name="assistant-qualify-mock",
        daemon=True,
    )
    thread.start()
    try:
        yield MockEndpoint(base_url=f"http://{host}:{port}/v1", state=state)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def live_qualification_status(
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Report whether explicitly approved live qualification may run."""
    source = os.environ if env is None else env
    approved = source.get("RESEARCHOS_LIVE_QUALIFICATION_APPROVED", "").strip() == "1"
    required = (
        "RESEARCHOS_ASSISTANT_BASE_URL",
        "RESEARCHOS_ASSISTANT_MODEL",
        "RESEARCHOS_ASSISTANT_API_KEY",
    )
    present = {key: bool(str(source.get(key, "")).strip()) for key in required}
    missing = [key for key, value in present.items() if not value]
    if not approved:
        status = "pending_approval"
    elif missing:
        status = "pending_configuration"
    else:
        status = "ready"
    return {
        "status": status,
        "approved": approved,
        "configurationPresent": present,
        "missing": missing,
        "externalCallsMade": False,
        "note": (
            "No external provider is called unless explicit live approval and "
            "configuration are present. Secret values are never printed."
        ),
    }


async def _run_live_probe(settings: Settings, evidence: tuple[Evidence, ...]) -> dict[str, object]:
    provider = compatible_provider(settings)
    request = synthetic_request(evidence)
    result = await provider.generate(request)
    validated = validate_provider_output(
        result.output, evidence, mode="generative"
    )
    passed = bool(
        validated.answer
        and validated.citations
        and not validated.insufficient_evidence
        and result.output.answer.strip()
    )
    return {
        "status": "qualified" if passed else "failed",
        "externalCallsMade": True,
        "checks": {
            "live_grounded_response": {
                "passed": passed,
                "detail": (
                    "Live provider returned structured output that passed local "
                    "citation and claim validation."
                    if passed
                    else "Live provider output did not pass citation validation."
                ),
            }
        },
    }


def run_live_qualification(
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Run live qualification only when explicitly approved and configured."""
    status = live_qualification_status(env)
    if status["status"] != "ready":
        return {
            "mode": "live",
            "status": str(status["status"]),
            "approved": status["approved"],
            "configurationPresent": status["configurationPresent"],
            "missing": status["missing"],
            "externalCallsMade": False,
            "note": status["note"],
        }
    source = os.environ if env is None else env
    overrides: dict[str, object] = {
        "assistant_provider": "http",
        "assistant_external_evidence_allowed": True,
        "assistant_base_url": source["RESEARCHOS_ASSISTANT_BASE_URL"],
        "assistant_model": source["RESEARCHOS_ASSISTANT_MODEL"],
        "assistant_api_key": source["RESEARCHOS_ASSISTANT_API_KEY"],
    }
    for env_key, field_name in (
        ("RESEARCHOS_ASSISTANT_TIMEOUT_SECONDS", "assistant_timeout_seconds"),
        ("RESEARCHOS_ASSISTANT_MAX_OUTPUT_TOKENS", "assistant_max_output_tokens"),
        ("RESEARCHOS_ASSISTANT_RETRIES", "assistant_retries"),
    ):
        if source.get(env_key, "").strip():
            overrides[field_name] = source[env_key]
    settings = Settings(_env_file=None, **overrides)
    evidence = synthetic_evidence()
    report = asyncio.run(_run_live_probe(settings, evidence))
    return {
        "mode": "live",
        "approved": True,
        "configurationPresent": status["configurationPresent"],
        **report,
    }


def _check(
    checks: dict[str, dict[str, object]],
    name: str,
    *,
    passed: bool,
    detail: str,
    observations: dict[str, object] | None = None,
) -> None:
    entry: dict[str, object] = {"passed": bool(passed), "detail": detail}
    if observations:
        entry["observations"] = observations
    checks[name] = entry


async def _run_deterministic_checks() -> dict[str, dict[str, object]]:
    checks: dict[str, dict[str, object]] = {}
    evidence = synthetic_evidence()
    request = synthetic_request(evidence)
    source = evidence[0]
    expected_ref = "E1"

    # 1. Valid request through the real provider to a real loopback server.
    with mock_provider_endpoint("valid") as endpoint:
        provider = compatible_provider(settings_for_endpoint(endpoint.base_url))
        result = await provider.generate(request)
        recorded = endpoint.state.requests
        payload = recorded[0]["payload"] if recorded else {}
        passed = bool(
            len(recorded) == 1
            and recorded[0]["path"] == "/v1/chat/completions"
            and recorded[0]["authorizationPresent"] is True
            and recorded[0]["authorizationMatches"] is True
            and isinstance(payload, dict)
            and payload.get("model") == "qualify-model"
            and payload.get("stream") is False
            and TEST_TOKEN not in json.dumps(payload)
            and result.model == "qualify-model"
            and result.usage.get("total_tokens") == 18
            and result.output.answer == f"{source.text.rstrip('.')} [{expected_ref}]."
            and len(result.output.citations) == 1
            and result.output.citations[0].quote == source.text
        )
        _check(
            checks,
            "valid_grounded_request",
            passed=passed,
            detail=(
                "Loopback OpenAI-compatible endpoint received one authorized request "
                "and returned cited structured output with token usage."
            ),
            observations={
                "requests": len(recorded),
                "path": recorded[0]["path"] if recorded else None,
                "model": result.model,
                "usage": result.usage,
                "citationQuoteMatches": bool(
                    result.output.citations
                    and result.output.citations[0].quote == source.text
                ),
            },
        )

    # 2. Streaming SSE deltas.
    with mock_provider_endpoint("valid") as endpoint:
        provider = compatible_provider(settings_for_endpoint(endpoint.base_url))
        deltas: list[str] = []

        async def emit(piece: str) -> None:
            deltas.append(piece)

        streamed = await provider.stream(request, emit)
        recorded = endpoint.state.requests
        stream_payload = recorded[0]["payload"] if recorded else {}
        passed = bool(
            len(recorded) == 1
            and isinstance(stream_payload, dict)
            and stream_payload.get("stream") is True
            and len(deltas) > 1
            and "".join(deltas) == streamed.output.answer
            and streamed.streamed_text == streamed.output.answer
            and streamed.usage.get("total_tokens") == 18
        )
        _check(
            checks,
            "streaming_deltas_and_completion",
            passed=passed,
            detail=(
                "Streaming response produced incremental answer deltas that match "
                "the validated structured answer and reported usage."
            ),
            observations={
                "deltas": len(deltas),
                "streamFlag": (
                    stream_payload.get("stream")
                    if isinstance(stream_payload, dict)
                    else None
                ),
                "usage": streamed.usage,
            },
        )

    # 3. Invalid credentials are rejected without retry.
    with mock_provider_endpoint("valid") as endpoint:
        try:
            bad_provider = compatible_provider(
                settings_for_endpoint(
                    endpoint.base_url, token="wrong-credential", retries=1
                )
            )
            await bad_provider.generate(request)
            rejected = False
            error_code = ""
            error_detail = ""
        except AppError as exc:
            rejected = (
                exc.code == ErrorCode.UNAVAILABLE and "credentials" in exc.detail
            )
            error_code = str(exc.code)
            error_detail = exc.detail
        _check(
            checks,
            "invalid_credentials_rejected",
            passed=bool(rejected and len(endpoint.state.requests) == 1),
            detail=(
                "Wrong credential returned a typed unavailable error and was not "
                "retried."
            ),
            observations={
                "requests": len(endpoint.state.requests),
                "errorCode": error_code,
                "errorDetail": error_detail,
            },
        )

    # 4. Timeout classification.
    with mock_provider_endpoint("timeout") as endpoint:
        timeout_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, timeout=0.12, retries=0)
        )
        try:
            await timeout_provider.generate(request)
            timed_out = False
            timeout_code = ""
        except AppError as exc:
            timed_out = exc.code == ErrorCode.GATEWAY_TIMEOUT and "timed out" in exc.detail
            timeout_code = str(exc.code)
        _check(
            checks,
            "timeout_classified",
            passed=bool(timed_out and len(endpoint.state.requests) == 1),
            detail="Slow loopback response produced a typed gateway-timeout error.",
            observations={
                "requests": len(endpoint.state.requests),
                "errorCode": timeout_code,
            },
        )

    # 5. Unavailable status classification.
    with mock_provider_endpoint("unavailable") as endpoint:
        unavailable_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, retries=0)
        )
        try:
            await unavailable_provider.generate(request)
            unavailable = False
            unavailable_code = ""
        except AppError as exc:
            unavailable = (
                exc.code == ErrorCode.UNAVAILABLE and "unavailable" in exc.detail
            )
            unavailable_code = str(exc.code)
        _check(
            checks,
            "unavailable_classified",
            passed=bool(unavailable and len(endpoint.state.requests) == 1),
            detail="HTTP 503 response produced a typed unavailable error.",
            observations={
                "requests": len(endpoint.state.requests),
                "errorCode": unavailable_code,
            },
        )

    # 6. Malformed provider response.
    with mock_provider_endpoint("malformed") as endpoint:
        malformed_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, retries=0)
        )
        try:
            await malformed_provider.generate(request)
            malformed_rejected = False
            malformed_code = ""
        except AppError as exc:
            malformed_rejected = (
                exc.code == ErrorCode.UNAVAILABLE and "invalid data" in exc.detail
            )
            malformed_code = str(exc.code)
        _check(
            checks,
            "malformed_response_rejected",
            passed=bool(
                malformed_rejected and len(endpoint.state.requests) == 1
            ),
            detail="Non-JSON structured output produced a typed invalid-data error.",
            observations={
                "requests": len(endpoint.state.requests),
                "errorCode": malformed_code,
            },
        )

    # 7. Rate limit 429 retry with backoff configured to zero.
    with mock_provider_endpoint("rate_limit") as endpoint:
        retry_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, retries=1)
        )
        retried = await retry_provider.generate(request)
        passed = bool(
            len(endpoint.state.requests) == 2
            and endpoint.state.statuses == [429, 200]
            and retried.output.citations
            and retried.usage.get("total_tokens") == 18
        )
        _check(
            checks,
            "rate_limit_retried",
            passed=passed,
            detail=(
                "The provider retried once after HTTP 429 and returned grounded "
                "structured output."
            ),
            observations={
                "requests": len(endpoint.state.requests),
                "statuses": list(endpoint.state.statuses),
            },
        )

    # 8. Interrupted stream (EOF before finish_reason/[DONE]).
    with mock_provider_endpoint("interrupted") as endpoint:
        interrupted_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, retries=1)
        )
        partial: list[str] = []

        async def collect(piece: str) -> None:
            partial.append(piece)

        try:
            await interrupted_provider.stream(request, collect)
            interrupted = False
            interrupted_code = ""
        except AppError as exc:
            interrupted = (
                exc.code == ErrorCode.UNAVAILABLE and "interrupted" in exc.detail
            )
            interrupted_code = str(exc.code)
        _check(
            checks,
            "interrupted_stream_rejected",
            passed=bool(interrupted and len(endpoint.state.requests) == 1),
            detail=(
                "A stream ending before finish_reason/[DONE] produced a typed "
                "interrupted-stream error and was not silently completed."
            ),
            observations={
                "requests": len(endpoint.state.requests),
                "partialDeltas": len(partial),
                "errorCode": interrupted_code,
            },
        )

    # 9. Cancellation during slow streaming response.
    with mock_provider_endpoint("slow_stream") as endpoint:
        slow_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, timeout=2.0, retries=0)
        )
        first_delta = asyncio.Event()
        keep_open = asyncio.Event()
        seen: list[str] = []

        async def blocking_emit(piece: str) -> None:
            seen.append(piece)
            first_delta.set()
            await keep_open.wait()

        task = asyncio.create_task(slow_provider.stream(request, blocking_emit))
        cancelled = False
        completed_unexpectedly = False
        try:
            await asyncio.wait_for(first_delta.wait(), timeout=2.0)
            if not task.done():
                task.cancel()
            try:
                await asyncio.wait_for(task, timeout=2.0)
                completed_unexpectedly = True
            except asyncio.CancelledError:
                cancelled = True
            except AppError:
                completed_unexpectedly = True
        except TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await task
        finally:
            keep_open.set()
        _check(
            checks,
            "cancellation_stops_stream",
            passed=bool(cancelled and not completed_unexpectedly and seen),
            detail=(
                "Cancelling the streaming task during a slow provider response "
                "propagated CancelledError and stopped further processing."
            ),
            observations={
                "observedDeltas": len(seen),
                "serverStreamStarted": endpoint.state.stream_started.is_set(),
                "cancelled": cancelled,
            },
        )

    # 10. Post-generation citation validation: fabricated ref rejected and
    # unsupported generative content filtered.
    with mock_provider_endpoint("fabricated") as endpoint:
        fabricated_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url, retries=0)
        )
        fabricated_result = await fabricated_provider.generate(request)
        try:
            validate_provider_output(
                fabricated_result.output, evidence, mode="generative"
            )
            fabricated_rejected = False
        except AppError as exc:
            fabricated_rejected = "unverifiable" in exc.detail
    mixed = ProviderOutput(
        answer=(
            f"{source.text.rstrip('.')} [{expected_ref}]. "
            f"The sensor was manufactured in 2099 [{expected_ref}]."
        ),
        citations=[
            DraftCitation(
                ref=expected_ref,
                passage_id=str(source.passage_id),
                quote=source.text,
            )
        ],
        claims=[
            DraftClaim(
                text=source.text,
                kind="fact",
                passage_ids=[expected_ref],
            ),
            DraftClaim(
                text="The sensor was manufactured in 2099",
                kind="fact",
                passage_ids=[expected_ref],
            ),
        ],
    )
    validated = validate_provider_output(mixed, evidence, mode="generative")
    unsupported_text = " ".join(
        str(item.get("text", "")) for item in validated.unsupported_claims
    )
    unsupported_filtered = bool(
        "2099" not in validated.answer
        and "2099" in unsupported_text
        and validated.rejected_claim_count >= 1
        and len(validated.citations) == 1
    )
    _check(
        checks,
        "post_generation_citation_validation",
        passed=bool(fabricated_rejected and unsupported_filtered),
        detail=(
            "Fabricated citation references were rejected and unsupported "
            "generative sentences/claims were excluded before persistence."
        ),
        observations={
            "fabricatedCitationRejected": fabricated_rejected,
            "unsupportedFiltered": unsupported_filtered,
            "rejectedClaims": validated.rejected_claim_count,
        },
    )

    # 11. Disclosure gate prevents any network call.
    with mock_provider_endpoint("valid") as endpoint:
        try:
            compatible_provider(
                settings_for_endpoint(
                    endpoint.base_url, external_evidence_allowed=False
                )
            )
            configuration_blocked = False
        except AppError as exc:
            configuration_blocked = "disabled" in exc.detail
        direct_blocked = False
        direct_provider = CompatibleProvider(
            endpoint=endpoint.base_url,
            model="qualify-model",
            token=TEST_TOKEN,
            timeout=0.5,
            max_tokens=300,
            retries=0,
            max_response_bytes=262_144,
            backoff_seconds=0.0,
            external_evidence_allowed=False,
        )
        try:
            await direct_provider.generate(request)
        except AppError as exc:
            direct_blocked = "disabled" in exc.detail
        _check(
            checks,
            "disclosure_gate_blocks_network",
            passed=bool(
                configuration_blocked
                and direct_blocked
                and len(endpoint.state.requests) == 0
            ),
            detail=(
                "With external evidence disclosure disabled, provider "
                "configuration and generation failed before any network call."
            ),
            observations={
                "requests": len(endpoint.state.requests),
                "configurationBlocked": configuration_blocked,
                "directCallBlocked": direct_blocked,
            },
        )

    # 12. Endpoint policy rejects insecure remote URLs and embedded credentials.
    with mock_provider_endpoint("valid") as endpoint:
        bad_endpoints = (
            "http://provider.example/v1",
            "https://user:pass@provider.example/v1",
            "https://provider.example/v1?token=1",
            "https://provider.example/v1#fragment",
        )
        rejected_all = True
        for bad in bad_endpoints:
            try:
                compatible_provider(
                    settings_for_endpoint(endpoint.base_url).model_copy(
                        update={"assistant_base_url": bad}
                    )
                )
                rejected_all = False
            except AppError as exc:
                if "invalid" not in exc.detail:
                    rejected_all = False
        _check(
            checks,
            "endpoint_policy",
            passed=bool(rejected_all and len(endpoint.state.requests) == 0),
            detail=(
                "Insecure remote HTTP endpoints, embedded URL credentials, query "
                "strings and fragments were rejected without network calls."
            ),
            observations={
                "requests": len(endpoint.state.requests),
                "rejectedCount": len(bad_endpoints) if rejected_all else 0,
            },
        )

    # 13. Secrets are not exposed via repr/status payloads.
    with mock_provider_endpoint("valid") as endpoint:
        secret_provider = compatible_provider(
            settings_for_endpoint(endpoint.base_url)
        )
        status_settings = settings_for_endpoint(endpoint.base_url)
        status = provider_status(SimpleNamespace(state=SimpleNamespace()), status_settings)
        serialized = json.dumps(status, default=str)
        exposed = bool(
            TEST_TOKEN in repr(secret_provider)
            or TEST_TOKEN in str(secret_provider)
            or TEST_TOKEN in serialized
        )
        _check(
            checks,
            "secret_redaction",
            passed=bool(not exposed and status.get("configured") is True),
            detail=(
                "Provider repr and safe provider status omit the configured API "
                "key while reporting provider identity."
            ),
            observations={
                "secretExposed": exposed,
                "provider": status.get("provider"),
                "configured": status.get("configured"),
            },
        )

    return checks


def run_deterministic_qualification() -> dict[str, object]:
    checks = asyncio.run(_run_deterministic_checks())
    passed = all(bool(item["passed"]) for item in checks.values())
    return {
        "provider": "openai-compatible",
        "mode": "deterministic-mock",
        "transport": "loopback-http",
        "syntheticEvidenceOnly": True,
        "checks": checks,
        "summary": "qualified" if passed else "failed",
        "liveQualification": live_qualification_status(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Qualify the Ask ResearchOS OpenAI-compatible provider against a "
            "loopback mock server or, only with explicit approval, a live endpoint."
        )
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help=(
            "Check explicit live-qualification approval/configuration; only call "
            "a configured external endpoint when RESEARCHOS_LIVE_QUALIFICATION_APPROVED=1."
        ),
    )
    args = parser.parse_args(argv)
    if args.live:
        report = run_live_qualification()
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report.get("status") == "qualified" else 2
    report = run_deterministic_qualification()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("summary") == "qualified" else 1


__all__ = [
    "MockEndpoint",
    "TEST_TOKEN",
    "compatible_provider",
    "live_qualification_status",
    "main",
    "mock_provider_endpoint",
    "run_deterministic_qualification",
    "run_live_qualification",
    "settings_for_endpoint",
    "synthetic_evidence",
    "synthetic_request",
]

if __name__ == "__main__":
    raise SystemExit(main())
