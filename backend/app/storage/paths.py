"""Filename sanitization, workspace-scoped storage keys, and path-traversal guards."""

from __future__ import annotations

import ntpath
import posixpath
import re
from urllib.parse import quote
from uuid import UUID

from app.core.errors import AppError, ErrorCode, FieldError
from app.storage.base import StorageSecurityError

_ASCII_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")
_STORAGE_KEY_RE = re.compile(
    r"^workspaces/(?P<workspace>[0-9a-f-]{36})/documents/(?P<storage>[0-9a-f-]{36})/(?P<name>[A-Za-z0-9._-]+)$"
)
MAX_FILENAME_LENGTH = 255


def _invalid_filename(message: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        message,
        errors=[FieldError(field="filename", code="INVALID_FILENAME", message=message)],
    )


def _reject_traversal_tokens(raw: str) -> None:
    if "\x00" in raw:
        raise _invalid_filename("Filename must not contain null bytes.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise _invalid_filename("Filename must not contain control characters.")
    stripped = raw.strip()
    if not stripped:
        raise _invalid_filename("Filename must not be empty.")
    if _WINDOWS_DRIVE.match(stripped) or stripped.startswith(("/", "\\")):
        raise _invalid_filename("Filename must not contain directory paths.")
    if "/" in stripped or "\\" in stripped:
        raise _invalid_filename("Filename must not contain path separators.")
    if stripped in {".", ".."} or ".." in stripped.replace("\\", "/").split("/"):
        raise _invalid_filename("Filename must not contain path traversal sequences.")


def sanitize_display_filename(raw_filename: str) -> str:
    """Validate and normalize a user-supplied filename for metadata display."""
    _reject_traversal_tokens(raw_filename)
    cleaned = " ".join(raw_filename.strip().split())
    if len(cleaned) <= MAX_FILENAME_LENGTH:
        return cleaned
    stem, dot, ext = cleaned.rpartition(".")
    if dot and len(ext) < 32:
        allowed_stem = max(1, MAX_FILENAME_LENGTH - len(ext) - 1)
        return f"{stem[:allowed_stem]}.{ext}"
    return cleaned[:MAX_FILENAME_LENGTH]


def sanitize_storage_filename(raw_filename: str) -> str:
    """Produce an ASCII-safe object-key filename component with preserved extension."""
    display = sanitize_display_filename(raw_filename)
    base = posixpath.basename(ntpath.basename(display))
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""

    safe_stem = _ASCII_UNSAFE.sub("_", stem).strip("._-") or "document"
    safe_ext = _ASCII_UNSAFE.sub("", ext.lower())
    candidate = f"{safe_stem}.{safe_ext}" if safe_ext else safe_stem
    if len(candidate) > MAX_FILENAME_LENGTH:
        if safe_ext:
            max_stem = max(1, MAX_FILENAME_LENGTH - len(safe_ext) - 1)
            candidate = f"{safe_stem[:max_stem]}.{safe_ext}"
        else:
            candidate = safe_stem[:MAX_FILENAME_LENGTH]
    return candidate


def build_storage_key(workspace_id: UUID, storage_id: UUID, raw_filename: str) -> str:
    """Build a workspace-isolated, traversal-safe storage object key."""
    safe_name = sanitize_storage_filename(raw_filename)
    key = f"workspaces/{workspace_id}/documents/{storage_id}/{safe_name}"
    return validate_storage_key(key, expected_workspace_id=workspace_id)


def validate_storage_key(
    storage_key: str,
    *,
    expected_workspace_id: UUID | None = None,
) -> str:
    """Verify a storage key conforms strictly to the workspace-scoped layout."""
    if not storage_key or "\x00" in storage_key or "\\" in storage_key:
        raise StorageSecurityError("Invalid storage key.")
    match = _STORAGE_KEY_RE.fullmatch(storage_key)
    if match is None:
        raise StorageSecurityError("Storage key does not match workspace document layout.")
    try:
        key_workspace = UUID(match.group("workspace"))
        UUID(match.group("storage"))
    except ValueError as exc:
        raise StorageSecurityError("Storage key contains invalid UUID segments.") from exc
    if expected_workspace_id is not None and key_workspace != expected_workspace_id:
        raise StorageSecurityError("Storage key belongs to a different workspace.")
    return storage_key


def safe_content_disposition(filename: str) -> str:
    """Build a header-injection-safe RFC 5987 Content-Disposition attachment value."""
    single_line = filename.replace("\r", " ").replace("\n", " ").strip() or "document"
    ascii_fallback = (
        _ASCII_UNSAFE.sub("_", single_line.replace('"', "_")).strip("._") or "document"
    )
    encoded = quote(single_line, safe="")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


__all__ = [
    "MAX_FILENAME_LENGTH",
    "build_storage_key",
    "safe_content_disposition",
    "sanitize_display_filename",
    "sanitize_storage_filename",
    "validate_storage_key",
]
