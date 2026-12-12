"""Unit tests for audit hashing, diffing, and redaction."""

from __future__ import annotations

from app.audit.events import (
    SYSTEM_ACTOR_ID,
    canonical_json,
    diff_fields,
    is_sensitive_key,
    record_hash,
    redact_mapping,
)


def test_canonical_json_is_key_order_independent() -> None:
    assert canonical_json({"b": 2, "a": 1}) == canonical_json({"a": 1, "b": 2})


def test_record_hash_is_stable_and_none_aware() -> None:
    assert record_hash(None) is None
    first = record_hash({"title": "A", "version": 1})
    second = record_hash({"version": 1, "title": "A"})
    assert first == second
    assert first is not None
    assert len(first) == 64


def test_record_hash_changes_with_value() -> None:
    assert record_hash({"title": "A"}) != record_hash({"title": "B"})


def test_diff_fields_for_create_update_and_delete() -> None:
    after = {"id": "1", "title": "A", "version": 1}
    assert diff_fields(None, after) == ["id", "title", "version"]
    assert diff_fields(after, None) == ["id", "title", "version"]

    changed = {"id": "1", "title": "B", "version": 2}
    assert diff_fields(after, changed) == ["title", "version"]


def test_is_sensitive_key_matches_common_secret_names() -> None:
    for key in (
        "password",
        "apiKey",
        "api_key",
        "clientSecret",
        "accessToken",
        "refresh_token",
        "authorization",
    ):
        assert is_sensitive_key(key), key
    assert not is_sensitive_key("title")
    assert not is_sensitive_key("version")


def test_redact_mapping_recurses_and_preserves_shapes() -> None:
    payload = {
        "title": "safe",
        "apiKey": "sk-live-123",
        "nested": {"accessToken": "abc", "count": 2},
        "items": [{"password": "hunter2", "label": "ok"}],
    }
    redacted = redact_mapping(payload)
    assert redacted["title"] == "safe"
    assert redacted["apiKey"] == "[REDACTED]"
    assert redacted["nested"]["accessToken"] == "[REDACTED]"
    assert redacted["nested"]["count"] == 2
    assert redacted["items"][0]["password"] == "[REDACTED]"
    assert redacted["items"][0]["label"] == "ok"


def test_system_actor_id_is_stable() -> None:
    assert str(SYSTEM_ACTOR_ID) == "00000000-0000-7000-8000-000000000000"
