"""Health and readiness response models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Liveness payload; does not touch external dependencies."""

    status: Literal["ok"] = "ok"
    service: str
    version: str
    environment: str


class ComponentHealth(BaseModel):
    """Result of one readiness dependency check."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["up", "down"]
    latency_ms: float | None = Field(default=None, serialization_alias="latencyMs")


class ReadinessResponse(BaseModel):
    """Readiness payload when every dependency is available."""

    status: Literal["ready"] = "ready"
    checks: dict[str, ComponentHealth]
