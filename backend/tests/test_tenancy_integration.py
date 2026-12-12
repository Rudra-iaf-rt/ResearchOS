"""Request-scoped RLS workspace setting against PostgreSQL."""

from __future__ import annotations

from uuid import UUID

import pytest
from app.core.config import Settings
from app.db.session import WORKSPACE_SETTING, get_session
from app.main import create_app
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000aa")


def _settings(database_url: str) -> Settings:
    return build_test_settings(
        database_url=database_url,
        database_pool_size=1,
        dev_principal_enabled=True,
        dev_workspace_id=WORKSPACE_ID,
        dev_workspace_ids=(WORKSPACE_ID,),
    )


def _current_workspace(engine: Engine) -> str | None:
    with engine.connect() as connection:
        value: str | None = connection.execute(
            text("SELECT current_setting(:setting, true)"),
            {"setting": WORKSPACE_SETTING},
        ).scalar_one()
        return value


def test_request_session_sets_and_clears_the_workspace(database_url: str) -> None:
    application = create_app(_settings(database_url), db_probe=lambda: 0.1)

    @application.get("/api/v1/_test/workspace-setting")
    def workspace_setting(session: Session = Depends(get_session)) -> dict[str, str | None]:
        value = session.execute(
            text("SELECT current_setting(:setting, true)"),
            {"setting": WORKSPACE_SETTING},
        ).scalar_one()
        return {"workspaceId": value}

    with TestClient(application) as client:
        response = client.get("/api/v1/_test/workspace-setting")
        assert response.status_code == 200
        assert response.json()["workspaceId"] == str(WORKSPACE_ID)

        engine: Engine = application.state.engine
        assert _current_workspace(engine) in (None, "")


def test_request_session_clears_the_workspace_after_an_error(database_url: str) -> None:
    application = create_app(_settings(database_url), db_probe=lambda: 0.1)

    @application.get("/api/v1/_test/workspace-setting-error")
    def workspace_setting_error(session: Session = Depends(get_session)) -> None:
        raise RuntimeError("intentional test failure")

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/_test/workspace-setting-error")
        assert response.status_code == 500

        engine: Engine = application.state.engine
        assert _current_workspace(engine) in (None, "")
