"""Storage provider factory and FastAPI dependency."""

from __future__ import annotations

from fastapi import Request

from app.core.config import Settings
from app.storage.base import StorageProvider
from app.storage.local import LocalStorageProvider
from app.storage.s3 import S3StorageProvider


def build_storage_provider(settings: Settings) -> StorageProvider:
    """Construct the configured storage provider from application settings."""
    if settings.storage_provider == "local":
        return LocalStorageProvider(
            settings.storage_local_root,
            chunk_size=settings.document_upload_chunk_bytes,
        )

    assert settings.storage_s3_bucket is not None
    assert settings.storage_s3_access_key_id is not None
    assert settings.storage_s3_secret_access_key is not None
    return S3StorageProvider(
        provider_name=settings.storage_provider,
        bucket=settings.storage_s3_bucket,
        region=settings.storage_s3_region,
        access_key_id=settings.storage_s3_access_key_id,
        secret_access_key=settings.storage_s3_secret_access_key,
        endpoint_url=settings.storage_s3_endpoint_url,
        session_token=settings.storage_s3_session_token,
        use_path_style=settings.storage_s3_use_path_style,
        prefix=settings.storage_s3_prefix,
        timeout_seconds=settings.storage_s3_timeout_seconds,
        verify_tls=settings.storage_s3_verify_tls,
        chunk_size=settings.document_upload_chunk_bytes,
    )


def get_storage_provider(request: Request) -> StorageProvider:
    """Return the process-scoped storage provider attached to ``app.state``."""
    provider: StorageProvider = request.app.state.storage_provider
    return provider


__all__ = ["build_storage_provider", "get_storage_provider"]
