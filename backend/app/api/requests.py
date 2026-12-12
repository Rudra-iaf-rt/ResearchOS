"""Strict request models for server-owned fields."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

SERVER_OWNED_FIELDS = frozenset(
    {
        "workspaceId",
        "workspace_id",
        "createdBy",
        "created_by",
        "createdAt",
        "created_at",
        "updatedBy",
        "updated_by",
        "updatedAt",
        "updated_at",
        "version",
        "deletedAt",
        "deleted_at",
        "deletedBy",
        "deleted_by",
    }
)


class StrictRequestModel(BaseModel):
    """Base for write DTOs.

    Unknown fields are rejected. Server-owned fields are rejected even if a DTO
    accidentally declares one; the server derives these values from the
    principal and the database.
    """

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _reject_server_owned_fields(cls, data: Any) -> Any:
        if isinstance(data, Mapping):
            rejected = sorted(SERVER_OWNED_FIELDS.intersection(data))
            if rejected:
                raise ValueError(
                    "Fields are server-owned and must not be supplied: " + ", ".join(rejected)
                )
        return data


__all__ = ["SERVER_OWNED_FIELDS", "StrictRequestModel"]
