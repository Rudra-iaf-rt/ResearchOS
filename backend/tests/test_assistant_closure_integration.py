"""End-to-end closure coverage for Ask ResearchOS in disposable PostgreSQL."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from app.assistant.service import (
    DraftCitation,
    DraftClaim,
    DraftConflict,
    DraftConflictSide,
    GenerationRequest,
    ProviderOutput,
    ProviderResult,
)
from app.core.config import DEFAULT_DEV_USER_ID
from app.core.errors import AppError, ErrorCode
from app.identity.principal import Principal
from app.identity.roles import WorkspaceRole
from app.main import create_app
from app.models.assistant import SavedResearchAnswer
from app.models.audit import AuditEvent
from app.models.identity import User, WorkspaceMember
from app.models.trash import TrashItem
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from starlette.datastructures import Headers
from starlette.types import Scope

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE = uuid4()
OTHER = uuid4()
API = "/api/v1"


def _ws(workspace: UUID = WORKSPACE) -> str:
    return f"{API}/workspaces/{workspace}"


def _assistant(workspace: UUID = WORKSPACE) -> str:
    return f"{_ws(workspace)}/assistant"


class _HeaderResolver:
    """Test-only principal resolver selecting user, workspace and role by header."""

    def __init__(self, workspaces: tuple[UUID, ...]) -> None:
        self._workspaces = set(workspaces)

    def resolve(self, scope: Scope) -> Principal:
        headers = Headers(scope=scope)
        raw_user = headers.get("x-test-user")
        user_id = UUID(raw_user) if raw_user else DEFAULT_DEV_USER_ID
        raw_workspace = headers.get("x-workspace-id")
        workspace_id = UUID(raw_workspace) if raw_workspace else WORKSPACE
        if workspace_id not in self._workspaces:
            raise AppError(ErrorCode.NOT_FOUND, "Workspace not found.")
        role = cast(WorkspaceRole, headers.get("x-test-role", "owner"))
        return Principal(
            user_id=user_id,
            workspace_id=workspace_id,
            display_name=headers.get("x-test-name", "Closure User"),
            role=role,
            auth_mode="dev",
        )


@pytest.fixture(scope="module")
def client(
    database_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[TestClient]:
    storage: Path = tmp_path_factory.mktemp("assistant-closure")
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=10,
        dev_workspace_id=WORKSPACE,
        dev_workspace_ids=(WORKSPACE, OTHER),
        dev_identity_autoprovision=True,
        storage_local_root=storage,
        assistant_provider="local",
        assistant_streaming_enabled=True,
        assistant_fallback_to_local=False,
    )
    application = create_app(
        settings,
        principal_resolver=_HeaderResolver((WORKSPACE, OTHER)),
    )
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def live_server(
    client: TestClient,
) -> Iterator[tuple[str, Any]]:
    """Run the same app over real HTTP so closing a socket sends a real disconnect."""
    base_settings = client.app.state.settings
    settings = base_settings.model_copy(
        update={"trusted_hosts": ("127.0.0.1", "testserver")}
    )
    application = create_app(
        settings,
        principal_resolver=_HeaderResolver((WORKSPACE, OTHER)),
    )
    config = uvicorn.Config(
        application,
        host="127.0.0.1",
        port=0,
        log_level="critical",
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        name="assistant-live-server",
        daemon=True,
    )
    thread.start()
    deadline = time.monotonic() + 15.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started, "live test server did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", application
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


@contextmanager
def _db_session(app: Any, workspace: UUID = WORKSPACE) -> Iterator[Any]:
    with app.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace, false)"),
            {"workspace": str(workspace)},
        )
        yield session


def _seed_user(
    client: TestClient,
    user_id: UUID,
    *,
    workspace: UUID = WORKSPACE,
    role: str = "owner",
    name: str = "Closure User",
) -> None:
    app = cast(Any, client.app)
    email = f"{user_id.hex}@closure.test"
    with _db_session(app, workspace) as session:
        if session.get(User, user_id) is None:
            session.add(
                User(
                    id=user_id,
                    name=name,
                    email=email,
                    initials="CU",
                    role=role,
                    institution="ResearchOS",
                    avatar_color="indigo",
                )
            )
        session.flush()
        existing = session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace,
                WorkspaceMember.user_id == user_id,
            )
        )
        if existing is None:
            session.add(
                WorkspaceMember(
                    workspace_id=workspace,
                    user_id=user_id,
                    name=name,
                    email=email,
                    initials="CU",
                    role=role,
                    status="active",
                    avatar_color="indigo",
                    created_by=user_id,
                    updated_by=user_id,
                )
            )
        session.commit()


def _user(client: TestClient, *, workspace: UUID = WORKSPACE) -> tuple[UUID, dict[str, str]]:
    identifier = uuid4()
    _seed_user(client, identifier, workspace=workspace)
    return identifier, _headers(identifier, workspace=workspace)


def _headers(
    user_id: UUID,
    *,
    workspace: UUID = WORKSPACE,
    role: str = "owner",
    name: str = "Closure User",
) -> dict[str, str]:
    return {
        "X-Test-User": str(user_id),
        "X-Test-Role": role,
        "X-Test-Name": name,
        "X-Workspace-Id": str(workspace),
    }


def _upload(
    client: TestClient,
    headers: dict[str, str],
    text_value: str,
    *,
    workspace: UUID = WORKSPACE,
    filename: str = "source.txt",
) -> str:
    uploaded = client.post(
        f"{_ws(workspace)}/files/upload",
        headers=headers,
        files={"file": (filename, text_value.encode("utf-8"), "text/plain")},
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = str(uploaded.json()["id"])
    processed = client.post(
        f"{_ws(workspace)}/document-intelligence/files/{file_id}/runs",
        headers=headers,
    )
    assert processed.status_code == 201, processed.text
    assert processed.json()["status"] == "completed"
    return file_id


def _conversation(
    client: TestClient,
    headers: dict[str, str],
    *,
    workspace: UUID = WORKSPACE,
    title: str = "Closure conversation",
    scope: str = "workspace",
    documents: list[str] | None = None,
) -> str:
    response = client.post(
        f"{_assistant(workspace)}/conversations",
        headers=headers,
        json={
            "title": title,
            "scope": scope,
            "documents": documents or [],
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _ask(
    client: TestClient,
    headers: dict[str, str],
    conversation_id: str,
    question: str,
    *,
    workspace: UUID = WORKSPACE,
    key: str | None = None,
) -> Any:
    extra = {**headers}
    if key is not None:
        extra["Idempotency-Key"] = key
    return client.post(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
        headers=extra,
        json={"question": question},
    )


def _parse_events(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.split("\n\n"):
        if not block.strip():
            continue
        name: str | None = None
        data: dict[str, Any] = {}
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
        if name is not None:
            events.append((name, data))
    return events


def _stream(
    client: TestClient,
    headers: dict[str, str],
    conversation_id: str,
    question: str,
    *,
    workspace: UUID = WORKSPACE,
    key: str | None = None,
) -> tuple[int, str]:
    extra = {**headers}
    if key is not None:
        extra["Idempotency-Key"] = key
    with client.stream(
        "POST",
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages/stream",
        headers=extra,
        json={"question": question},
    ) as response:
        return response.status_code, "".join(response.iter_text())


@contextmanager
def _override(client: TestClient, provider: object) -> Iterator[None]:
    app = cast(Any, client.app)
    previous = app.state.assistant_provider_override
    app.state.assistant_provider_override = provider
    try:
        yield
    finally:
        app.state.assistant_provider_override = previous


def _ref_for(request: GenerationRequest, fragment: str) -> tuple[str, Any]:
    for index, source in enumerate(request.evidence, 1):
        if fragment in source.text:
            return f"E{index}", source
    raise AssertionError(f"No evidence containing {fragment!r}.")


def _marker(prefix: str) -> str:
    return f"{prefix}{uuid4().hex[:12]}"


class ScriptedProvider:
    """Deterministic generative provider returning a scripted structured output."""

    name = "scripted-generative"
    mode = "generative"
    model = "scripted-1"
    supports_streaming = True
    supports_cancellation = True

    def __init__(
        self,
        builder: Any,
        *,
        deltas: list[str] | None = None,
        error: AppError | None = None,
    ) -> None:
        self.builder = builder
        self.deltas = deltas if deltas is not None else ["provisional draft"]
        self.error = error
        self.requests: list[GenerationRequest] = []

    async def _result(self, request: GenerationRequest) -> ProviderResult:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        output: ProviderOutput = self.builder(request)
        return ProviderResult(
            output=output,
            model=self.model,
            usage={"promptTokens": 11, "completionTokens": 7},
        )

    async def generate(self, request: GenerationRequest) -> ProviderResult:
        return await self._result(request)

    async def stream(self, request: GenerationRequest, emit: Any) -> ProviderResult:
        for delta in self.deltas:
            await emit(delta)
        return await self._result(request)


class SlowCancellableProvider:
    name = "slow-provider"
    mode = "generative"
    model = "slow-1"
    supports_streaming = True
    supports_cancellation = True

    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.ticks = 0

    async def generate(self, request: GenerationRequest) -> ProviderResult:
        return await self.stream(request, self._ignore)

    async def _ignore(self, _text: str) -> None:
        return None

    async def stream(self, request: GenerationRequest, emit: Any) -> ProviderResult:
        del request
        self.started.set()
        try:
            await emit("partial ")
            while True:
                await asyncio.sleep(0.05)
                self.ticks += 1
        except asyncio.CancelledError:
            self.cancelled.set()
            raise


class IgnoringCancelProvider:
    """Catches task cancellation once and later returns a plausible completion."""

    name = "ignoring-cancel-provider"
    mode = "generative"
    model = "stubborn-1"
    supports_streaming = True
    supports_cancellation = True

    def __init__(self) -> None:
        self.started = threading.Event()
        self.interrupted = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    async def generate(self, request: GenerationRequest) -> ProviderResult:
        return await self.stream(request, self._ignore)

    async def _ignore(self, _text: str) -> None:
        return None

    async def stream(self, request: GenerationRequest, emit: Any) -> ProviderResult:
        self.started.set()
        await emit("partial ")
        try:
            while not self.release.is_set():
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            self.interrupted.set()
            while not self.release.is_set():
                await asyncio.sleep(0.05)
        ref, source = _ref_for(request, "megahertz")
        quote = source.text.strip()
        output = ProviderOutput(
            answer=f"{quote.rstrip('.')} [{ref}].",
            citations=[
                DraftCitation(
                    ref=ref,
                    passage_id=str(source.passage_id),
                    quote=quote,
                )
            ],
            claims=[
                DraftClaim(text=quote, kind="fact", passage_ids=[ref]),
            ],
        )
        self.finished.set()
        return ProviderResult(output=output, model=self.model)


def _cancel_until_terminal(
    client: TestClient,
    headers: dict[str, str],
    conversation_id: str,
    request_id: str,
    *,
    workspace: UUID = WORKSPACE,
    timeout: float = 5.0,
) -> Any:
    deadline = time.monotonic() + timeout
    response = client.post(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages/{request_id}/cancel",
        headers=headers,
    )
    while response.status_code == 202 and time.monotonic() < deadline:
        time.sleep(0.05)
        response = client.post(
            f"{_assistant(workspace)}/conversations/{conversation_id}/messages/{request_id}/cancel",
            headers=headers,
        )
    return response


def _ask_answer(
    client: TestClient,
    headers: dict[str, str],
    conversation_id: str,
    question: str,
    *,
    workspace: UUID = WORKSPACE,
) -> dict[str, Any]:
    response = _ask(client, headers, conversation_id, question, workspace=workspace)
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _project(
    client: TestClient,
    headers: dict[str, str],
    title: str,
    *,
    workspace: UUID = WORKSPACE,
) -> str:
    response = client.post(
        f"{_ws(workspace)}/projects",
        headers=headers,
        json={
            "title": title,
            "startDate": "2026-01-01",
            "targetDate": "2026-02-01",
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@contextmanager
def _custom_client(
    database_url: str,
    storage: Path,
    **overrides: object,
) -> Iterator[TestClient]:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=10,
        dev_workspace_id=WORKSPACE,
        dev_workspace_ids=(WORKSPACE, OTHER),
        dev_identity_autoprovision=True,
        storage_local_root=storage,
        **overrides,
    )
    application = create_app(settings, principal_resolver=_HeaderResolver((WORKSPACE, OTHER)))
    with TestClient(application) as test_client:
        yield test_client


def _fabricated_citation_builder(request: GenerationRequest) -> ProviderOutput:
    _, source = _ref_for(request, "megahertz")
    quote = source.text.strip()
    return ProviderOutput(
        answer="Fabricated citation test [E99].",
        citations=[
            DraftCitation(ref="E99", passage_id=str(source.passage_id), quote=quote)
        ],
    )


def _supported_builder(fragment: str) -> Any:
    def build(request: GenerationRequest) -> ProviderOutput:
        ref, source = _ref_for(request, fragment)
        quote = source.text.strip()
        return ProviderOutput(
            answer=f"{quote.rstrip('.')} [{ref}].",
            citations=[
                DraftCitation(ref=ref, passage_id=str(source.passage_id), quote=quote)
            ],
            claims=[DraftClaim(text=quote, kind="fact", passage_ids=[ref])],
        )

    return build


def _audit_for(app: Any, workspace: UUID, target_id: UUID) -> list[str]:
    with _db_session(app, workspace) as session:
        return list(
            session.scalars(
                select(AuditEvent.action).where(
                    AuditEvent.workspace_id == workspace,
                    AuditEvent.target_id == target_id,
                )
            )
        )


def _save_answer(
    client: TestClient,
    headers: dict[str, str],
    answer_id: str,
    *,
    title: str = "Saved answer",
    notes: str = "",
    tags: list[str] | None = None,
    project_id: str | None = None,
    workspace: UUID = WORKSPACE,
) -> dict[str, Any]:
    response = client.post(
        f"{_assistant(workspace)}/saved-answers",
        headers=headers,
        json={
            "answerId": answer_id,
            "title": title,
            "notes": notes,
            "tags": tags or [],
            "projectId": project_id,
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _delete_file(client: TestClient, headers: dict[str, str], file_id: str) -> None:
    fetched = client.get(f"{_ws()}/files/{file_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    deleted = client.delete(
        f"{_ws()}/files/{file_id}",
        headers={**headers, "If-Match": fetched.headers["etag"]},
    )
    assert deleted.status_code == 200, deleted.text


# ---------------------------------------------------------------------------
# WP-10.A: cancellation
# ---------------------------------------------------------------------------


def test_stream_cancel_stops_provider_and_repeated_cancel_is_idempotent(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("cancel")
    _upload(client, headers, f"The {marker} sample was heated to 90 celsius.")
    conversation_id = _conversation(client, headers)
    provider = SlowCancellableProvider()
    key = str(uuid4())
    question = f"How hot was the {marker} sample?"
    url = f"{_assistant()}/conversations/{conversation_id}/messages/stream"

    with _override(client, provider):
        with client.stream(
            "POST",
            url,
            headers={**headers, "Idempotency-Key": key},
            json={"question": question},
        ) as response:
            assert response.status_code == 200
            iterator = response.iter_text()
            buffered = ""
            for chunk in iterator:
                buffered += chunk
                if "event: delta" in buffered:
                    break
            initial_events = _parse_events(buffered)
            accepted = next(data for name, data in initial_events if name == "accepted")
            request_id = str(accepted["requestId"])
            assert accepted["verificationPending"] is True
            assert accepted["streaming"] is True

            foreign_user, foreign_headers = _user(client)
            del foreign_user
            denied = client.post(
                f"{_assistant()}/conversations/{conversation_id}/messages/{request_id}/cancel",
                headers=foreign_headers,
            )
            assert denied.status_code == 404
            wrong_workspace = client.post(
                f"{_assistant(OTHER)}/conversations/{conversation_id}/messages/{request_id}/cancel",
                headers=_headers(UUID(headers["X-Test-User"]), workspace=OTHER),
            )
            assert wrong_workspace.status_code == 404

            started = time.perf_counter()
            cancelled = client.post(
                f"{_assistant()}/conversations/{conversation_id}/messages/{request_id}/cancel",
                headers=headers,
            )
            latency = time.perf_counter() - started
            assert cancelled.status_code in (200, 202), cancelled.text
            if cancelled.status_code == 202:
                assert cancelled.json()["state"] == "cancelling"
                cancelled = _cancel_until_terminal(
                    client, headers, conversation_id, request_id
                )
            buffered += "".join(iterator)

        assert cancelled.status_code == 200, cancelled.text
        cancel_body = cancelled.json()
        assert cancel_body["state"] == "cancelled"
        assert cancel_body["cancelRequested"] is True
        assert cancel_body["messageId"]
        assert cancel_body["message"]["status"] == "cancelled"
        assert cancel_body["message"]["content"] == "Generation cancelled."
        assert cancel_body["message"]["citations"] == []
        assert provider.cancelled.wait(2.0), "provider task was not cancelled"
        assert latency < 3.0

        events = _parse_events(buffered)
        names = [name for name, _ in events]
        assert "cancelled" in names
        assert "completed" not in names
        assert names[-1] == "cancelled"
        deltas = [data for name, data in events if name == "delta"]
        assert deltas
        assert all(data.get("unverified") is True for data in deltas)
        terminal = events[-1][1]
        assert terminal["status"] == "cancelled"
        assert terminal["requestId"] == request_id
        assert terminal["messageId"] == cancel_body["messageId"]

        again = client.post(
            f"{_assistant()}/conversations/{conversation_id}/messages/{request_id}/cancel",
            headers=headers,
        )
        assert again.status_code == 200, again.text
        assert again.json()["state"] == "cancelled"
        assert again.json()["messageId"] == cancel_body["messageId"]

        messages = client.get(
            f"{_assistant()}/conversations/{conversation_id}/messages",
            headers=headers,
        )
        assert messages.status_code == 200
        rows = messages.json()
        assert [row["role"] for row in rows] == ["user", "assistant"]
        assert rows[1]["status"] == "cancelled"
        assert rows[1]["citations"] == []

        replay_status, replay_text = _stream(
            client, headers, conversation_id, question, key=key
        )
        assert replay_status == 200
        assert replay_text == buffered
        replay_rows = client.get(
            f"{_assistant()}/conversations/{conversation_id}/messages",
            headers=headers,
        ).json()
        assert len(replay_rows) == 2


def test_client_disconnect_cancels_active_generation(
    client: TestClient,
    live_server: tuple[str, Any],
) -> None:
    base_url, live_app = live_server
    _, headers = _user(client)
    marker = _marker("disconnect")
    _upload(client, headers, f"The {marker} sample was heated to 88 celsius.")
    conversation_id = _conversation(client, headers)
    provider = SlowCancellableProvider()
    question = f"How hot was the {marker} sample?"
    buffered = ""
    live_app.state.assistant_provider_override = provider
    try:
        with (
            httpx.Client(timeout=10.0) as network,
            network.stream(
                "POST",
                f"{base_url}{_assistant()}/conversations/{conversation_id}/messages/stream",
                headers={**headers, "Idempotency-Key": str(uuid4())},
                json={"question": question},
            ) as response,
        ):
            assert response.status_code == 200
            for chunk in response.iter_text():
                buffered += chunk
                if "event: delta" in buffered:
                    break
    finally:
        live_app.state.assistant_provider_override = None
    assert provider.cancelled.wait(5.0), "provider not cancelled on disconnect"
    deadline = time.monotonic() + 5.0
    rows: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        response = client.get(
            f"{_assistant()}/conversations/{conversation_id}/messages",
            headers=headers,
        )
        rows = response.json()
        if len(rows) == 2:
            break
        time.sleep(0.05)
    assert [row["role"] for row in rows] == ["user", "assistant"]
    assert rows[1]["status"] == "cancelled"
    assert rows[1]["citations"] == []
    assert "event: completed" not in buffered


def test_cancel_endpoint_returns_202_while_stubborn_provider_runs_and_blocks_completion(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("stubborn")
    _upload(client, headers, f"The {marker} sensor operated at 7 megahertz.")
    conversation_id = _conversation(client, headers)
    provider = IgnoringCancelProvider()
    question = f"What frequency did the {marker} sensor use?"
    url = f"{_assistant()}/conversations/{conversation_id}/messages/stream"

    with _override(client, provider):
        with client.stream(
            "POST",
            url,
            headers={**headers, "Idempotency-Key": str(uuid4())},
            json={"question": question},
        ) as response:
            assert response.status_code == 200
            iterator = response.iter_text()
            buffered = ""
            for chunk in iterator:
                buffered += chunk
                if "event: delta" in buffered:
                    break
            accepted = next(
                data for name, data in _parse_events(buffered) if name == "accepted"
            )
            request_id = str(accepted["requestId"])
            assert provider.started.wait(2.0)

            first = client.post(
                f"{_assistant()}/conversations/{conversation_id}/messages/{request_id}/cancel",
                headers=headers,
            )
            assert first.status_code == 202, first.text
            body = first.json()
            assert body["state"] == "cancelling"
            assert body["cancelRequested"] is True
            assert body.get("messageId") is None
            assert provider.interrupted.wait(2.0)

            # The provider returns a seemingly valid answer after cancellation.
            provider.release.set()
            assert provider.finished.wait(2.0)
            buffered += "".join(iterator)

        events = _parse_events(buffered)
        names = [name for name, _ in events]
        assert "completed" not in names
        assert names[-1] == "cancelled"
        final = _cancel_until_terminal(client, headers, conversation_id, request_id)
        assert final.status_code == 200, final.text
        assert final.json()["state"] == "cancelled"
        assert final.json()["message"]["status"] == "cancelled"
        rows = client.get(
            f"{_assistant()}/conversations/{conversation_id}/messages",
            headers=headers,
        ).json()
        assert [row["role"] for row in rows] == ["user", "assistant"]
        assert rows[1]["status"] == "cancelled"
        assert rows[1]["citations"] == []
        assert "7 megahertz" not in rows[1]["content"]


def test_cancel_after_completion_preserves_completed_state_and_unknown_is_404(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("done")
    _upload(client, headers, f"The {marker} sensor operated at 7 megahertz.")
    conversation_id = _conversation(client, headers)
    question = f"What frequency did the {marker} sensor use?"
    status_code, raw = _stream(
        client, headers, conversation_id, question, key=str(uuid4())
    )
    assert status_code == 200
    events = _parse_events(raw)
    accepted = next(data for name, data in events if name == "accepted")
    completed = next(data for name, data in events if name == "completed")
    request_id = str(accepted["requestId"])

    late = client.post(
        f"{_assistant()}/conversations/{conversation_id}/messages/{request_id}/cancel",
        headers=headers,
    )
    assert late.status_code == 200, late.text
    body = late.json()
    assert body["state"] == "completed"
    assert body["cancelRequested"] is False
    assert body["messageId"] == completed["id"]
    assert body["message"]["status"] == "completed"
    rows = client.get(
        f"{_assistant()}/conversations/{conversation_id}/messages",
        headers=headers,
    ).json()
    assert len(rows) == 2
    assert rows[1]["status"] == "completed"

    missing = client.post(
        f"{_assistant()}/conversations/{conversation_id}/messages/{uuid4()}/cancel",
        headers=headers,
    )
    assert missing.status_code == 404


# ---------------------------------------------------------------------------
# WP-10.B: streaming verification, citation rejection and provider status
# ---------------------------------------------------------------------------


def test_streaming_deltas_are_unverified_and_validation_filters_unsupported_sentence(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("stream")
    _upload(
        client,
        headers,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    question = f"What frequency did the {marker} sensor use?"

    def build(request: GenerationRequest) -> ProviderOutput:
        ref, source = _ref_for(request, "megahertz")
        quote = source.text.strip()
        return ProviderOutput(
            answer=(
                f"The {marker} sensor operated at 7 megahertz [{ref}]. "
                f"The {marker} sensor operated at 9000 celsius [{ref}]."
            ),
            citations=[
                DraftCitation(ref=ref, passage_id=str(source.passage_id), quote=quote)
            ],
            claims=[DraftClaim(text=quote, kind="fact", passage_ids=[ref])],
        )

    provider = ScriptedProvider(build, deltas=["Provisional ", "unverified draft"])
    key = str(uuid4())
    with _override(client, provider):
        status_code, raw = _stream(
            client, headers, conversation_id, question, key=key
        )
    assert status_code == 200
    events = _parse_events(raw)
    names = [name for name, _ in events]
    assert names[0] == "accepted"
    assert names[-1] == "completed"
    assert "error" not in names
    assert "cancelled" not in names
    accepted = events[0][1]
    assert accepted["provider"] == "scripted-generative"
    assert accepted["mode"] == "generative"
    assert accepted["streaming"] is True
    assert accepted["verificationPending"] is True

    deltas = [data for name, data in events if name == "delta"]
    assert [item["text"] for item in deltas] == ["Provisional ", "unverified draft"]
    assert all(item["unverified"] is True for item in deltas)
    phases = [data["phase"] for name, data in events if name == "status"]
    assert "retrieving" in phases
    assert "generating" in phases
    assert "validating" in phases

    completed = events[-1][1]
    assert completed["status"] == "completed"
    assert completed["provider"] == "scripted-generative"
    assert completed["responseMode"] == "generative"
    assert "7 megahertz" in completed["content"]
    assert "9000 celsius" not in completed["content"]
    assert "Provisional" not in completed["content"]
    assert len(completed["citations"]) == 1
    assert completed["details"]["model"] == "scripted-1"
    assert completed["details"]["intent"] == "none"
    assert completed["details"]["followup"] is False
    assert all(not str(key).startswith("_") for key in completed["details"])
    assert "_streamEvents" not in completed["details"]
    assert "_completedEvent" not in completed["details"]
    unsupported = completed["unsupportedClaims"]
    assert any(
        item.get("reason") == "not_supported_by_cited_sources"
        and "9000 celsius" in str(item.get("text", ""))
        for item in unsupported
    )

    # Replaying the same idempotency key returns the exact verified stream and
    # never persists a duplicate question or answer.
    replay_status, replay_raw = _stream(
        client, headers, conversation_id, question, key=key
    )
    assert replay_status == 200
    assert replay_raw == raw
    rows = client.get(
        f"{_assistant()}/conversations/{conversation_id}/messages",
        headers=headers,
    ).json()
    assert [row["role"] for row in rows] == ["user", "assistant"]
    assert rows[1]["id"] == completed["id"]
    assert rows[1]["status"] == "completed"
    assert rows[1]["content"] == completed["content"]
    assert len(rows[1]["citations"]) == 1
    assert all(not str(key).startswith("_") for key in rows[1]["details"])
    evidence = client.get(
        f"{_assistant()}/answers/{rows[1]['id']}/evidence", headers=headers
    )
    assert evidence.status_code == 200
    assert len(evidence.json()) == 1
    assert "7 megahertz" in evidence.json()[0]["quote"]


def test_fabricated_citation_releases_idempotency_and_same_key_retry_succeeds(
    client: TestClient,
) -> None:
    # Non-streaming path: provider failure releases the reservation.
    _, headers = _user(client)
    marker = _marker("fabricated")
    _upload(
        client,
        headers,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    question = f"What frequency did the {marker} sensor use?"
    key = str(uuid4())
    with _override(client, ScriptedProvider(_fabricated_citation_builder)):
        failed = _ask(
            client, headers, conversation_id, question, key=key
        )
    assert failed.status_code == 503, failed.text
    assert failed.json()["code"] == "UNAVAILABLE"
    assert "unverifiable" in failed.json()["detail"].lower()
    before = client.get(
        f"{_assistant()}/conversations/{conversation_id}/messages",
        headers=headers,
    )
    assert before.status_code == 200
    assert before.json() == []

    with _override(client, ScriptedProvider(_supported_builder("megahertz"))):
        retried = _ask(client, headers, conversation_id, question, key=key)
    assert retried.status_code == 201, retried.text
    body = retried.json()
    assert body["status"] == "completed"
    assert len(body["citations"]) == 1
    rows = client.get(
        f"{_assistant()}/conversations/{conversation_id}/messages",
        headers=headers,
    ).json()
    assert [row["role"] for row in rows] == ["user", "assistant"]
    assert rows[1]["id"] == body["id"]
    assert len(rows) == 2

    # Streaming path: fabricated reference emits an error terminal event, no
    # completed event and persists no messages; the same key can be retried.
    _, stream_headers = _user(client)
    stream_marker = _marker("fabricated-stream")
    _upload(
        client,
        stream_headers,
        f"The {stream_marker} sensor operated at 7 megahertz.",
        filename=f"{stream_marker}.txt",
    )
    stream_conversation = _conversation(client, stream_headers)
    stream_question = f"What frequency did the {stream_marker} sensor use?"
    stream_key = str(uuid4())
    with _override(
        client,
        ScriptedProvider(_fabricated_citation_builder, deltas=["bad draft"]),
    ):
        status_code, raw = _stream(
            client, stream_headers, stream_conversation, stream_question, key=stream_key
        )
    assert status_code == 200
    events = _parse_events(raw)
    names = [name for name, _ in events]
    assert "accepted" in names
    assert "error" in names
    assert "completed" not in names
    assert "cancelled" not in names
    error = events[-1][1]
    assert error["code"] == "UNAVAILABLE"
    assert error["retryable"] is True
    assert "unverifiable" in error["detail"].lower()
    assert (
        client.get(
            f"{_assistant()}/conversations/{stream_conversation}/messages",
            headers=stream_headers,
        ).json()
        == []
    )
    with _override(
        client, ScriptedProvider(_supported_builder(stream_marker))
    ):
        replay_status, replay_raw = _stream(
            client, stream_headers, stream_conversation, stream_question, key=stream_key
        )
    assert replay_status == 200
    replay_events = _parse_events(replay_raw)
    assert replay_events[-1][0] == "completed"
    assert replay_events[-1][1]["status"] == "completed"
    stream_rows = client.get(
        f"{_assistant()}/conversations/{stream_conversation}/messages",
        headers=stream_headers,
    ).json()
    assert [row["role"] for row in stream_rows] == ["user", "assistant"]
    assert len(stream_rows) == 2


def _http_assistant_settings(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "assistant_provider": "http",
        "assistant_base_url": "http://127.0.0.1:9/v1",
        "assistant_model": "closure-test-model",
        "assistant_api_key": "sk-closure-secret-123",
        "assistant_external_evidence_allowed": False,
        "assistant_fallback_to_local": False,
        "assistant_timeout_seconds": 1.0,
        "assistant_retries": 0,
    }
    values.update(overrides)
    return values


def test_provider_status_reports_override_and_hides_http_secrets(
    client: TestClient, database_url: str, tmp_path: Path
) -> None:
    _, headers = _user(client)
    default_status = client.get(f"{_assistant()}/provider", headers=headers)
    assert default_status.status_code == 200
    default = default_status.json()
    assert default["provider"] == "local-extractive"
    assert default["mode"] == "extractive"
    assert default["generative"] is False
    assert default["configured"] is True
    assert default["streaming"] is True
    assert default["cancellation"] is True
    assert default["externalDisclosureAllowed"] is False

    provider = ScriptedProvider(_supported_builder("unused"))
    with _override(client, provider):
        override_status = client.get(f"{_assistant()}/provider", headers=headers)
    assert override_status.status_code == 200
    overridden = override_status.json()
    assert overridden["provider"] == "scripted-generative"
    assert overridden["mode"] == "generative"
    assert overridden["generative"] is True
    assert overridden["model"] == "scripted-1"
    assert overridden["configured"] is True
    assert overridden["streaming"] is True
    assert overridden["cancellation"] is True

    _seed_user(client, UUID(headers["X-Test-User"]))
    with _custom_client(
        database_url,
        tmp_path / "http-disclosure-off",
        **_http_assistant_settings(),
    ) as http_client:
        response = http_client.get(f"{_assistant()}/provider", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["configured"] is False
        assert body["mode"] == "disabled"
        assert body["generative"] is False
        assert "external provider is disabled" in str(body["error"])
        assert "sk-closure-secret-123" not in response.text
        assert "assistant_api_key" not in response.text

    with _custom_client(
        database_url,
        tmp_path / "http-configured",
        **_http_assistant_settings(
            assistant_external_evidence_allowed=True,
        ),
    ) as http_client:
        response = http_client.get(f"{_assistant()}/provider", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == "openai-compatible"
        assert body["mode"] == "generative"
        assert body["generative"] is True
        assert body["model"] == "closure-test-model"
        assert body["configured"] is True
        assert body["streaming"] is True
        assert body["cancellation"] is True
        assert body["externalDisclosureAllowed"] is True
        assert body["fallbackToLocal"] is False
        assert "sk-closure-secret-123" not in response.text

    with _custom_client(
        database_url,
        tmp_path / "http-fallback-status",
        **_http_assistant_settings(assistant_fallback_to_local=True),
    ) as http_client:
        response = http_client.get(f"{_assistant()}/provider", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == "local-extractive"
        assert body["configured"] is False
        assert body["fallbackToLocal"] is True
        assert body["fallbackActive"] is True


def test_runtime_provider_failure_falls_back_to_local_and_marks_details(
    database_url: str, tmp_path: Path
) -> None:
    with _custom_client(
        database_url,
        tmp_path / "http-fallback-runtime",
        **_http_assistant_settings(
            assistant_external_evidence_allowed=True,
            assistant_fallback_to_local=True,
            assistant_base_url="http://127.0.0.1:1/v1",
        ),
    ) as http_client:
        _, headers = _user(http_client)
        marker = _marker("fallback")
        _upload(
            http_client,
            headers,
            f"The {marker} sensor operated at 7 megahertz.",
            filename=f"{marker}.txt",
        )
        conversation_id = _conversation(http_client, headers)
        question = f"What frequency did the {marker} sensor use?"
        status_code, raw = _stream(
            http_client, headers, conversation_id, question, key=str(uuid4())
        )
        assert status_code == 200
        assert "sk-closure-secret-123" not in raw
        events = _parse_events(raw)
        names = [name for name, _ in events]
        assert "error" not in names
        assert names[-1] == "completed"
        fallback_events = [
            data
            for name, data in events
            if name == "status" and data.get("phase") == "fallback"
        ]
        assert fallback_events
        assert fallback_events[-1]["provider"] == "local-extractive"
        completed = events[-1][1]
        assert completed["status"] == "completed"
        assert completed["provider"] == "local-extractive"
        assert completed["responseMode"] == "extractive"
        assert completed["details"]["fallbackUsed"] is True
        assert "local extractive provider" in completed["details"]["fallbackReason"]
        assert len(completed["citations"]) == 1
        assert "7 megahertz" in completed["citations"][0]["quote"]


# ---------------------------------------------------------------------------
# WP-10.C: contradiction-aware evidence
# ---------------------------------------------------------------------------


def test_numeric_contradiction_across_documents_preserves_both_sides(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("contradiction")
    doc_a = _upload(
        client,
        headers,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"quartz-a-{marker}.txt",
    )
    doc_b = _upload(
        client,
        headers,
        f"The {marker} sensor operated at 41 megahertz.",
        filename=f"quartz-b-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    question = f"What frequency did the {marker} sensor operate at?"
    answer = _ask_answer(client, headers, conversation_id, question)
    assert answer["status"] == "completed"
    assert len(answer["citations"]) == 2
    cited_docs = {citation["documentId"] for citation in answer["citations"]}
    assert cited_docs == {doc_a, doc_b}
    contradictions = [
        conflict
        for conflict in answer["conflicts"]
        if conflict["classification"] == "contradiction"
    ]
    assert len(contradictions) == 1
    conflict = contradictions[0]
    assert conflict["contradiction"] is True
    assert conflict["resolved"] is False
    assert conflict["resolution"] is None
    assert "does not infer a resolution" in conflict["explanation"]
    assert len(conflict["sides"]) == 2
    assert {side["documentId"] for side in conflict["sides"]} == {doc_a, doc_b}
    for side in conflict["sides"]:
        assert side["passageId"]
        assert side["title"].startswith("quartz-")
        assert side["page"] == 1
        assert "section" in side
        assert side["excerpt"]
        assert side["ref"]
    excerpts = " ".join(side["excerpt"] for side in conflict["sides"])
    assert "7 megahertz" in excerpts
    assert "41 megahertz" in excerpts
    assert answer["details"]["conflicts"] == answer["conflicts"]

    # Scoped to a single document, the other side is not retrieved or compared.
    single_id = _conversation(
        client,
        headers,
        title="Single document scope",
        scope="document",
        documents=[doc_a],
    )
    scoped = _ask_answer(client, headers, single_id, question)
    assert scoped["status"] == "completed"
    assert len(scoped["citations"]) == 1
    assert scoped["citations"][0]["documentId"] == doc_a
    assert scoped["conflicts"] == []


def test_methodology_difference_is_classified_without_contradiction(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("method")
    doc_a = _upload(
        client,
        headers,
        f"A randomized controlled trial of adults examined {marker} recovery outcomes.",
        filename=f"rct-{marker}.txt",
    )
    doc_b = _upload(
        client,
        headers,
        f"An observational cohort study of adults examined {marker} recovery outcomes.",
        filename=f"cohort-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    answer = _ask_answer(
        client,
        headers,
        conversation_id,
        f"What did the studies of {marker} recovery outcomes report?",
    )
    assert answer["status"] == "completed"
    assert {citation["documentId"] for citation in answer["citations"]} == {doc_a, doc_b}
    differences = [
        conflict
        for conflict in answer["conflicts"]
        if conflict["classification"] == "methodology_difference"
    ]
    assert len(differences) == 1
    difference = differences[0]
    assert difference["contradiction"] is False
    assert difference["resolved"] is False
    assert difference["resolution"] is None
    assert "not treated as a direct contradiction" in difference["explanation"]
    assert {side["documentId"] for side in difference["sides"]} == {doc_a, doc_b}
    excerpts = " ".join(side["excerpt"] for side in difference["sides"]).casefold()
    assert "randomized controlled trial" in excerpts
    assert "observational cohort study" in excerpts
    assert not any(
        conflict["classification"] == "contradiction" for conflict in answer["conflicts"]
    )


def test_insufficient_evidence_is_explicit_without_invented_content(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("insufficient")
    _upload(
        client,
        headers,
        f"The {marker} sample was heated to 90 celsius.",
        filename=f"{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    answer = _ask_answer(
        client,
        headers,
        conversation_id,
        "What is the orbital period of zephyrquux?",
    )
    assert answer["status"] == "insufficient_evidence"
    assert answer["content"] == "The selected sources did not provide enough matching evidence."
    assert answer["citations"] == []
    assert answer["conflicts"] == []
    assert answer["unsupportedClaims"] == []
    assert answer["points"] == []
    assert answer["details"]["insufficientEvidence"] is True
    assert answer["details"]["verified"] is True


def test_provider_conflict_prose_and_resolution_are_discarded(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("adversarial")
    _upload(
        client,
        headers,
        f"The {marker} device was calibrated using alpha protocol.",
        filename=f"alpha-{marker}.txt",
    )
    _upload(
        client,
        headers,
        f"The {marker} device was calibrated using beta protocol.",
        filename=f"beta-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)

    def build(request: GenerationRequest) -> ProviderOutput:
        ref_a, source_a = _ref_for(request, "alpha protocol")
        ref_b, source_b = _ref_for(request, "beta protocol")
        quote_a = source_a.text.strip()
        quote_b = source_b.text.strip()
        return ProviderOutput(
            answer=(
                f"The {marker} device was calibrated using alpha protocol [{ref_a}]. "
                f"The {marker} device was calibrated using beta protocol [{ref_b}]."
            ),
            citations=[
                DraftCitation(ref=ref_a, passage_id=str(source_a.passage_id), quote=quote_a),
                DraftCitation(ref=ref_b, passage_id=str(source_b.passage_id), quote=quote_b),
            ],
            claims=[],
            conflicts=[
                DraftConflict(
                    classification="contradiction",
                    summary="Provider summary should not survive.",
                    explanation=(
                        "Provider resolves this: alpha protocol is correct and should "
                        "override beta."
                    ),
                    sides=[
                        DraftConflictSide(ref=ref_a, quote=quote_a),
                        DraftConflictSide(ref=ref_b, quote=quote_b),
                    ],
                )
            ],
        )

    with _override(client, ScriptedProvider(build)):
        answer = _ask_answer(
            client,
            headers,
            conversation_id,
            f"How was the {marker} device calibrated?",
        )
    assert answer["status"] == "completed"
    assert len(answer["citations"]) == 2
    assert len(answer["conflicts"]) == 1
    conflict = answer["conflicts"][0]
    assert conflict["classification"] == "contradiction"
    assert conflict["summary"] == "Sources report contradictory findings."
    assert (
        conflict["explanation"]
        == "Sources report contradictory findings; ResearchOS does not infer a resolution."
    )
    assert "Provider" not in conflict["summary"]
    assert "Provider" not in conflict["explanation"]
    assert conflict["resolved"] is False
    assert conflict["resolution"] is None
    assert len(conflict["sides"]) == 2


# ---------------------------------------------------------------------------
# WP-10.D: follow-up handling
# ---------------------------------------------------------------------------


def test_followup_explain_show_original_and_source_removal(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("followup")
    file_id = _upload(
        client,
        headers,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"original-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    first = _ask_answer(
        client, headers, conversation_id, f"What frequency did the {marker} sensor use?"
    )
    assert first["status"] == "completed"
    assert len(first["citations"]) == 1
    prior_passage_id = first["citations"][0]["passageId"]

    def explain_builder(request: GenerationRequest) -> ProviderOutput:
        ref, source = _ref_for(request, "megahertz")
        quote = source.text.strip()
        return ProviderOutput(
            answer=f"The {marker} sensor operated at 7 megahertz [{ref}].",
            citations=[
                DraftCitation(ref=ref, passage_id=str(source.passage_id), quote=quote)
            ],
            claims=[DraftClaim(text=quote, kind="fact", passage_ids=[ref])],
        )

    with _override(client, ScriptedProvider(explain_builder)):
        explained = _ask_answer(
            client, headers, conversation_id, "Explain point 1"
        )
    assert explained["status"] == "completed"
    assert explained["provider"] == "scripted-generative"
    assert explained["responseMode"] == "generative"
    assert explained["details"]["intent"] == "explain_point"
    assert explained["details"]["followup"] is True
    assert len(explained["citations"]) == 1
    assert explained["citations"][0]["passageId"] == prior_passage_id
    citation_id = explained["citations"][0]["id"]
    explain_quote = explained["citations"][0]["quote"]

    original = _ask_answer(
        client, headers, conversation_id, "Show the original passage"
    )
    assert original["status"] == "completed"
    assert original["provider"] == "direct"
    assert original["responseMode"] == "direct"
    assert original["details"]["intent"] == "show_original_passage"
    assert original["details"]["followup"] is True
    assert original["content"].startswith("Original passage from original-")
    assert explain_quote in original["content"]
    assert len(original["citations"]) == 1
    assert original["citations"][0]["quote"] == explain_quote
    assert original["citations"][0]["passageId"] == prior_passage_id

    _delete_file(client, headers, file_id)
    rows = client.get(
        f"{_assistant()}/conversations/{conversation_id}/messages",
        headers=headers,
    ).json()
    assistant_rows = [row for row in rows if row["role"] == "assistant"]
    assert len(assistant_rows) == 3
    for row in assistant_rows:
        assert row["status"] == "source_unavailable"
        assert row["content"] == "The original evidence is no longer accessible."
        assert row["citations"] == []
        assert row["details"] == {}
        assert row["conflicts"] == []
        assert row["points"] == []

    evidence = client.get(
        f"{_assistant()}/answers/{explained['id']}/evidence", headers=headers
    )
    assert evidence.status_code == 200
    assert evidence.json() == []
    citation = client.get(
        f"{_assistant()}/citations/{citation_id}", headers=headers
    )
    assert citation.status_code == 404

    unavailable = _ask_answer(
        client, headers, conversation_id, "Show the original passage"
    )
    assert unavailable["status"] == "source_unavailable"
    assert unavailable["provider"] == "direct"
    assert unavailable["responseMode"] == "direct"
    assert unavailable["content"] == "The original evidence is no longer accessible."
    assert unavailable["citations"] == []
    assert unavailable["details"] == {}


def test_followup_clarifications_for_ambiguity_and_missing_context(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("ambiguous")
    _upload(
        client,
        headers,
        f"The {marker} alloy sample was heated to 90 celsius.",
        filename=f"heat-{marker}.txt",
    )
    _upload(
        client,
        headers,
        f"The {marker} alloy sample was cooled to 4 celsius.",
        filename=f"cool-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    first = _ask_answer(
        client,
        headers,
        conversation_id,
        f"What temperature was the {marker} alloy sample?",
    )
    assert len(first["citations"]) == 2
    assert len(first["points"]) == 2
    ambiguous = _ask_answer(client, headers, conversation_id, "Explain that point")
    assert ambiguous["status"] == "clarification_required"
    assert ambiguous["provider"] == "researchos"
    assert ambiguous["responseMode"] == "clarification"
    assert ambiguous["citations"] == []
    assert ambiguous["details"]["clarification"] is True
    assert ambiguous["details"]["intent"] == "explain_point"
    assert "Which point do you mean" in ambiguous["content"]

    _, empty_headers = _user(client)
    no_context = _conversation(client, empty_headers, title="No context")
    for question, intent, fragment in (
        ("Explain point 1", "explain_point", "no previous answer point"),
        (
            "Show the original passage",
            "show_original_passage",
            "no previous verified passage",
        ),
        (
            "Find another source for this claim",
            "another_source",
            "no previous cited claim",
        ),
    ):
        response = _ask_answer(client, empty_headers, no_context, question)
        assert response["status"] == "clarification_required", question
        assert response["provider"] == "researchos"
        assert response["responseMode"] == "clarification"
        assert response["citations"] == []
        assert response["details"]["clarification"] is True
        assert response["details"]["intent"] == intent
        assert fragment in response["content"].lower()

    # A single cited passage cannot be compared; clarify explicitly.
    _, single_headers = _user(client)
    single_marker = _marker("single")
    _upload(
        client,
        single_headers,
        f"The {single_marker} reactor operated at 7 megahertz.",
        filename=f"single-{single_marker}.txt",
    )
    single_conversation = _conversation(client, single_headers)
    single = _ask_answer(
        client,
        single_headers,
        single_conversation,
        f"What frequency did the {single_marker} reactor use?",
    )
    assert len(single["citations"]) == 1
    compare = _ask_answer(
        client, single_headers, single_conversation, "Compare the cited findings"
    )
    assert compare["status"] == "clarification_required"
    assert compare["details"]["intent"] == "compare_cited_findings"
    assert compare["citations"] == []
    assert "At least two verified cited passages" in compare["content"]


def test_followup_compare_cited_findings_uses_both_prior_passages(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("compare")
    _upload(
        client,
        headers,
        f"The {marker} reactor operated at 7 megahertz.",
        filename=f"reactor-a-{marker}.txt",
    )
    _upload(
        client,
        headers,
        f"The {marker} reactor operated at 41 megahertz.",
        filename=f"reactor-b-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    first = _ask_answer(
        client,
        headers,
        conversation_id,
        f"What frequency did the {marker} reactor operate at?",
    )
    assert len(first["citations"]) == 2
    prior_ids = {citation["passageId"] for citation in first["citations"]}
    compared = _ask_answer(
        client, headers, conversation_id, "Compare the cited findings"
    )
    assert compared["status"] == "completed"
    assert compared["details"]["intent"] == "compare_cited_findings"
    assert compared["details"]["followup"] is True
    assert {citation["passageId"] for citation in compared["citations"]} == prior_ids


def test_followup_author_limitation_selects_limitation_passage(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("limitation")
    _upload(
        client,
        headers,
        (
            f"The {marker} quartz sensor operated at 7 megahertz. "
            f"A limitation of the {marker} quartz sensor study was a small sample size."
        ),
        filename=f"limitation-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    _ask_answer(
        client,
        headers,
        conversation_id,
        f"What frequency did the {marker} quartz sensor use?",
    )
    limitation = _ask_answer(
        client,
        headers,
        conversation_id,
        "What limitation did the authors report?",
    )
    assert limitation["status"] == "completed"
    assert limitation["details"]["intent"] == "author_limitation"
    assert limitation["details"]["followup"] is True
    assert limitation["citations"]
    assert any(
        "limitation" in citation["quote"].lower()
        or "small sample size" in citation["quote"].lower()
        for citation in limitation["citations"]
    )


def test_followup_another_source_excludes_prior_passage_and_uses_new_document(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("another")
    _upload(
        client,
        headers,
        f"The {marker} catalyst achieved 92 percent yield in ethanol.",
        filename=f"primary-{marker}.txt",
    )
    doc_b = _upload(
        client,
        headers,
        (
            f"Independent replication found the {marker} catalyst achieved "
            "91 percent yield in ethanol."
        ),
        filename=f"replication-{marker}.txt",
    )
    conversation_id = _conversation(client, headers)
    question = f"What yield did the {marker} catalyst achieve?"
    with _override(client, ScriptedProvider(_supported_builder("92 percent"))):
        first = _ask_answer(client, headers, conversation_id, question)
    assert first["status"] == "completed"
    assert len(first["citations"]) == 1
    prior_passage = first["citations"][0]["passageId"]
    prior_quote = first["citations"][0]["quote"]

    another = _ask_answer(
        client, headers, conversation_id, "Find another source for this claim"
    )
    assert another["status"] == "completed"
    assert another["details"]["intent"] == "another_source"
    assert another["details"]["followup"] is True
    assert another["citations"]
    assert len(another["citations"]) == 1
    citation = another["citations"][0]
    assert citation["passageId"] != prior_passage
    assert citation["documentId"] == doc_b
    assert "91 percent" in citation["quote"]
    assert citation["quote"] != prior_quote


def test_followup_same_question_about_another_selected_document(
    client: TestClient,
) -> None:
    _, headers = _user(client)
    marker = _marker("sameq")
    doc_a = _upload(
        client,
        headers,
        f"The {marker} sample produced 7 megahertz resonance.",
        filename=f"alpha-{marker}.txt",
    )
    doc_b = _upload(
        client,
        headers,
        f"The {marker} sample produced 41 megahertz resonance.",
        filename=f"beta-{marker}.txt",
    )
    conversation_id = _conversation(
        client,
        headers,
        title="Selected docs",
        scope="selected",
        documents=[doc_a, doc_b],
    )
    question = f"What frequency did the {marker} sample produce?"
    with _override(client, ScriptedProvider(_supported_builder("7 megahertz"))):
        first = _ask_answer(client, headers, conversation_id, question)
    assert first["status"] == "completed"
    assert len(first["citations"]) == 1
    assert first["citations"][0]["documentId"] == doc_a

    another = _ask_answer(
        client,
        headers,
        conversation_id,
        "Ask the same question about another document",
    )
    assert another["status"] == "completed"
    assert another["details"]["intent"] == "same_question_another_document"
    assert another["details"]["followup"] is True
    assert len(another["citations"]) == 1
    citation = another["citations"][0]
    assert citation["documentId"] == doc_b
    assert "41 megahertz" in citation["quote"]


# ---------------------------------------------------------------------------
# WP-10.E/F: saved answer lifecycle, Trash retention and deleted parents
# ---------------------------------------------------------------------------


def test_saved_answer_link_archive_update_export_and_audit(
    client: TestClient,
) -> None:
    app = cast(Any, client.app)
    user_id, headers = _user(client)
    marker = _marker("saved")
    _upload(
        client,
        headers,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"{marker}.txt",
    )
    conversation_id = _conversation(client, headers, title=f"Saved {marker}")
    question = f"What frequency did the {marker} sensor use?"
    answer = _ask_answer(client, headers, conversation_id, question)
    assert answer["status"] == "completed"
    answer_id = answer["id"]

    p1 = _project(client, headers, f"Project one {marker}")
    p2 = _project(client, headers, f"Project two {marker}")
    deleted_project = _project(client, headers, f"Deleted project {marker}")
    fetched_project = client.get(f"{_ws()}/projects/{deleted_project}", headers=headers)
    assert fetched_project.status_code == 200, fetched_project.text
    deleted = client.delete(
        f"{_ws()}/projects/{deleted_project}",
        headers={**headers, "If-Match": fetched_project.headers["etag"]},
    )
    assert deleted.status_code == 200, deleted.text

    _seed_user(client, user_id, workspace=OTHER)
    other_headers = _headers(user_id, workspace=OTHER)
    other_project = _project(
        client,
        other_headers,
        f"Other workspace project {marker}",
        workspace=OTHER,
    )

    for bad in (str(uuid4()), other_project, deleted_project):
        rejected = client.post(
            f"{_assistant()}/saved-answers",
            headers=headers,
            json={
                "answer_id": answer_id,
                "title": f"Rejected {marker}",
                "project_id": bad,
            },
        )
        assert rejected.status_code == 404, rejected.text
        assert rejected.json()["code"] == "NOT_FOUND"
    assert client.get(f"{_assistant()}/saved-answers", headers=headers).json() == []

    saved = _save_answer(
        client,
        headers,
        answer_id,
        title=f"Saved {marker}",
        notes="Initial notes",
        tags=["quartz", "sensor"],
        project_id=p1,
    )
    saved_id = saved["id"]
    assert saved["answerId"] == answer_id
    assert saved["title"] == f"Saved {marker}"
    assert saved["notes"] == "Initial notes"
    assert saved["tags"] == ["quartz", "sensor"]
    assert saved["projectId"] == p1
    assert saved["archived"] is False
    assert "assistant.saved_answer.create" in _audit_for(
        app, WORKSPACE, UUID(saved_id)
    )

    listed = client.get(f"{_assistant()}/saved-answers", headers=headers)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [saved_id]
    by_p1 = client.get(
        f"{_assistant()}/saved-answers", headers=headers, params={"projectId": p1}
    )
    assert [row["id"] for row in by_p1.json()] == [saved_id]
    by_p2 = client.get(
        f"{_assistant()}/saved-answers", headers=headers, params={"projectId": p2}
    )
    assert by_p2.json() == []
    assert (
        client.get(
            f"{_assistant()}/saved-answers",
            headers=headers,
            params={"archived": "true"},
        ).json()
        == []
    )

    detail = client.get(f"{_assistant()}/saved-answers/{saved_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["conversationId"] == conversation_id
    assert detail_body["question"] == question
    assert detail_body["answer"]["id"] == answer_id
    assert detail_body["answer"]["status"] == "completed"
    assert len(detail_body["answer"]["citations"]) == 1

    exported = client.get(
        f"{_assistant()}/saved-answers/{saved_id}/export", headers=headers
    )
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"].startswith("application/json")
    assert (
        exported.headers["content-disposition"]
        == 'attachment; filename="researchos-answer.json"'
    )
    assert "private" in exported.headers["cache-control"]
    assert "no-store" in exported.headers["cache-control"]
    assert exported.json() == detail_body

    updated = client.patch(
        f"{_assistant()}/saved-answers/{saved_id}",
        headers=headers,
        json={
            "title": f"Renamed {marker}",
            "notes": "Updated notes",
            "tags": ["alpha", "beta"],
            "projectId": p2,
            "archived": True,
        },
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    assert updated_body["title"] == f"Renamed {marker}"
    assert updated_body["notes"] == "Updated notes"
    assert updated_body["tags"] == ["alpha", "beta"]
    assert updated_body["projectId"] == p2
    assert updated_body["archived"] is True
    assert client.get(f"{_assistant()}/saved-answers", headers=headers).json() == []
    archived = client.get(
        f"{_assistant()}/saved-answers", headers=headers, params={"archived": "true"}
    )
    assert [row["id"] for row in archived.json()] == [saved_id]
    assert (
        client.get(
            f"{_assistant()}/saved-answers", headers=headers, params={"projectId": p1}
        ).json()
        == []
    )
    by_new_project = client.get(
        f"{_assistant()}/saved-answers",
        headers=headers,
        params={"projectId": p2, "archived": "true"},
    )
    assert [row["id"] for row in by_new_project.json()] == [saved_id]

    unlinked = client.patch(
        f"{_assistant()}/saved-answers/{saved_id}",
        headers=headers,
        json={"project_id": None, "archived": False},
    )
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["projectId"] is None
    assert unlinked.json()["archived"] is False
    assert (
        client.get(
            f"{_assistant()}/saved-answers", headers=headers, params={"projectId": p2}
        ).json()
        == []
    )
    active = client.get(f"{_assistant()}/saved-answers", headers=headers)
    assert [row["id"] for row in active.json()] == [saved_id]

    bad_patch = client.patch(
        f"{_assistant()}/saved-answers/{saved_id}",
        headers=headers,
        json={"projectId": other_project},
    )
    assert bad_patch.status_code == 404, bad_patch.text
    still_unlinked = client.get(
        f"{_assistant()}/saved-answers/{saved_id}", headers=headers
    )
    assert still_unlinked.json()["projectId"] is None

    actions = _audit_for(app, WORKSPACE, UUID(saved_id))
    assert actions.count("assistant.saved_answer.create") == 1
    assert actions.count("assistant.saved_answer.update") >= 2


def test_saved_answer_trash_restore_retention_and_permanent_delete(
    client: TestClient,
) -> None:
    app = cast(Any, client.app)
    _, headers = _user(client)
    marker = _marker("trash")
    _upload(
        client,
        headers,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"{marker}.txt",
    )
    conversation_id = _conversation(client, headers, title=f"Trash {marker}")
    answer = _ask_answer(
        client,
        headers,
        conversation_id,
        f"What frequency did the {marker} sensor use?",
    )
    answer_id = answer["id"]
    title = f"Trash saved {marker}"
    saved = _save_answer(client, headers, answer_id, title=title)
    saved_id = saved["id"]

    active_permanent = client.delete(
        f"{_assistant()}/saved-answers/{saved_id}",
        headers=headers,
        params={"permanent": "true"},
    )
    assert active_permanent.status_code == 409, active_permanent.text
    assert active_permanent.json()["code"] == "CONFLICT"

    deleted = client.delete(f"{_assistant()}/saved-answers/{saved_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text
    assert (
        client.get(f"{_assistant()}/saved-answers/{saved_id}", headers=headers).status_code
        == 404
    )
    assert client.get(f"{_assistant()}/saved-answers", headers=headers).json() == []
    trash = client.get(f"{_ws()}/trash", headers=headers, params={"search": title})
    assert trash.status_code == 200, trash.text
    items = [item for item in trash.json()["items"] if item["artifactId"] == saved_id]
    assert len(items) == 1
    item = items[0]
    assert item["artifactType"] == "saved_answer"
    assert item["label"] == title
    assert item["artifact"]["answerId"] == answer_id
    expires = datetime.fromisoformat(str(item["expiresAt"]).replace("Z", "+00:00"))
    assert expires > datetime.now(UTC) + timedelta(days=29)

    restored = client.post(
        f"{_assistant()}/saved-answers/{saved_id}/restore", headers=headers
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["id"] == saved_id
    assert restored.json()["title"] == title
    assert restored.json()["archived"] is False
    assert (
        client.get(f"{_assistant()}/saved-answers/{saved_id}", headers=headers).status_code
        == 200
    )
    remaining = client.get(
        f"{_ws()}/trash", headers=headers, params={"search": title}
    ).json()["items"]
    assert all(row["artifactId"] != saved_id for row in remaining)

    assert (
        client.delete(f"{_assistant()}/saved-answers/{saved_id}", headers=headers).status_code
        == 204
    )
    blocked_delete = client.delete(
        f"{_assistant()}/saved-answers/{saved_id}",
        headers=headers,
        params={"permanent": "true"},
    )
    assert blocked_delete.status_code == 409, blocked_delete.text
    assert blocked_delete.json()["code"] == "CONFLICT"
    blocked_post = client.post(
        f"{_assistant()}/saved-answers/{saved_id}/permanent", headers=headers
    )
    assert blocked_post.status_code == 409, blocked_post.text
    assert blocked_post.json()["code"] == "CONFLICT"

    expired_at = datetime.now(UTC) - timedelta(days=31)
    with _db_session(app, WORKSPACE) as session:
        row = session.get(SavedResearchAnswer, UUID(saved_id))
        assert row is not None
        row.deleted_at = expired_at
        trash_rows = list(
            session.scalars(
                select(TrashItem).where(
                    TrashItem.workspace_id == WORKSPACE,
                    TrashItem.artifact_type == "saved_answer",
                    TrashItem.artifact_id == UUID(saved_id),
                )
            )
        )
        assert trash_rows
        for trash_row in trash_rows:
            trash_row.expires_at = expired_at + timedelta(days=30)
        session.commit()

    gone_restore = client.post(
        f"{_assistant()}/saved-answers/{saved_id}/restore", headers=headers
    )
    assert gone_restore.status_code == 410, gone_restore.text
    assert gone_restore.json()["code"] == "GONE"
    gone_create = client.post(
        f"{_assistant()}/saved-answers",
        headers=headers,
        json={
            "answerId": answer_id,
            "title": f"Recreate {marker}",
            "notes": "",
            "tags": [],
        },
    )
    assert gone_create.status_code == 410, gone_create.text
    assert gone_create.json()["code"] == "GONE"

    purged = client.post(
        f"{_assistant()}/saved-answers/{saved_id}/permanent", headers=headers
    )
    assert purged.status_code == 204, purged.text
    with _db_session(app, WORKSPACE) as session:
        assert session.get(SavedResearchAnswer, UUID(saved_id)) is None
        assert (
            list(
                session.scalars(
                    select(TrashItem).where(TrashItem.artifact_id == UUID(saved_id))
                )
            )
            == []
        )
    assert "assistant.saved_answer.permanent_delete" in _audit_for(
        app, WORKSPACE, UUID(saved_id)
    )

    recreated = _save_answer(client, headers, answer_id, title=f"Recreated {marker}")
    recreated_id = recreated["id"]
    assert recreated_id != saved_id
    assert (
        client.delete(
            f"{_assistant()}/saved-answers/{recreated_id}", headers=headers
        ).status_code
        == 204
    )
    with _db_session(app, WORKSPACE) as session:
        row = session.get(SavedResearchAnswer, UUID(recreated_id))
        assert row is not None
        row.deleted_at = expired_at
        for trash_row in session.scalars(
            select(TrashItem).where(TrashItem.artifact_id == UUID(recreated_id))
        ):
            trash_row.expires_at = expired_at + timedelta(days=30)
        session.commit()
    deleted_permanent = client.delete(
        f"{_assistant()}/saved-answers/{recreated_id}",
        headers=headers,
        params={"permanent": "true"},
    )
    assert deleted_permanent.status_code == 204, deleted_permanent.text
    with _db_session(app, WORKSPACE) as session:
        assert session.get(SavedResearchAnswer, UUID(recreated_id)) is None
        assert (
            list(
                session.scalars(
                    select(TrashItem).where(TrashItem.artifact_id == UUID(recreated_id))
                )
            )
            == []
        )
    actions = _audit_for(app, WORKSPACE, UUID(saved_id))
    assert "assistant.saved_answer.delete" in actions
    assert "assistant.saved_answer.restore" in actions
    assert "assistant.saved_answer.permanent_delete" in actions


def test_saved_answer_respects_deleted_sources_and_conversations(
    client: TestClient,
) -> None:
    # Part A: the source document is deleted after the answer was saved.
    _, headers = _user(client)
    marker_a = _marker("srcgone")
    file_a = _upload(
        client,
        headers,
        f"The {marker_a} sensor operated at 7 megahertz.",
        filename=f"{marker_a}.txt",
    )
    conv_a = _conversation(client, headers, title=f"Source gone {marker_a}")
    question_a = f"What frequency did the {marker_a} sensor use?"
    answer_a = _ask_answer(client, headers, conv_a, question_a)
    citation_a_id = answer_a["citations"][0]["id"]
    saved_a = _save_answer(
        client, headers, answer_a["id"], title=f"Source gone {marker_a}"
    )
    saved_a_id = saved_a["id"]
    assert (
        client.get(
            f"{_assistant()}/citations/{citation_a_id}", headers=headers
        ).status_code
        == 200
    )

    _delete_file(client, headers, file_a)
    detail = client.get(f"{_assistant()}/saved-answers/{saved_a_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["question"] == question_a
    assert body["answer"]["status"] == "source_unavailable"
    assert (
        body["answer"]["content"]
        == "The original evidence is no longer accessible."
    )
    assert body["answer"]["citations"] == []
    assert body["answer"]["details"] == {}
    assert body["answer"]["conflicts"] == []
    assert body["answer"]["points"] == []
    assert body["answer"]["unsupportedClaims"] == []
    exported = client.get(
        f"{_assistant()}/saved-answers/{saved_a_id}/export", headers=headers
    )
    assert exported.status_code == 200, exported.text
    assert exported.json() == body
    evidence = client.get(
        f"{_assistant()}/answers/{answer_a['id']}/evidence", headers=headers
    )
    assert evidence.status_code == 200
    assert evidence.json() == []
    assert (
        client.get(
            f"{_assistant()}/citations/{citation_a_id}", headers=headers
        ).status_code
        == 404
    )

    # Part B: the conversation is deleted while the source is still available.
    _, headers_b = _user(client)
    marker_b = _marker("convgone")
    _upload(
        client,
        headers_b,
        f"The {marker_b} sensor operated at 7 megahertz.",
        filename=f"{marker_b}.txt",
    )
    conv_b = _conversation(client, headers_b, title=f"Conversation gone {marker_b}")
    question_b = f"What frequency did the {marker_b} sensor use?"
    answer_b = _ask_answer(client, headers_b, conv_b, question_b)
    citation_b_id = answer_b["citations"][0]["id"]
    saved_b = _save_answer(
        client, headers_b, answer_b["id"], title=f"Conversation gone {marker_b}"
    )
    saved_b_id = saved_b["id"]
    assert (
        client.get(
            f"{_assistant()}/citations/{citation_b_id}", headers=headers_b
        ).status_code
        == 200
    )

    deleted = client.delete(
        f"{_assistant()}/conversations/{conv_b}", headers=headers_b
    )
    assert deleted.status_code == 204, deleted.text
    assert (
        client.get(
            f"{_assistant()}/conversations/{conv_b}", headers=headers_b
        ).status_code
        == 404
    )
    assert client.get(f"{_assistant()}/conversations", headers=headers_b).json() == []
    assert (
        client.get(
            f"{_assistant()}/conversations/{conv_b}/messages", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/conversations/{conv_b}/messages/{answer_b['id']}",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/saved-answers/{saved_b_id}", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/saved-answers/{saved_b_id}/export", headers=headers_b
        ).status_code
        == 404
    )
    assert client.get(f"{_assistant()}/saved-answers", headers=headers_b).json() == []
    assert (
        client.post(
            f"{_assistant()}/saved-answers/{saved_b_id}/restore", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"{_assistant()}/saved-answers/{saved_b_id}",
            headers=headers_b,
            json={"title": "Should not update"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{_assistant()}/saved-answers/{saved_b_id}", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/answers/{answer_b['id']}/evidence", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/citations/{citation_b_id}", headers=headers_b
        ).status_code
        == 404
    )
    blocked_ask = _ask(client, headers_b, conv_b, "What else is known?")
    assert blocked_ask.status_code == 404
    assert _stream(client, headers_b, conv_b, "What else is known?", key=str(uuid4()))[0] == 404


# ---------------------------------------------------------------------------
# WP-10.H: cross-user, cross-workspace and runtime-role isolation
# ---------------------------------------------------------------------------


def test_cross_user_and_cross_workspace_isolation(client: TestClient) -> None:
    user_a, headers_a = _user(client)
    marker = _marker("iso")
    _upload(
        client,
        headers_a,
        f"The {marker} sensor operated at 7 megahertz.",
        filename=f"{marker}.txt",
    )
    conversation_id = _conversation(client, headers_a, title=f"Isolated {marker}")
    answer = _ask_answer(
        client,
        headers_a,
        conversation_id,
        f"What frequency did the {marker} sensor use?",
    )
    answer_id = answer["id"]
    citation_id = answer["citations"][0]["id"]
    request_id = answer["requestId"]
    assert request_id
    saved = _save_answer(
        client, headers_a, answer_id, title=f"Isolated {marker}"
    )
    saved_id = saved["id"]

    _, headers_b = _user(client)
    assert client.get(f"{_assistant()}/conversations", headers=headers_b).json() == []
    for path in (
        f"/conversations/{conversation_id}",
        f"/conversations/{conversation_id}/messages",
        f"/conversations/{conversation_id}/messages/{answer_id}",
    ):
        assert (
            client.get(f"{_assistant()}{path}", headers=headers_b).status_code == 404
        ), path
    assert (
        client.patch(
            f"{_assistant()}/conversations/{conversation_id}",
            headers=headers_b,
            json={"title": "Hijack"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{_assistant()}/conversations/{conversation_id}", headers=headers_b
        ).status_code
        == 404
    )
    assert _ask(client, headers_b, conversation_id, "What?").status_code == 404
    assert (
        _stream(client, headers_b, conversation_id, "What?", key=str(uuid4()))[0] == 404
    )
    assert (
        client.post(
            f"{_assistant()}/conversations/{conversation_id}/messages/{request_id}/cancel",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/answers/{answer_id}/evidence", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/citations/{citation_id}", headers=headers_b
        ).status_code
        == 404
    )
    assert client.get(f"{_assistant()}/saved-answers", headers=headers_b).json() == []
    assert (
        client.get(
            f"{_assistant()}/saved-answers/{saved_id}", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant()}/saved-answers/{saved_id}/export", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"{_assistant()}/saved-answers/{saved_id}",
            headers=headers_b,
            json={"title": "Hijack"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{_assistant()}/saved-answers/{saved_id}", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{_assistant()}/saved-answers/{saved_id}/restore", headers=headers_b
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{_assistant()}/saved-answers/{saved_id}",
            headers=headers_b,
            params={"permanent": "true"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{_assistant()}/saved-answers/{saved_id}/permanent", headers=headers_b
        ).status_code
        == 404
    )

    # The same user authenticated in another workspace sees none of workspace A.
    _seed_user(client, user_a, workspace=OTHER)
    other_headers = _headers(user_a, workspace=OTHER)
    assert (
        client.get(f"{_assistant(OTHER)}/conversations", headers=other_headers).json()
        == []
    )
    assert (
        client.get(
            f"{_assistant(OTHER)}/conversations/{conversation_id}",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant(OTHER)}/conversations/{conversation_id}/messages",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{_assistant(OTHER)}/conversations/{conversation_id}/messages/{request_id}/cancel",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant(OTHER)}/answers/{answer_id}/evidence",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant(OTHER)}/citations/{citation_id}", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.get(f"{_assistant(OTHER)}/saved-answers", headers=other_headers).json()
        == []
    )
    assert (
        client.get(
            f"{_assistant(OTHER)}/saved-answers/{saved_id}", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{_assistant(OTHER)}/saved-answers/{saved_id}/export",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"{_assistant(OTHER)}/saved-answers/{saved_id}",
            headers=other_headers,
            json={"title": "Hijack"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{_assistant(OTHER)}/saved-answers/{saved_id}/restore",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{_assistant(OTHER)}/saved-answers/{saved_id}",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{_assistant(OTHER)}/saved-answers/{saved_id}/permanent",
            headers=other_headers,
        ).status_code
        == 404
    )

    # Owner still has intact access to every object.
    own_conversations = client.get(
        f"{_assistant()}/conversations", headers=headers_a
    )
    assert [row["id"] for row in own_conversations.json()] == [conversation_id]
    assert (
        client.get(
            f"{_assistant()}/conversations/{conversation_id}/messages",
            headers=headers_a,
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{_assistant()}/answers/{answer_id}/evidence", headers=headers_a
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{_assistant()}/citations/{citation_id}", headers=headers_a
        ).status_code
        == 200
    )
    own_saved = client.get(f"{_assistant()}/saved-answers", headers=headers_a)
    assert [row["id"] for row in own_saved.json()] == [saved_id]
    assert (
        client.get(
            f"{_assistant()}/saved-answers/{saved_id}/export", headers=headers_a
        ).status_code
        == 200
    )


def test_runtime_role_assistant_rls_isolation(
    database_url: str, tmp_path: Path
) -> None:
    runtime_url = os.environ.get("RESEARCHOS_RUNTIME_TEST_DATABASE_URL")
    if not runtime_url:
        pytest.skip("RESEARCHOS_RUNTIME_TEST_DATABASE_URL is not set")

    a, b = uuid4(), uuid4()
    seed_settings = build_test_settings(
        database_url=database_url,
        database_pool_size=10,
        dev_workspace_id=a,
        dev_workspace_ids=(a, b),
        dev_identity_autoprovision=True,
        storage_local_root=tmp_path / "seed-storage",
        assistant_provider="local",
    )
    seeded: dict[str, dict[str, Any]] = {}
    seed_app = create_app(seed_settings)
    with TestClient(seed_app) as owner:
        for key, workspace in (("a", a), ("b", b)):
            headers = {"X-Workspace-Id": str(workspace)}
            marker = _marker(f"rls-{key}")
            _upload(
                owner,
                headers,
                f"The {marker} sensor operated at 7 megahertz.",
                filename=f"{marker}.txt",
                workspace=workspace,
            )
            conversation_id = _conversation(
                owner, headers, title=f"RLS {key}", workspace=workspace
            )
            question = f"What frequency did the {marker} sensor use?"
            answer = _ask_answer(
                owner, headers, conversation_id, question, workspace=workspace
            )
            saved = _save_answer(
                owner,
                headers,
                answer["id"],
                title=f"Saved RLS {key}",
                workspace=workspace,
            )
            info: dict[str, Any] = {
                "conversation_id": conversation_id,
                "answer_id": answer["id"],
                "citation_id": answer["citations"][0]["id"],
                "saved_id": saved["id"],
            }
            if key == "a":
                extra_answer = _ask_answer(
                    owner, headers, conversation_id, question, workspace=workspace
                )
                extra_saved = _save_answer(
                    owner,
                    headers,
                    extra_answer["id"],
                    title=f"Trash RLS {key}",
                    workspace=workspace,
                )
                trashed = owner.delete(
                    f"{_assistant(workspace)}/saved-answers/{extra_saved['id']}",
                    headers=headers,
                )
                assert trashed.status_code == 204, trashed.text
                info["extra_saved_id"] = extra_saved["id"]
            seeded[key] = info

    runtime_settings = build_test_settings(
        database_url=runtime_url,
        database_pool_size=1,
        database_pool_overflow=0,
        database_require_runtime_role=True,
        dev_workspace_id=a,
        dev_workspace_ids=(a, b),
        storage_local_root=tmp_path / "runtime-storage",
        assistant_provider="local",
    )
    runtime_app = create_app(runtime_settings)
    with TestClient(runtime_app) as runtime:
        headers_a = {"X-Workspace-Id": str(a)}
        headers_b = {"X-Workspace-Id": str(b)}

        conversations_a = runtime.get(
            f"{_assistant(a)}/conversations", headers=headers_a
        )
        assert conversations_a.status_code == 200, conversations_a.text
        assert [row["id"] for row in conversations_a.json()] == [
            seeded["a"]["conversation_id"]
        ]
        conversations_b = runtime.get(
            f"{_assistant(b)}/conversations", headers=headers_b
        )
        assert [row["id"] for row in conversations_b.json()] == [
            seeded["b"]["conversation_id"]
        ]

        assert (
            runtime.get(
                f"{_assistant(a)}/conversations/{seeded['b']['conversation_id']}",
                headers=headers_a,
            ).status_code
            == 404
        )
        assert (
            runtime.get(
                f"{_assistant(a)}/answers/{seeded['b']['answer_id']}/evidence",
                headers=headers_a,
            ).status_code
            == 404
        )
        assert (
            runtime.get(
                f"{_assistant(a)}/citations/{seeded['b']['citation_id']}",
                headers=headers_a,
            ).status_code
            == 404
        )
        assert (
            runtime.get(
                f"{_assistant(a)}/saved-answers/{seeded['b']['saved_id']}",
                headers=headers_a,
            ).status_code
            == 404
        )
        assert (
            runtime.get(
                f"{_assistant(a)}/saved-answers/{seeded['b']['saved_id']}/export",
                headers=headers_a,
            ).status_code
            == 404
        )
        saved_a = runtime.get(f"{_assistant(a)}/saved-answers", headers=headers_a)
        assert [row["id"] for row in saved_a.json()] == [seeded["a"]["saved_id"]]
        saved_b = runtime.get(f"{_assistant(b)}/saved-answers", headers=headers_b)
        assert [row["id"] for row in saved_b.json()] == [seeded["b"]["saved_id"]]
        assert (
            runtime.get(
                f"{_assistant(a)}/saved-answers/{seeded['a']['saved_id']}/export",
                headers=headers_a,
            ).status_code
            == 200
        )
        assert (
            runtime.get(
                f"{_assistant(b)}/citations/{seeded['b']['citation_id']}",
                headers=headers_b,
            ).status_code
            == 200
        )
        trash_a = runtime.get(f"{_ws(a)}/trash", headers=headers_a)
        assert [row["artifactId"] for row in trash_a.json()["items"]] == [
            seeded["a"]["extra_saved_id"]
        ]
        assert runtime.get(f"{_ws(b)}/trash", headers=headers_b).json()["items"] == []

        tables = (
            "research_conversations",
            "research_messages",
            "research_citations",
            "saved_research_answers",
            "trash_items",
        )
        engine = runtime_app.state.engine
        with engine.begin() as connection:
            for table in tables:
                assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table
            connection.execute(
                text("SELECT set_config('app.workspace_id', :workspace, true)"),
                {"workspace": str(a)},
            )
            assert {
                table: connection.scalar(text(f"SELECT count(*) FROM {table}"))
                for table in tables
            } == {
                "research_conversations": 1,
                "research_messages": 4,
                "research_citations": 2,
                "saved_research_answers": 2,
                "trash_items": 1,
            }
            assert (
                connection.execute(
                    text(
                        "UPDATE research_conversations SET title = title "
                        "WHERE id = :id RETURNING id"
                    ),
                    {"id": seeded["b"]["conversation_id"]},
                ).first()
                is None
            )
            assert (
                connection.execute(
                    text(
                        "DELETE FROM saved_research_answers "
                        "WHERE id = :id RETURNING id"
                    ),
                    {"id": seeded["b"]["saved_id"]},
                ).first()
                is None
            )
            assert (
                connection.execute(
                    text(
                        "UPDATE research_citations SET quotation = quotation "
                        "WHERE id = :id RETURNING id"
                    ),
                    {"id": seeded["b"]["citation_id"]},
                ).first()
                is None
            )
            with pytest.raises(DBAPIError) as rejected, connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE saved_research_answers SET workspace_id = :target "
                        "WHERE id = :id"
                    ),
                    {"target": str(b), "id": seeded["a"]["saved_id"]},
                )
            assert getattr(rejected.value.orig, "sqlstate", None) == "42501"

        with engine.begin() as connection:
            connection.execute(
                text("SELECT set_config('app.workspace_id', :workspace, true)"),
                {"workspace": str(b)},
            )
            assert {
                table: connection.scalar(text(f"SELECT count(*) FROM {table}"))
                for table in tables
            } == {
                "research_conversations": 1,
                "research_messages": 2,
                "research_citations": 1,
                "saved_research_answers": 1,
                "trash_items": 0,
            }
            assert (
                connection.execute(
                    text(
                        "DELETE FROM research_conversations "
                        "WHERE id = :id RETURNING id"
                    ),
                    {"id": seeded["a"]["conversation_id"]},
                ).first()
                is None
            )
            assert (
                connection.execute(
                    text(
                        "UPDATE research_messages SET content = content "
                        "WHERE id = :id RETURNING id"
                    ),
                    {"id": seeded["a"]["answer_id"]},
                ).first()
                is None
            )
        with engine.connect() as connection:
            for table in tables:
                assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table
