"""WP-8 unit tests: envelopes, CSV safety, import mapping, and registry order."""

from __future__ import annotations

import json

import pytest
from app.core.config import DEFAULT_BACKUP_SIGNING_KEY, Settings
from app.core.errors import AppError
from app.data.envelope import (
    canonical_json,
    parse_envelope,
    payload_checksum,
    payload_signature,
    verify_payload,
)
from app.data.export import escape_csv_cell, sanitize_csv_cell
from app.data.imports import (
    duplicate_keys,
    map_record,
    normalize_authors,
    normalize_doi,
    split_list,
    validate_records,
)
from app.data.registry import CORE_COLLECTIONS, EXCLUDED_COLLECTIONS
from app.models.knowledge import Paper

from tests.conftest import build_test_settings

KEY = "unit-test-signing-key"


def _envelope(payload: dict[str, list[dict[str, object]]]) -> dict[str, object]:
    return {
        "kind": "researchos.backup",
        "schemaVersion": 8,
        "appVersion": "0.1.0",
        "manifest": {
            "schemaVersion": 8,
            "workspaceId": "0192f5c0-0000-7000-8000-000000000002",
            "appVersion": "0.1.0",
            "checksum": payload_checksum(payload),
            "signature": payload_signature(payload, KEY),
            "signatureAlgorithm": "HMAC-SHA256",
            "complete": True,
        },
        "payload": payload,
    }


def test_canonical_json_is_stable() -> None:
    left = {"b": [1, 2], "a": {"z": True, "y": None}}
    right = {"a": {"y": None, "z": True}, "b": [1, 2]}
    assert canonical_json(left) == canonical_json(right)


def test_checksum_and_signature_detect_tampering() -> None:
    payload = {"projects": [{"id": "p1", "title": "Alpha"}]}
    checksum = payload_checksum(payload)
    signature = payload_signature(payload, KEY)
    verify_payload(payload, checksum=checksum, signature=signature, signing_key=KEY)

    tampered = {"projects": [{"id": "p1", "title": "Beta"}]}
    with pytest.raises(AppError, match="checksum"):
        verify_payload(tampered, checksum=checksum, signature=signature, signing_key=KEY)
    with pytest.raises(AppError, match="signature"):
        verify_payload(
            payload,
            checksum=payload_checksum(payload),
            signature=signature,
            signing_key="a-different-key",
        )


def test_verify_requires_both_values() -> None:
    with pytest.raises(AppError, match="checksum"):
        verify_payload({}, checksum=None, signature="x", signing_key=KEY)
    with pytest.raises(AppError, match="signature"):
        verify_payload({}, checksum="x", signature=None, signing_key=KEY)


def test_parse_envelope_rejects_unknown_kind_and_future_schema() -> None:
    payload: dict[str, list[dict[str, object]]] = {"projects": []}
    envelope = _envelope(payload)
    assert parse_envelope(json.dumps(envelope))["kind"] == "researchos.backup"

    envelope["kind"] = "something.else"
    with pytest.raises(AppError, match="kind"):
        parse_envelope(envelope)

    envelope = _envelope(payload)
    envelope["schemaVersion"] = 9
    with pytest.raises(AppError, match="schema version"):
        parse_envelope(envelope)


def test_parse_envelope_rejects_non_array_collection() -> None:
    envelope = _envelope({"projects": []})
    envelope["payload"] = {"projects": {"id": "p1"}}
    with pytest.raises(AppError, match="arrays"):
        parse_envelope(envelope)


def test_csv_formula_guard_matches_frontend_behaviour() -> None:
    for dangerous in ("=1+1", "+cmd", "-2+3", "@SUM(A1)", "\tvalue", "\rvalue"):
        guarded = sanitize_csv_cell(dangerous)
        assert guarded == f"'{dangerous}"
        assert escape_csv_cell(dangerous).startswith("\"'")
    assert sanitize_csv_cell("plain") == "plain"
    assert escape_csv_cell('a"b') == '"a""b"'


def test_normalize_doi_and_lists() -> None:
    assert normalize_doi("https://doi.org/10.1000/ABC") == "10.1000/ABC"
    assert normalize_doi("doi: 10.1000/xyz") == "10.1000/xyz"
    assert split_list("one; two | three") == ["one", "two", "three"]
    assert normalize_authors("Doe, Jane and Roe, Richard") == ["Jane Doe", "Richard Roe"]
    assert normalize_authors("Ada Lovelace; Alan Turing") == ["Ada Lovelace", "Alan Turing"]


def test_map_record_uses_mapping_and_coerces_year() -> None:
    mapped = map_record(
        {"T": "A paper", "Y": "published 2021", "DOI": "https://doi.org/10.1/x"},
        {"title": "T", "year": "Y", "doi": "DOI"},
        None,
    )
    assert mapped["title"] == "A paper"
    assert mapped["year"] == 2021
    assert mapped["doi"] == "10.1/x"
    assert mapped["projectId"] is None


def test_validate_records_ignores_client_status_and_mapped() -> None:
    records = [
        {
            "sourceIndex": 0,
            "values": {"Title": "", "Year": "2020"},
            "status": "valid",
            "mapped": {"title": "Client supplied"},
        },
        {
            "sourceIndex": 1,
            "values": {"Title": "Valid paper", "Year": "2022"},
            "status": "invalid",
            "mapped": {"title": "Ignored"},
        },
        {
            "sourceIndex": 2,
            "values": {"Title": "Bad year", "Year": "1500"},
            "status": "valid",
        },
    ]
    result = validate_records(records, {"title": "Title", "year": "Year"}, None, [])
    statuses = [record["status"] for record in result.records]
    assert statuses == ["invalid", "valid", "invalid"]
    assert result.records[0]["mapped"]["title"] == ""
    assert result.summary == {
        "total": 3,
        "valid": 1,
        "invalid": 2,
        "duplicates": 0,
        "imported": 0,
        "skipped": 0,
        "failed": 0,
    }


def test_validate_records_detects_doi_external_and_title_duplicates() -> None:
    papers = [
        Paper(title="Existing", year=2020, doi="10.1000/existing", external_id="ext-1"),
        Paper(title="Another", year=2019, doi=None, external_id=None),
    ]
    records = [
        {"sourceIndex": 0, "values": {"T": "New", "D": "10.1000/existing"}},
        {"sourceIndex": 1, "values": {"T": "New", "E": "ext-1"}},
        {"sourceIndex": 2, "values": {"T": "Another", "Y": "2019"}},
        {"sourceIndex": 3, "values": {"T": "Another", "Y": "2019"}},
        {"sourceIndex": 4, "values": {"T": "Unique", "Y": "2019"}},
    ]
    result = validate_records(
        records,
        {"title": "T", "year": "Y", "doi": "D", "externalId": "E"},
        None,
        papers,
    )
    assert [record["status"] for record in result.records] == [
        "duplicate",
        "duplicate",
        "duplicate",
        "duplicate",
        "valid",
    ]
    assert result.summary["duplicates"] == 4
    assert result.summary["valid"] == 1


def test_duplicate_keys_are_stable() -> None:
    keys = duplicate_keys(
        {"doi": "10.1000/ABC", "externalId": " ext ", "title": "A Title!", "year": 2020}
    )
    assert keys == [
        "doi:10.1000/abc",
        "ext:ext",
        "title:atitle:2020",
    ]


def test_registry_is_dependency_ordered_and_excludes_secrets() -> None:
    order = {spec.name: spec.order for spec in CORE_COLLECTIONS}
    assert len(order) == len(CORE_COLLECTIONS)
    for spec in CORE_COLLECTIONS:
        for reference in spec.references:
            assert reference.target in order
            if reference.target != spec.name:
                assert order[reference.target] < order[spec.name]
    assert {"integrations", "apiKeys", "webhooks", "importJobs"} <= set(EXCLUDED_COLLECTIONS)


def test_backup_signing_key_must_not_be_empty() -> None:
    with pytest.raises(ValueError):
        build_test_settings(backup_signing_key="   ")
    settings = build_test_settings(backup_signing_key=DEFAULT_BACKUP_SIGNING_KEY)
    assert isinstance(settings, Settings)
    assert settings.uses_development_backup_key
    assert not build_test_settings(backup_signing_key="a-real-key").uses_development_backup_key
