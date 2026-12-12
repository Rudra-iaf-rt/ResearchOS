"""Structured log formatting and secret redaction."""

from __future__ import annotations

import json
import logging

from app.core.config import Settings
from app.core.logging import (
    REDACTED,
    REQUEST_ID_CONTEXT,
    JsonFormatter,
    configure_logging,
    redact,
    redact_text,
)


def _record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="researchos.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_includes_request_id_and_extra_fields() -> None:
    token = REQUEST_ID_CONTEXT.set("req_0123456789abcdef")
    try:
        payload = json.loads(JsonFormatter().format(_record("started", http={"status": 200})))
    finally:
        REQUEST_ID_CONTEXT.reset(token)

    assert payload["level"] == "INFO"
    assert payload["logger"] == "researchos.test"
    assert payload["requestId"] == "req_0123456789abcdef"
    assert payload["http"] == {"status": 200}
    assert payload["timestamp"]


def test_sensitive_keys_are_redacted_recursively() -> None:
    redacted = redact(
        {
            "api_key": "ros_live_abc",
            "nested": {"password": "hunter2", "safe": "value"},
            "items": [{"secret": "x"}],
        }
    )

    assert redacted["api_key"] == REDACTED
    assert redacted["nested"]["password"] == REDACTED
    assert redacted["nested"]["safe"] == "value"
    assert redacted["items"][0]["secret"] == REDACTED


def test_credentials_and_bearer_tokens_are_removed_from_text() -> None:
    text = (
        "db postgresql+psycopg://user:supersecret@localhost:5432/researchos auth Bearer abc.def.ghi"
    )

    cleaned = redact_text(text)

    assert "supersecret" not in cleaned
    assert "abc.def.ghi" not in cleaned
    assert "postgresql+psycopg://[REDACTED]@localhost:5432/researchos" in cleaned
    assert "Bearer [REDACTED]" in cleaned


def test_json_formatter_redacts_extra_and_message() -> None:
    token = REQUEST_ID_CONTEXT.set("req_0123456789abcdef")
    try:
        payload = json.loads(
            JsonFormatter().format(
                _record(
                    "connecting to postgresql://user:password@db/researchos",
                    token="abc",
                )
            )
        )
    finally:
        REQUEST_ID_CONTEXT.reset(token)

    assert payload["token"] == REDACTED
    assert "password" not in payload["message"]


def test_configure_logging_is_idempotent() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        log_level="WARNING",
        log_format="json",
    )

    configure_logging(settings)
    configure_logging(settings)

    root = logging.getLogger()
    assert root.level == logging.WARNING
    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0].formatter, JsonFormatter)
