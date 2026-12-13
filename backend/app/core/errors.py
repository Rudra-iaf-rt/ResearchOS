"""Stable API error codes and RFC 7807-style problem responses."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import current_request_id
from app.core.metrics import increment

logger = logging.getLogger("researchos.errors")

PROBLEM_BASE_URL = "https://api.researchos.example/problems"
PROBLEM_CONTENT_TYPE = "application/problem+json"


class ErrorCode(StrEnum):
    """Stable error codes from ``BACKEND_API_CONTRACT_PROPOSAL.md`` plus a few
    additive HTTP-semantic codes. Never rename an existing value."""

    BAD_REQUEST = "BAD_REQUEST"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    CONFLICT = "CONFLICT"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    IDEMPOTENCY_REPLAY_STALE = "IDEMPOTENCY_REPLAY_STALE"
    PRECONDITION_REQUIRED = "PRECONDITION_REQUIRED"
    GONE = "GONE"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL = "INTERNAL"
    UNAVAILABLE = "UNAVAILABLE"
    GATEWAY_TIMEOUT = "GATEWAY_TIMEOUT"


_DEFAULT_STATUS: dict[ErrorCode, int] = {
    ErrorCode.BAD_REQUEST: 400,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.CONFLICT: 409,
    ErrorCode.VERSION_CONFLICT: 409,
    ErrorCode.IDEMPOTENCY_KEY_REUSED: 409,
    ErrorCode.IDEMPOTENCY_REPLAY_STALE: 409,
    ErrorCode.PRECONDITION_REQUIRED: 428,
    ErrorCode.GONE: 410,
    ErrorCode.PAYLOAD_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: 415,
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INTERNAL: 500,
    ErrorCode.UNAVAILABLE: 503,
    ErrorCode.GATEWAY_TIMEOUT: 504,
}

_DEFAULT_TITLE: dict[ErrorCode, str] = {
    ErrorCode.BAD_REQUEST: "Bad request",
    ErrorCode.UNAUTHENTICATED: "Authentication required",
    ErrorCode.FORBIDDEN: "Forbidden",
    ErrorCode.NOT_FOUND: "Not found",
    ErrorCode.METHOD_NOT_ALLOWED: "Method not allowed",
    ErrorCode.CONFLICT: "Conflict",
    ErrorCode.VERSION_CONFLICT: "Version conflict",
    ErrorCode.IDEMPOTENCY_KEY_REUSED: "Idempotency key reused",
    ErrorCode.IDEMPOTENCY_REPLAY_STALE: "Stale idempotency replay",
    ErrorCode.PRECONDITION_REQUIRED: "Precondition required",
    ErrorCode.GONE: "Gone",
    ErrorCode.PAYLOAD_TOO_LARGE: "Payload too large",
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: "Unsupported media type",
    ErrorCode.VALIDATION_ERROR: "Validation failed",
    ErrorCode.RATE_LIMITED: "Rate limited",
    ErrorCode.INTERNAL: "Internal server error",
    ErrorCode.UNAVAILABLE: "Service unavailable",
    ErrorCode.GATEWAY_TIMEOUT: "Request timeout",
}

_STATUS_TO_CODE: dict[int, ErrorCode] = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.CONFLICT,
    410: ErrorCode.GONE,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: ErrorCode.VALIDATION_ERROR,
    428: ErrorCode.PRECONDITION_REQUIRED,
    429: ErrorCode.RATE_LIMITED,
    503: ErrorCode.UNAVAILABLE,
    504: ErrorCode.GATEWAY_TIMEOUT,
}


class FieldError(BaseModel):
    """A single field-level validation failure."""

    field: str
    code: str
    message: str


class ProblemDetail(BaseModel):
    """RFC 7807-style error document returned for every failure."""

    model_config = ConfigDict(populate_by_name=True)

    type: str
    title: str
    status: int
    code: str
    detail: str
    instance: str | None = None
    request_id: str = Field(alias="requestId")
    errors: list[FieldError] | None = None


class AppError(Exception):
    """Domain error carrying a stable code and HTTP status."""

    def __init__(
        self,
        code: ErrorCode,
        detail: str,
        *,
        title: str | None = None,
        status_code: int | None = None,
        errors: Sequence[FieldError] | None = None,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.title = title or _DEFAULT_TITLE[code]
        self.status_code = status_code or _DEFAULT_STATUS[code]
        self.errors = list(errors) if errors else None
        self.headers = dict(headers) if headers else {}
        self.extra = dict(extra) if extra else {}


def problem_response(
    *,
    status_code: int,
    code: ErrorCode,
    detail: str,
    title: str | None = None,
    instance: str | None = None,
    errors: Sequence[FieldError] | None = None,
    headers: Mapping[str, str] | None = None,
    request_id: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> JSONResponse:
    """Build a problem+json response without leaking internals."""
    payload: dict[str, Any] = {
        "type": f"{PROBLEM_BASE_URL}/{code.value.lower().replace('_', '-')}",
        "title": title or _DEFAULT_TITLE[code],
        "status": status_code,
        "code": code.value,
        "detail": detail,
        "requestId": request_id or current_request_id() or "req_unknown",
    }
    if instance:
        payload["instance"] = instance
    if errors:
        payload["errors"] = [error.model_dump() for error in errors]
    if extra:
        payload.update(extra)

    return JSONResponse(
        status_code=status_code,
        content=payload,
        media_type=PROBLEM_CONTENT_TYPE,
        headers=dict(headers) if headers else None,
    )


def _validation_field(location: Sequence[Any]) -> str:
    parts = [str(part) for part in location]
    if parts and parts[0] in {"body", "query", "path", "header", "cookie"}:
        parts = parts[1:]
    return ".".join(parts) if parts else "body"


def _validation_errors(exc: RequestValidationError) -> list[FieldError]:
    field_errors: list[FieldError] = []
    for error in exc.errors():
        location = error.get("loc", ())
        error_type = str(error.get("type", "invalid"))
        field_errors.append(
            FieldError(
                field=_validation_field(location),
                code=error_type.upper().replace(".", "_"),
                message=str(error.get("msg", "Invalid value.")),
            )
        )
    return field_errors


def _request_id(request: Request) -> str:
    state_request_id = getattr(request.state, "request_id", None)
    return str(state_request_id) if state_request_id else (current_request_id() or "req_unknown")


def _request_headers(request: Request, request_id: str) -> dict[str, str]:
    settings = request.app.state.settings
    header_name = getattr(settings, "request_id_header", "X-Request-Id")
    return {str(header_name): request_id}


def register_exception_handlers(app: FastAPI) -> None:
    """Register the single error boundary for the application."""

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = _request_id(request)
        headers = {**dict(exc.headers), **_request_headers(request, request_id)}
        return problem_response(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
            title=exc.title,
            instance=request.url.path,
            errors=exc.errors,
            headers=headers,
            request_id=request_id,
            extra=exc.extra,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = _request_id(request)
        return problem_response(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            detail="One or more fields are invalid.",
            instance=request.url.path,
            errors=_validation_errors(exc),
            headers=_request_headers(request, request_id),
            request_id=request_id,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_TO_CODE.get(exc.status_code)
        if code is None:
            code = ErrorCode.INTERNAL if exc.status_code >= 500 else ErrorCode.BAD_REQUEST
        if exc.status_code >= 500:
            detail = _DEFAULT_TITLE[code]
        else:
            detail = exc.detail if isinstance(exc.detail, str) else _DEFAULT_TITLE[code]
        request_id = _request_id(request)
        headers = {**dict(exc.headers or {}), **_request_headers(request, request_id)}
        return problem_response(
            status_code=exc.status_code,
            code=code,
            detail=detail,
            instance=request.url.path,
            headers=headers,
            request_id=request_id,
        )

    @app.exception_handler(PoolTimeoutError)
    async def _handle_pool_timeout(request: Request, exc: PoolTimeoutError) -> JSONResponse:
        increment("database_pool_timeouts")
        return problem_response(
            status_code=503,
            code=ErrorCode.UNAVAILABLE,
            detail="The database connection pool is temporarily exhausted.",
            instance=request.url.path,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        traceparent = getattr(request.state, "traceparent", None)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        logger.exception(
            "unhandled_exception",
            extra={
                "request_id": _request_id(request),
                "traceparent": traceparent,
                "http": {"method": request.method, "route": route},
            },
        )
        request_id = _request_id(request)
        headers = _request_headers(request, request_id)
        if isinstance(traceparent, str):
            headers["Traceparent"] = traceparent
        return problem_response(
            status_code=500,
            code=ErrorCode.INTERNAL,
            detail="An unexpected error occurred.",
            instance=request.url.path,
            headers=headers,
            request_id=request_id,
        )
