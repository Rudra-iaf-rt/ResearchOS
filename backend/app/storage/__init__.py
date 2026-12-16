"""Document upload validation, path safety, and object storage abstractions."""

from app.storage.base import (
    StorageError,
    StorageIntegrityError,
    StorageObjectNotFoundError,
    StorageProvider,
    StorageSecurityError,
    StorageUnavailableError,
    StoredObject,
)
from app.storage.factory import build_storage_provider, get_storage_provider
from app.storage.local import LocalStorageProvider
from app.storage.s3 import S3StorageProvider

__all__ = [
    "LocalStorageProvider",
    "S3StorageProvider",
    "StorageError",
    "StorageIntegrityError",
    "StorageObjectNotFoundError",
    "StorageProvider",
    "StorageSecurityError",
    "StorageUnavailableError",
    "StoredObject",
    "build_storage_provider",
    "get_storage_provider",
]
