"""Local filesystem object storage provider for development and testing."""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

from app.storage.base import (
    StorageIntegrityError,
    StorageObjectNotFoundError,
    StorageSecurityError,
    StorageUnavailableError,
    StoredObject,
)
from app.storage.paths import validate_storage_key


class LocalStorageProvider:
    """Stores document binaries on the local filesystem under a confined root."""

    def __init__(self, root_dir: Path, *, chunk_size: int = 65536) -> None:
        self._root_dir = root_dir.resolve()
        self._chunk_size = chunk_size

    @property
    def provider_name(self) -> str:
        return "local"

    def _resolve_target(self, storage_key: str) -> Path:
        validated = validate_storage_key(storage_key)
        target = (self._root_dir / validated).resolve()
        if not target.is_relative_to(self._root_dir):
            raise StorageSecurityError("Resolved storage path escaped storage root.")
        return target

    def put_file(
        self,
        *,
        storage_key: str,
        file_path: Path,
        size: int,
        checksum_sha256: str,
        content_type: str,
    ) -> StoredObject:
        del content_type  # Stored as metadata in PostgreSQL; local FS stores raw bytes.
        target = self._resolve_target(storage_key)
        tmp_path: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_tmp = tempfile.mkstemp(
                prefix=".tmp-",
                suffix=".obj",
                dir=str(target.parent),
            )
            tmp_path = Path(raw_tmp)
            os.close(fd)

            hasher = hashlib.sha256()
            written = 0
            with file_path.open("rb") as src, tmp_path.open("wb") as dst:
                while True:
                    chunk = src.read(self._chunk_size)
                    if not chunk:
                        break
                    dst.write(chunk)
                    hasher.update(chunk)
                    written += len(chunk)

            digest = hasher.hexdigest()
            if written != size or digest != checksum_sha256.lower():
                raise StorageIntegrityError("Checksum or byte size mismatch while persisting file.")

            os.replace(tmp_path, target)
            tmp_path = None
            return StoredObject(
                storage_key=storage_key,
                size=written,
                checksum_sha256=digest,
                provider=self.provider_name,
                etag=digest,
            )
        except StorageIntegrityError:
            raise
        except OSError as exc:
            raise StorageUnavailableError(
                "Local document storage could not persist the file."
            ) from exc
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def open_stream(self, storage_key: str, *, chunk_size: int = 65536) -> Iterator[bytes]:
        target = self._resolve_target(storage_key)
        try:
            handle = target.open("rb")
        except FileNotFoundError as exc:
            raise StorageObjectNotFoundError("Stored document binary was not found.") from exc
        except OSError as exc:
            raise StorageUnavailableError(
                "Local document storage could not read the file."
            ) from exc

        def _stream() -> Iterator[bytes]:
            try:
                while True:
                    chunk = handle.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk
            except OSError as exc:
                raise StorageUnavailableError(
                    "Local document storage interrupted while reading the file."
                ) from exc
            finally:
                handle.close()

        return _stream()

    def head(self, storage_key: str) -> StoredObject | None:
        target = self._resolve_target(storage_key)
        try:
            stat = target.stat()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise StorageUnavailableError("Local document storage is unavailable.") from exc
        return StoredObject(
            storage_key=storage_key,
            size=int(stat.st_size),
            checksum_sha256="",
            provider=self.provider_name,
        )

    def verify_checksum(self, storage_key: str, expected_sha256: str) -> bool:
        hasher = hashlib.sha256()
        for chunk in self.open_stream(storage_key, chunk_size=self._chunk_size):
            hasher.update(chunk)
        return hasher.hexdigest() == expected_sha256.lower()

    def delete(self, storage_key: str) -> None:
        target = self._resolve_target(storage_key)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise StorageUnavailableError(
                "Local document storage could not delete the file."
            ) from exc


__all__ = ["LocalStorageProvider"]
