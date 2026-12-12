"""Identity introspection endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.errors import PROBLEM_CONTENT_TYPE, ProblemDetail
from app.identity.principal import Principal
from app.identity.tenancy import get_principal
from app.schemas.identity import PrincipalResponse

router = APIRouter(tags=["Identity"])


@router.get(
    "/me",
    response_model=PrincipalResponse,
    summary="Resolve the authenticated principal",
    description=(
        "Returns the server-resolved user and active workspace. The development "
        "principal is available only when explicitly enabled outside production; "
        "production requires a real identity provider."
    ),
    responses={
        401: {
            "model": ProblemDetail,
            "description": "Authentication is required.",
            "content": {PROBLEM_CONTENT_TYPE: {}},
        },
        404: {
            "model": ProblemDetail,
            "description": "The selected workspace is not available to this principal.",
            "content": {PROBLEM_CONTENT_TYPE: {}},
        },
    },
)
def me(principal: Principal = Depends(get_principal)) -> PrincipalResponse:
    return PrincipalResponse(
        user_id=principal.user_id,
        workspace_id=principal.workspace_id,
        display_name=principal.display_name,
        role=principal.role,
        auth_mode=principal.auth_mode,
    )


__all__ = ["router"]
