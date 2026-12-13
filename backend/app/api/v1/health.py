"""Operational endpoints: liveness and database readiness."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.core.config import Settings
from app.core.errors import PROBLEM_CONTENT_TYPE, ErrorCode, ProblemDetail, problem_response
from app.core.metrics import increment
from app.schemas.health import ComponentHealth, HealthResponse, ReadinessResponse

logger = logging.getLogger("researchos.health")

router = APIRouter(tags=["Operations"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness probe",
    description=(
        "Reports that the API process is running. It intentionally performs no "
        "database or network calls; use /readiness for dependency checks."
    ),
)
def health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    return HealthResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment.value,
    )


@router.get(
    "/readiness",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description="Checks the PostgreSQL connection. Returns 503 problem+json when unavailable.",
    responses={
        503: {
            "model": ProblemDetail,
            "description": "A required dependency is unavailable.",
            "content": {PROBLEM_CONTENT_TYPE: {}},
        }
    },
)
def readiness(request: Request) -> Response:
    probe: Callable[[], float] = request.app.state.db_probe
    try:
        latency_ms = probe()
    except Exception as exc:
        if isinstance(exc, PoolTimeoutError):
            increment("database_pool_timeouts")
        logger.warning("readiness_probe_failed", exc_info=True)
        return problem_response(
            status_code=503,
            code=ErrorCode.UNAVAILABLE,
            detail="The database is unavailable.",
            instance=request.url.path,
        )

    payload = ReadinessResponse(
        checks={"database": ComponentHealth(status="up", latency_ms=round(latency_ms, 3))}
    )
    return JSONResponse(status_code=200, content=payload.model_dump(by_alias=True))


__all__ = ["router"]
