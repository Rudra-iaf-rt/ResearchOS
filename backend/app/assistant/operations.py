"""Thread-safe registry of active assistant generation operations.

The assistant streaming endpoint runs provider generation on a dedicated event
loop in a worker thread while SSE events are consumed by the request thread.
Cancellation requests arrive on another request thread, so the registry uses a
threading lock and schedules task cancellation with ``call_soon_threadsafe``.

Completion and cancellation are serialized by the same lock. Whoever wins the
lock decides the terminal state: once an operation is claimed as cancelled a
completion can no longer persist, and once completion is claimed a late cancel
observes the completed state instead of racing it.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

OperationState = Literal["running", "cancelling", "cancelled", "completed", "failed"]
TerminalState = Literal["cancelled", "completed", "failed"]

_TERMINAL: frozenset[str] = frozenset({"cancelled", "completed", "failed"})
_RETENTION = timedelta(hours=1)
_MAX_OPERATIONS = 2000


@dataclass
class Operation:
    request_id: UUID
    workspace_id: UUID
    conversation_id: UUID
    owner_id: UUID
    state: OperationState = "running"
    cancel_event: threading.Event = field(default_factory=threading.Event)
    loop: asyncio.AbstractEventLoop | None = None
    task: asyncio.Task[Any] | None = None
    message_id: UUID | None = None
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    finished: threading.Event = field(default_factory=threading.Event)

    def snapshot(self) -> dict[str, object]:
        return {
            "requestId": str(self.request_id),
            "conversationId": str(self.conversation_id),
            "state": self.state,
            "messageId": str(self.message_id) if self.message_id else None,
            "cancelRequested": self.cancel_event.is_set() or self.state == "cancelling",
            "createdAt": self.created_at.isoformat().replace("+00:00", "Z"),
            "finishedAt": (
                self.finished_at.isoformat().replace("+00:00", "Z")
                if self.finished_at is not None
                else None
            ),
        }


class AssistantOperationRegistry:
    """Track in-flight generations and coordinate cancellation races."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._operations: dict[UUID, Operation] = {}

    def _prune_locked(self, now: datetime) -> None:
        stale = [
            request_id
            for request_id, operation in self._operations.items()
            if operation.state in _TERMINAL
            and operation.finished_at is not None
            and now - operation.finished_at > _RETENTION
        ]
        for request_id in stale:
            self._operations.pop(request_id, None)
        if len(self._operations) > _MAX_OPERATIONS:
            terminal = sorted(
                (
                    operation
                    for operation in self._operations.values()
                    if operation.state in _TERMINAL and operation.finished_at is not None
                ),
                key=lambda item: item.finished_at or item.created_at,
            )
            for operation in terminal[: len(self._operations) - _MAX_OPERATIONS]:
                self._operations.pop(operation.request_id, None)

    def register(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        owner_id: UUID,
        request_id: UUID | None = None,
    ) -> Operation:
        now = datetime.now(UTC)
        with self._lock:
            self._prune_locked(now)
            identifier = request_id or uuid4()
            existing = self._operations.get(identifier)
            if existing is not None and existing.state not in _TERMINAL:
                return existing
            operation = Operation(
                request_id=identifier,
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                owner_id=owner_id,
                created_at=now,
            )
            self._operations[identifier] = operation
            return operation

    def bind_execution(
        self, request_id: UUID, *, loop: asyncio.AbstractEventLoop, task: asyncio.Task[Any]
    ) -> None:
        with self._lock:
            operation = self._operations.get(request_id)
            if operation is None:
                return
            operation.loop = loop
            operation.task = task
            if operation.cancel_event.is_set() and operation.state == "running":
                operation.state = "cancelling"

    def get(self, request_id: UUID) -> Operation | None:
        with self._lock:
            return self._operations.get(request_id)

    def snapshot(self, operation: Operation) -> dict[str, object]:
        with self._lock:
            return operation.snapshot()

    def request_cancel(
        self,
        request_id: UUID,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        owner_id: UUID,
    ) -> Operation | None:
        """Request cancellation; only the owning scope may observe or cancel it."""
        with self._lock:
            operation = self._operations.get(request_id)
            if operation is None:
                return None
            if (
                operation.workspace_id != workspace_id
                or operation.conversation_id != conversation_id
                or operation.owner_id != owner_id
            ):
                return None
            if operation.state == "running":
                operation.state = "cancelling"
                operation.cancel_event.set()
            elif operation.state == "cancelling":
                operation.cancel_event.set()
            task = operation.task
            loop = operation.loop
            if (
                operation.state in {"cancelling", "cancelled"}
                and task is not None
                and loop is not None
                and not task.done()
                and loop.is_running()
            ):
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(task.cancel)
            return operation

    def cancel_requested(self, request_id: UUID) -> bool:
        with self._lock:
            operation = self._operations.get(request_id)
            if operation is None:
                return False
            return operation.cancel_event.is_set() or operation.state == "cancelling"

    def complete(
        self,
        request_id: UUID,
        persist: Callable[[], UUID],
    ) -> tuple[bool, Operation | None]:
        """Persist completion unless cancellation won the lock first."""
        with self._lock:
            operation = self._operations.get(request_id)
            if operation is None:
                message_id = persist()
                return True, None
            if operation.state != "running":
                return False, operation
            try:
                message_id = persist()
            except Exception:
                operation.state = "failed"
                operation.finished_at = datetime.now(UTC)
                operation.task = None
                operation.loop = None
                operation.finished.set()
                raise
            operation.message_id = message_id
            operation.state = "completed"
            operation.finished_at = datetime.now(UTC)
            operation.task = None
            operation.loop = None
            operation.finished.set()
            return True, operation

    def cancel_finalize(
        self,
        request_id: UUID,
        persist: Callable[[], UUID],
    ) -> tuple[bool, Operation | None]:
        """Persist a cancelled terminal state if the operation is not terminal."""
        with self._lock:
            operation = self._operations.get(request_id)
            if operation is None:
                message_id = persist()
                return True, None
            if operation.state in _TERMINAL:
                return False, operation
            operation.state = "cancelling"
            operation.cancel_event.set()
            try:
                message_id = persist()
            except Exception:
                operation.state = "failed"
                operation.finished_at = datetime.now(UTC)
                operation.task = None
                operation.loop = None
                operation.finished.set()
                raise
            operation.message_id = message_id
            operation.state = "cancelled"
            operation.finished_at = datetime.now(UTC)
            operation.task = None
            operation.loop = None
            operation.finished.set()
            return True, operation

    def wait_terminal(self, operation: Operation, timeout: float = 5.0) -> bool:
        """Wait until an operation reaches a terminal state or the timeout elapses."""
        if operation.finished.wait(timeout):
            return True
        with self._lock:
            return operation.state in _TERMINAL

    def fail(self, request_id: UUID, error: str) -> Operation | None:
        with self._lock:
            operation = self._operations.get(request_id)
            if operation is None:
                return None
            if operation.state in _TERMINAL:
                return operation
            operation.error = error[:500]
            operation.state = "failed"
            operation.finished_at = datetime.now(UTC)
            operation.task = None
            operation.loop = None
            operation.finished.set()
            return operation


__all__ = ["AssistantOperationRegistry", "Operation", "OperationState", "TerminalState"]
