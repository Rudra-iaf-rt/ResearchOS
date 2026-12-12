"""DTO contract tests for the WP-4 resource schemas.

These run without a database: they pin the camelCase wire names the future HTTP
adapter and the existing TypeScript models depend on, and they prove the request
models reject server-owned fields.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from app.api.resources import PaginatedResponse
from app.schemas import resources as schemas
from pydantic import ValidationError

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
WORKSPACE_ID = uuid4()
USER_ID = uuid4()


def _audit() -> dict[str, object]:
    return {
        "id": uuid4(),
        "workspace_id": WORKSPACE_ID,
        "created_at": NOW,
        "created_by": USER_ID,
        "updated_at": NOW,
        "updated_by": USER_ID,
        "version": 1,
        "deleted_at": None,
        "deleted_by": None,
    }


def test_project_response_uses_camel_case_wire_names() -> None:
    model = schemas.ProjectResponse(
        **_audit(),
        title="Sleep study",
        description="",
        objectives=["a"],
        status="active",
        progress=10,
        tags=["eeg"],
        start_date=date(2026, 1, 1),
        target_date=date(2026, 6, 1),
        accent="teal",
        owner=None,
        members=[],
    )
    payload = model.model_dump(by_alias=True, mode="json")
    assert payload["workspaceId"] == str(WORKSPACE_ID)
    assert payload["createdAt"].startswith("2026-12-08T12:00")
    assert payload["startDate"] == "2026-01-01"
    assert payload["targetDate"] == "2026-06-01"
    assert "workspace_id" not in payload
    assert "start_date" not in payload


def test_notification_response_renames_read_flag() -> None:
    model = schemas.NotificationResponse(
        **_audit(),
        kind="mention",
        title="You were mentioned",
        description="",
        is_read=True,
        href=None,
        user_id=USER_ID,
        actor=None,
    )
    payload = model.model_dump(by_alias=True, mode="json")
    assert payload["read"] is True
    assert "is_read" not in payload
    assert "isRead" not in payload


def test_template_response_renames_system_flag() -> None:
    model = schemas.TemplateResponse(
        **_audit(),
        kind="project",
        name="Protocol",
        description="",
        is_system=False,
        accent="teal",
        definition={},
    )
    payload = model.model_dump(by_alias=True, mode="json")
    assert payload["system"] is False
    assert "is_system" not in payload


def test_trash_response_exposes_contract_fields() -> None:
    deleted_at = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    model = schemas.TrashResponse(
        id=uuid4(),
        workspace_id=WORKSPACE_ID,
        artifact_type="project",
        artifact_id=uuid4(),
        label="Deleted project",
        project_id=None,
        deleted_by_person={"id": str(USER_ID), "name": "Dev", "initials": "D", "color": "teal"},
        created_at=deleted_at,
        expires_at=datetime(2027, 1, 6, 9, 0, tzinfo=UTC),
        artifact={"title": "Deleted project"},
        related={},
        version=1,
    )
    payload = model.model_dump(by_alias=True, mode="json")
    assert payload["artifactType"] == "project"
    assert payload["deletedAt"].startswith("2026-12-07T09:00")
    assert payload["expiresAt"].startswith("2027-01-06T09:00")
    assert payload["deletedBy"]["initials"] == "D"
    assert "deleted_by_person" not in payload


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("workspaceId", str(WORKSPACE_ID)),
        ("createdBy", str(USER_ID)),
        ("createdAt", "2026-01-01T00:00:00Z"),
        ("updatedAt", "2026-01-01T00:00:00Z"),
        ("version", 4),
        ("deletedAt", "2026-01-01T00:00:00Z"),
    ],
)
def test_project_create_rejects_server_owned_fields(field: str, value: object) -> None:
    payload: dict[str, object] = {
        "title": "x",
        "startDate": "2026-01-01",
        "targetDate": "2026-02-01",
        field: value,
    }
    with pytest.raises(ValidationError):
        schemas.ProjectCreate.model_validate(payload)


def test_project_create_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        schemas.ProjectCreate.model_validate(
            {
                "title": "x",
                "startDate": "2026-01-01",
                "targetDate": "2026-02-01",
                "unexpected": True,
            }
        )


def test_project_create_validates_date_order() -> None:
    with pytest.raises(ValidationError):
        schemas.ProjectCreate.model_validate(
            {
                "title": "x",
                "startDate": "2026-06-01",
                "targetDate": "2026-01-01",
            }
        )


def test_graph_edge_create_rejects_self_loops() -> None:
    node = uuid4()
    with pytest.raises(ValidationError):
        schemas.GraphEdgeCreate.model_validate(
            {"fromNodeId": str(node), "toNodeId": str(node), "type": "supports"}
        )


def test_create_models_accept_camel_case_payloads() -> None:
    model = schemas.TaskCreate.model_validate(
        {
            "title": "Analyse data",
            "status": "in-progress",
            "priority": "high",
            "projectId": str(uuid4()),
            "dueDate": "2026-03-01",
            "tags": ["analysis"],
        }
    )
    assert model.project_id is not None
    assert model.due_date == date(2026, 3, 1)


def test_paginated_response_serializes_contract_aliases() -> None:
    response = PaginatedResponse[schemas.ProjectResponse](
        items=[],
        page=1,
        page_size=25,
        total_items=0,
        total_pages=0,
        has_next_page=False,
        has_previous_page=False,
    )
    payload = response.model_dump(by_alias=True)
    assert payload == {
        "items": [],
        "page": 1,
        "pageSize": 25,
        "totalItems": 0,
        "totalPages": 0,
        "hasNextPage": False,
        "hasPreviousPage": False,
    }
