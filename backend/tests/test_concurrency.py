"""Unit tests for optimistic concurrency and idempotency helpers."""

from __future__ import annotations

import pytest
from app.api.concurrency import (
    IDEMPOTENCY_TTL,
    IdempotentReplay,
    parse_if_match,
    request_hash,
    require_version,
)
from app.core.errors import AppError, ErrorCode


def _error(callable_: object, *args: object) -> AppError:
    with pytest.raises(AppError) as excinfo:
        callable_(*args)  # type: ignore[operator]
    return excinfo.value


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('"3"', 3),
        ("3", 3),
        ('W/"7"', 7),
        (' "12" ', 12),
    ],
)
def test_parse_if_match_accepts_quoted_and_weak_versions(raw: str, expected: int) -> None:
    assert parse_if_match(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_parse_if_match_requires_a_precondition(raw: str | None) -> None:
    error = _error(parse_if_match, raw)
    assert error.code is ErrorCode.PRECONDITION_REQUIRED
    assert error.status_code == 428


@pytest.mark.parametrize("raw", ['"*"', "*", '"abc"', "0", "-1", '"1.5"'])
def test_parse_if_match_rejects_malformed_values(raw: str) -> None:
    error = _error(parse_if_match, raw)
    assert error.code is ErrorCode.BAD_REQUEST
    assert error.status_code == 400


def test_require_version_raises_conflict_with_current_entity() -> None:
    current = {"id": "prj_01", "version": 8}
    error = _error(require_version, 8, 3, current)
    assert error.code is ErrorCode.VERSION_CONFLICT
    assert error.status_code == 409
    assert error.extra["current"] == current
    assert error.headers["ETag"] == '"8"'


def test_require_version_passes_on_match() -> None:
    require_version(4, 4, {"version": 4})


def test_request_hash_is_stable_across_key_order() -> None:
    first = request_hash("post", "/api/v1/workspaces/w/projects", {"a": 1, "b": 2})
    second = request_hash("POST", "/api/v1/workspaces/w/projects", {"b": 2, "a": 1})
    assert first == second
    assert len(first) == 64


def test_request_hash_changes_with_body_method_and_path() -> None:
    base = request_hash("POST", "/api/v1/workspaces/w/projects", {"title": "A"})
    assert base != request_hash("POST", "/api/v1/workspaces/w/projects", {"title": "B"})
    assert base != request_hash("POST", "/api/v1/workspaces/w/tasks", {"title": "A"})
    assert base != request_hash("PUT", "/api/v1/workspaces/w/projects", {"title": "A"})


def test_idempotency_ttl_is_24_hours() -> None:
    assert IDEMPOTENCY_TTL.total_seconds() == 24 * 60 * 60


def test_replay_dataclass_is_frozen() -> None:
    replay = IdempotentReplay(status_code=201, body={"id": "1"}, headers={})
    with pytest.raises(AttributeError):
        replay.status_code = 200  # type: ignore[misc]
