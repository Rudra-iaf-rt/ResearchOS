"""Optimistic concurrency and idempotent create helpers.

``If-Match`` carries the version the client last read. A mismatch returns
``409 VERSION_CONFLICT`` with the current representation so the client can
reload or merge. Missing preconditions return ``428 PRECONDITION_REQUIRED``.

``Idempotency-Key`` on POST stores the request hash and the final response in
the same transaction as the domain write. Replaying the same key and body
returns the stored response; reusing the key with a different body returns
``409 IDEMPOTENCY_KEY_REUSED``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.identity.principal import Principal
from app.models.idempotency import IdempotencyKey

IDEMPOTENCY_TTL = timedelta(hours=24)
IDEMPOTENCY_LEASE = timedelta(minutes=5)
MAX_IDEMPOTENCY_KEY_LENGTH = 200


@dataclass(frozen=True, slots=True)
class IdempotentReplay:
    """A stored response returned when an idempotency key is replayed."""

    status_code: int
    body: dict[str, Any]
    headers: dict[str, str]


def parse_if_match(raw: str | None) -> int:
    """Return the version from an ``If-Match`` header.

    Accepts ``"3"``, ``3``, and ``W/"3"``. A missing or blank header is a
    precondition failure; a malformed value is a bad request.
    """
    if raw is None or not raw.strip():
        raise AppError(
            ErrorCode.PRECONDITION_REQUIRED,
            "This request requires an If-Match header with the current resource version.",
        )

    value = raw.strip()
    if value.startswith("W/"):
        value = value[2:].strip()
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        value = value[1:-1].strip()
    if value == "*":
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "If-Match must name a concrete version for this endpoint.",
        )

    try:
        version = int(value)
    except ValueError as exc:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "If-Match must be a quoted integer version.",
        ) from exc

    if version < 1:
        raise AppError(ErrorCode.BAD_REQUEST, "If-Match must be a positive version.")
    return version


def require_version(current: int, expected: int, current_body: dict[str, Any]) -> None:
    """Raise ``VERSION_CONFLICT`` unless ``current`` equals ``expected``."""
    if current != expected:
        raise AppError(
            ErrorCode.VERSION_CONFLICT,
            "The record changed since you loaded it.",
            extra={"current": current_body},
            headers={"ETag": f'"{current}"'},
        )


def request_hash(method: str, path: str, payload: Any) -> str:
    """Stable SHA-256 over the method, path, and canonical JSON body."""
    canonical = json.dumps(
        {"method": method.upper(), "path": path, "body": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_key(key: str) -> None:
    if not key.strip():
        raise AppError(ErrorCode.BAD_REQUEST, "Idempotency-Key must not be blank.")
    if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"Idempotency-Key must not exceed {MAX_IDEMPOTENCY_KEY_LENGTH} characters.",
        )


def _select_existing(
    session: Session,
    *,
    workspace_id: UUID,
    actor_id: UUID,
    method: str,
    path: str,
    key: str,
) -> IdempotencyKey | None:
    statement = (
        select(IdempotencyKey)
        .where(
            IdempotencyKey.workspace_id == workspace_id,
            IdempotencyKey.actor_id == actor_id,
            IdempotencyKey.method == method,
            IdempotencyKey.path == path,
            IdempotencyKey.key == key,
            IdempotencyKey.deleted_at.is_(None),
        )
        .with_for_update()
    )
    return session.execute(statement).scalar_one_or_none()


def begin_idempotent(
    session: Session,
    principal: Principal,
    key: str | None,
    method: str,
    path: str,
    payload: Any,
    *,
    stale_check: Callable[[UUID], bool] | None = None,
) -> tuple[IdempotencyKey | None, IdempotentReplay | None]:
    """Reserve an operation-scoped idempotency key or return a stored replay.

    The scope is ``(workspace, actor, method, path, key)``. Returns ``(row,
    None)`` for a first request (or a reclaimed expired lease) and ``(None,
    replay)`` when the same operation and body were already processed.

    ``stale_check`` is supplied by single-resource creates. It receives the
    stored ``result_id`` and returns ``True`` when that record no longer exists,
    in which case a stale replay is rejected instead of returning the old body.
    """
    if key is None:
        return None, None
    _validate_key(key)

    digest = request_hash(method, path, payload)
    now = datetime.now(UTC)
    normalized_method = method.upper()

    for _ in range(2):
        existing = _select_existing(
            session,
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            method=normalized_method,
            path=path,
            key=key,
        )
        if existing is not None:
            if existing.request_hash != digest:
                raise AppError(
                    ErrorCode.IDEMPOTENCY_KEY_REUSED,
                    "This Idempotency-Key was already used with a different request.",
                    extra={"key": key},
                )
            if existing.status == 0 or existing.response_status is None:
                if existing.in_progress_until is None or existing.in_progress_until <= now:
                    # The previous attempt crashed or was abandoned. Reclaim its
                    # lease and execute this request; the row is never deleted.
                    existing.in_progress_until = now + IDEMPOTENCY_LEASE
                    existing.expires_at = now + IDEMPOTENCY_TTL
                    session.flush()
                    return existing, None
                raise AppError(
                    ErrorCode.CONFLICT,
                    "A request with this Idempotency-Key is still in progress.",
                    extra={"key": key},
                )
            if (
                stale_check is not None
                and existing.result_id is not None
                and stale_check(existing.result_id)
            ):
                raise AppError(
                    ErrorCode.IDEMPOTENCY_REPLAY_STALE,
                    "The original response refers to a record that no longer exists. "
                    "Retry with a new Idempotency-Key.",
                    extra={"key": key, "resultId": str(existing.result_id)},
                )
            headers = {
                str(name): str(value)
                for name, value in (existing.response_headers or {}).items()
            }
            return None, IdempotentReplay(
                status_code=existing.response_status,
                body=dict(existing.response_body or {}),
                headers=headers,
            )

        row = IdempotencyKey(
            workspace_id=principal.workspace_id,
            key=key,
            actor_id=principal.user_id,
            method=normalized_method,
            path=path,
            request_hash=digest,
            status=0,
            in_progress_until=now + IDEMPOTENCY_LEASE,
            expires_at=now + IDEMPOTENCY_TTL,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        try:
            session.flush()
            return row, None
        except IntegrityError:
            # Another request inserted the same scope first. Roll back and
            # re-read; the next iteration replays, reclaims, or conflicts.
            session.rollback()

    raise AppError(
        ErrorCode.CONFLICT,
        "A concurrent request with this Idempotency-Key is still in progress.",
        extra={"key": key},
    )


def complete_idempotent(
    row: IdempotencyKey,
    status_code: int,
    body: dict[str, Any],
    headers: dict[str, Any],
    *,
    result_id: UUID | None = None,
) -> None:
    """Store the final response on a reserved key before the transaction commits."""
    row.status = status_code
    row.response_status = status_code
    row.response_body = body
    row.response_headers = headers
    if result_id is not None:
        row.result_id = result_id


__all__ = [
    "IDEMPOTENCY_LEASE",
    "IDEMPOTENCY_TTL",
    "IdempotentReplay",
    "begin_idempotent",
    "complete_idempotent",
    "parse_if_match",
    "request_hash",
    "require_version",
]
