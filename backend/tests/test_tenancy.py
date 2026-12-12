"""Tenancy helpers and request-boundary validation."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

import pytest
from app.api.requests import SERVER_OWNED_FIELDS, StrictRequestModel
from app.core.config import DEFAULT_DEV_WORKSPACE_ID
from app.identity.tenancy import require_workspace
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-000000000004")


class _WriteModel(StrictRequestModel):
    title: str


def _app_with_workspace_scope(app_factory: Callable[..., FastAPI]) -> FastAPI:
    application = app_factory()

    @application.get("/api/v1/workspaces/{workspace_id}/_test/scope")
    def scope(workspace_id: UUID = Depends(require_workspace)) -> dict[str, str]:
        return {"workspaceId": str(workspace_id)}

    return application


def test_path_workspace_matches_the_principal(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = _app_with_workspace_scope(app_factory)
    with TestClient(application) as client:
        response = client.get(f"/api/v1/workspaces/{DEFAULT_DEV_WORKSPACE_ID}/_test/scope")

    assert response.status_code == 200
    assert response.json() == {"workspaceId": str(DEFAULT_DEV_WORKSPACE_ID)}


def test_foreign_path_workspace_returns_404(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = _app_with_workspace_scope(app_factory)
    with TestClient(application) as client:
        response = client.get(f"/api/v1/workspaces/{OTHER_WORKSPACE_ID}/_test/scope")

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
    assert response.json()["detail"] == "Workspace not found."


def test_malformed_path_workspace_returns_422(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = _app_with_workspace_scope(app_factory)
    with TestClient(application) as client:
        response = client.get("/api/v1/workspaces/not-a-uuid/_test/scope")

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("field", sorted(SERVER_OWNED_FIELDS))
def test_server_owned_fields_are_rejected(field: str) -> None:
    with pytest.raises(ValidationError, match="server-owned"):
        _WriteModel.model_validate({"title": "A title", field: "client-value"})


def test_server_owned_field_is_rejected_even_when_declared() -> None:
    class _DeclaredWorkspace(StrictRequestModel):
        workspace_id: str

    with pytest.raises(ValidationError, match="server-owned"):
        _DeclaredWorkspace.model_validate({"workspace_id": "client-value"})


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError) as error:
        _WriteModel.model_validate({"title": "A title", "unexpected": "value"})

    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_valid_fields_are_accepted() -> None:
    model = _WriteModel.model_validate({"title": "A title"})

    assert model.title == "A title"
