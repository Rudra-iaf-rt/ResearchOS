"""Storage abstraction interfaces and error taxonomy for document binaries."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class StorageError(Exception):
    """Base error raised by document storage backends."""


class StorageUnavailableError(StorageError):
    """Raised when the configured storage backend fails or is unreachable."""


class StorageObjectNotFoundError(StorageError):
    """Raised when a requested binary object does not exist in storage."""


class StorageIntegrityError(StorageError):
    """Raised when a stored object fails size or SHA-256 verification."""


class StorageSecurityError(StorageError):
    """Raised when a storage key violates workspace or path-safety rules."""


@dataclass(frozen=True, slots=True)
class StoredObject:
    """Metadata returned by a storage backend for a stored object."""

    storage_key: str
    size: int
    checksum_sha256: str
    provider: str
    etag: str | None = None


class StorageProvider(Protocol):
    """Protocol implemented by local, S3, and MinIO object storage backends."""

    @property
    def provider_name(self) -> str:
        """Identifier for the active storage provider (local, s3, minio)."""
        ...

    def put_file(
        self,
        *,
        storage_key: str,
        file_path: Path,
        size: int,
        checksum_sha256: str,
        content_type: str,
    ) -> StoredObject:
        """Stream a staged file to durable object storage and verify integrity."""
        ...

    def open_stream(self, storage_key: str, *, chunk_size: int = 65536) -> Iterator[bytes]:
        """Yield binary chunks from storage without buffering the full object."""
        ...

    def head(self, storage_key: str) -> StoredObject | None:
        """Return metadata for an object, or ``None`` if it is absent."""
        ...

    def verify_checksum(self, storage_key: str, expected_sha256: str) -> bool:
        """Stream the stored object and compare its SHA-256 digest."""
        ...

    def delete(self, storage_key: str) -> None:
        """Delete an object if present (idempotent)."""
        ...


__all__ = [
    "StorageError",
    "StorageIntegrityError",
    "StorageObjectNotFoundError",
    "StorageProvider",
    "StorageSecurityError",
    "StorageUnavailableError",
    "StoredObject",
]
