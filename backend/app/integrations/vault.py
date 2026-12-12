"""Secret vault abstraction for integration credentials.

WP-9 never writes a provider secret to the relational database. Connection DTOs
and the ``integrations`` table keep only non-secret configuration plus the last
four characters. The full value is handed to a vault implementation.

The default implementation is process-local and in-memory, which is honest for
simulated integrations: nothing is persisted, so nothing can leak from a
database backup. A production deployment swaps in a KMS-backed implementation
through the same protocol; route code depends only on the protocol.
"""

from __future__ import annotations

from threading import RLock
from typing import Protocol
from uuid import UUID


class SecretVault(Protocol):
    """Minimal write/read/delete contract for provider secrets."""

    def store(self, workspace_id: UUID, reference: str, secret: str) -> None:
        """Store ``secret`` under a workspace-scoped reference."""

    def retrieve(self, workspace_id: UUID, reference: str) -> str | None:
        """Return the secret, or ``None`` when it is not present."""

    def delete(self, workspace_id: UUID, reference: str) -> None:
        """Delete one secret. Missing secrets are a no-op."""

    def delete_connection(self, workspace_id: UUID, connection_id: UUID) -> None:
        """Delete every secret belonging to one connection."""


class InMemorySecretVault:
    """Thread-safe, process-local vault used by tests and simulated providers."""

    def __init__(self) -> None:
        self._values: dict[tuple[str, str], str] = {}
        self._lock = RLock()

    def store(self, workspace_id: UUID, reference: str, secret: str) -> None:
        with self._lock:
            self._values[(str(workspace_id), reference)] = secret

    def retrieve(self, workspace_id: UUID, reference: str) -> str | None:
        with self._lock:
            return self._values.get((str(workspace_id), reference))

    def delete(self, workspace_id: UUID, reference: str) -> None:
        with self._lock:
            self._values.pop((str(workspace_id), reference), None)

    def delete_connection(self, workspace_id: UUID, connection_id: UUID) -> None:
        prefix = f"integration:{connection_id}:"
        with self._lock:
            stale = [
                key
                for key in self._values
                if key[0] == str(workspace_id) and key[1].startswith(prefix)
            ]
            for key in stale:
                del self._values[key]

    def __len__(self) -> int:
        with self._lock:
            return len(self._values)


__all__ = ["InMemorySecretVault", "SecretVault"]
