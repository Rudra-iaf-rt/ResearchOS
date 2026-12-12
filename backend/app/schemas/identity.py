"""Identity response models."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.identity.roles import WorkspaceRole


class PrincipalResponse(BaseModel):
    """The server-resolved principal and active workspace."""

    model_config = ConfigDict(populate_by_name=True)

    user_id: UUID = Field(serialization_alias="userId")
    workspace_id: UUID = Field(serialization_alias="workspaceId")
    display_name: str = Field(serialization_alias="displayName")
    role: WorkspaceRole
    auth_mode: Literal["dev"] = Field(serialization_alias="authMode")


__all__ = ["PrincipalResponse"]
