"""Deterministic qualification tests for the OpenAI-compatible assistant provider."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from app.assistant.http_provider import CompatibleProvider, compatible_provider
from app.core.errors import AppError

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import qualify_assistant_provider as qual  # noqa: E402

REQUIRED_CHECKS = {
    "valid_grounded_request",
    "streaming_deltas_and_completion",
    "invalid_credentials_rejected",
    "timeout_classified",
    "unavailable_classified",
    "malformed_response_rejected",
    "rate_limit_retried",
    "interrupted_stream_rejected",
    "cancellation_stops_stream",
    "post_generation_citation_validation",
    "disclosure_gate_blocks_network",
    "endpoint_policy",
    "secret_redaction",
}


def test_deterministic_qualification_exercises_all_loopback_scenarios() -> None:
    report = qual.run_deterministic_qualification()
    assert report["summary"] == "qualified"
    assert report["provider"] == "openai-compatible"
    assert report["mode"] == "deterministic-mock"
    assert report["transport"] == "loopback-http"
    assert report["syntheticEvidenceOnly"] is True
    checks = report["checks"]
    assert isinstance(checks, dict)
    assert set(checks) >= REQUIRED_CHECKS
    for name in REQUIRED_CHECKS:
        assert checks[name]["passed"] is True, f"{name}: {checks[name]}"

    observations = {
        name: checks[name].get("observations", {}) for name in REQUIRED_CHECKS
    }
    assert observations["valid_grounded_request"]["requests"] == 1
    assert observations["valid_grounded_request"]["path"] == "/v1/chat/completions"
    assert observations["valid_grounded_request"]["citationQuoteMatches"] is True
    assert observations["streaming_deltas_and_completion"]["deltas"] > 1
    assert observations["streaming_deltas_and_completion"]["streamFlag"] is True
    assert observations["invalid_credentials_rejected"]["requests"] == 1
    assert observations["invalid_credentials_rejected"]["errorCode"] == "UNAVAILABLE"
    assert observations["timeout_classified"]["errorCode"] == "GATEWAY_TIMEOUT"
    assert observations["unavailable_classified"]["errorCode"] == "UNAVAILABLE"
    assert observations["malformed_response_rejected"]["requests"] == 1
    assert observations["rate_limit_retried"]["requests"] == 2
    assert observations["rate_limit_retried"]["statuses"] == [429, 200]
    assert observations["interrupted_stream_rejected"]["requests"] == 1
    assert observations["interrupted_stream_rejected"]["partialDeltas"] >= 1
    assert observations["cancellation_stops_stream"]["cancelled"] is True
    assert observations["cancellation_stops_stream"]["serverStreamStarted"] is True
    assert (
        observations["post_generation_citation_validation"][
            "fabricatedCitationRejected"
        ]
        is True
    )
    assert (
        observations["post_generation_citation_validation"]["unsupportedFiltered"]
        is True
    )
    assert observations["disclosure_gate_blocks_network"]["requests"] == 0
    assert observations["endpoint_policy"]["requests"] == 0
    assert observations["secret_redaction"]["secretExposed"] is False

    live = report["liveQualification"]
    assert isinstance(live, dict)
    assert live["status"] in {"pending_approval", "pending_configuration"}
    assert live["externalCallsMade"] is False
    assert live["approved"] is False

    serialized = json.dumps(report, sort_keys=True)
    assert qual.TEST_TOKEN not in serialized


def test_disclosure_disabled_prevents_network_calls_to_real_loopback_server() -> None:
    with qual.mock_provider_endpoint("valid") as endpoint:
        with pytest.raises(AppError, match="disabled"):
            compatible_provider(
                qual.settings_for_endpoint(
                    endpoint.base_url, external_evidence_allowed=False
                )
            )
        assert endpoint.state.requests == []

        provider = CompatibleProvider(
            endpoint=endpoint.base_url,
            model="qualify-model",
            token=qual.TEST_TOKEN,
            timeout=0.5,
            max_tokens=300,
            retries=0,
            max_response_bytes=262_144,
            backoff_seconds=0.0,
            external_evidence_allowed=False,
        )
        with pytest.raises(AppError, match="disabled"):
            asyncio.run(provider.generate(qual.synthetic_request()))
        assert endpoint.state.requests == []


def test_loopback_endpoint_receives_real_requests_and_secret_is_redacted() -> None:
    with qual.mock_provider_endpoint("valid") as endpoint:
        settings = qual.settings_for_endpoint(endpoint.base_url)
        provider = compatible_provider(settings)
        result = asyncio.run(provider.generate(qual.synthetic_request()))
        assert len(endpoint.state.requests) == 1
        request = endpoint.state.requests[0]
        assert request["path"] == "/v1/chat/completions"
        assert request["authorizationMatches"] is True
        assert request["authorizationPresent"] is True
        payload = request["payload"]
        assert isinstance(payload, dict)
        assert payload["model"] == "qualify-model"
        assert payload["messages"]
        assert qual.TEST_TOKEN not in json.dumps(payload)
        assert result.output.citations[0].quote == qual.synthetic_evidence()[0].text
        assert qual.TEST_TOKEN not in repr(provider)
        assert qual.TEST_TOKEN not in str(provider)


def test_live_qualification_status_requires_explicit_approval_and_never_prints_secrets() -> (
    None
):
    empty = qual.live_qualification_status({})
    assert empty["status"] == "pending_approval"
    assert empty["approved"] is False
    assert empty["externalCallsMade"] is False

    configured_without_approval = {
        "RESEARCHOS_ASSISTANT_BASE_URL": "https://provider.example/v1",
        "RESEARCHOS_ASSISTANT_MODEL": "test-model",
        "RESEARCHOS_ASSISTANT_API_KEY": "super-secret-live-key",
    }
    pending = qual.live_qualification_status(configured_without_approval)
    assert pending["status"] == "pending_approval"
    assert pending["approved"] is False
    assert "super-secret-live-key" not in json.dumps(pending)

    approved_incomplete = {
        "RESEARCHOS_LIVE_QUALIFICATION_APPROVED": "1",
        "RESEARCHOS_ASSISTANT_BASE_URL": "https://provider.example/v1",
    }
    incomplete = qual.live_qualification_status(approved_incomplete)
    assert incomplete["status"] == "pending_configuration"
    assert "RESEARCHOS_ASSISTANT_MODEL" in incomplete["missing"]
    assert "RESEARCHOS_ASSISTANT_API_KEY" in incomplete["missing"]

    ready_env = {
        **configured_without_approval,
        "RESEARCHOS_LIVE_QUALIFICATION_APPROVED": "1",
    }
    ready = qual.live_qualification_status(ready_env)
    assert ready["status"] == "ready"
    assert ready["externalCallsMade"] is False
    assert "super-secret-live-key" not in json.dumps(ready)

    pending_run = qual.run_live_qualification(configured_without_approval)
    assert pending_run["status"] == "pending_approval"
    assert pending_run["externalCallsMade"] is False
    assert "super-secret-live-key" not in json.dumps(pending_run)


def test_live_provider_qualification_guarded_by_explicit_environment() -> None:
    """Separate live qualification probe; opt-in and synthetic-data only."""
    if os.environ.get("RESEARCHOS_LIVE_QUALIFICATION_APPROVED") != "1":
        pytest.skip(
            "Live provider qualification requires explicit "
            "RESEARCHOS_LIVE_QUALIFICATION_APPROVED=1 approval."
        )
    report = qual.run_live_qualification()
    assert report["approved"] is True
    assert report["status"] in {"qualified", "failed", "pending_configuration"}
    serialized = json.dumps(report, sort_keys=True)
    for env_key in (
        "RESEARCHOS_ASSISTANT_API_KEY",
        "OPENAI_API_KEY",
    ):
        secret = os.environ.get(env_key)
        if secret:
            assert secret not in serialized
