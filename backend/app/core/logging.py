"""Structured logging with request correlation and secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from typing import Any

from app.core.config import Settings
from app.core.tracing import TRACE_CONTEXT

REQUEST_ID_CONTEXT: ContextVar[str | None] = ContextVar("request_id", default=None)

REDACTED = "[REDACTED]"

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "credential",
    "private_key",
    "session",
)

# ``postgresql+psycopg://user:password@host`` -> credentials removed.
_URL_CREDENTIALS = re.compile(r"(?P<scheme>[a-zA-Z0-9+.-]+://)[^@\s/]+@")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*")

_RESERVED_LOG_RECORD_KEYS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def current_request_id() -> str | None:
    """Return the request id bound to the current context, if any."""
    return REQUEST_ID_CONTEXT.get()


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def redact_text(value: str) -> str:
    """Remove credentials and bearer tokens from free-form text."""
    without_url_credentials = _URL_CREDENTIALS.sub(r"\g<scheme>[REDACTED]@", value)
    return _BEARER.sub("Bearer [REDACTED]", without_url_credentials)


def redact(value: Any, *, key: str | None = None, depth: int = 0) -> Any:
    """Recursively redact sensitive mapping keys and credential strings."""
    if depth > 8:
        return "[TRUNCATED]"
    if key is not None and _is_sensitive_key(key):
        return REDACTED
    if isinstance(value, dict):
        return {
            str(item_key): redact(item_value, key=str(item_key), depth=depth + 1)
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [redact(item, depth=depth + 1) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    return value


class JsonFormatter(logging.Formatter):
    """Render one JSON object per log line."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }

        request_id = current_request_id() or getattr(record, "request_id", None)
        if request_id:
            payload["requestId"] = request_id

        trace = TRACE_CONTEXT.get()
        if trace:
            payload["traceId"] = trace.trace_id
            payload["spanId"] = trace.span_id
            if trace.parent_id:
                payload["parentSpanId"] = trace.parent_id

        for extra_key, extra_value in record.__dict__.items():
            if extra_key in _RESERVED_LOG_RECORD_KEYS or extra_key.startswith("_"):
                continue
            if extra_key in payload:
                continue
            payload[extra_key] = redact(extra_value, key=extra_key)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    """Human-readable formatter for local development."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-8s %(name)s [%(request_id)s] %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        record.request_id = current_request_id() or "-"
        trace = TRACE_CONTEXT.get()
        message = redact_text(super().format(record))
        return f"{message} traceId={trace.trace_id} spanId={trace.span_id}" if trace else message


def configure_logging(settings: Settings) -> None:
    """Install the process-wide logging configuration.

    Safe to call more than once (tests, multiple app factories): existing
    handlers are replaced instead of duplicated.
    """
    formatter: logging.Formatter = (
        JsonFormatter() if settings.log_format == "json" else ConsoleFormatter()
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    # Uvicorn installs its own handlers before importing the app. Route its
    # records through the same structured handler to keep one log format.
    for logger_name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(logger_name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    logging.getLogger("uvicorn.access").handlers = []
    logging.getLogger("uvicorn.access").propagate = False
