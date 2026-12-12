"""Unit tests for WP-9 provider adapters, validation, and the secret vault.

These tests never touch PostgreSQL. They cover the contract that production DTOs
have no demo-only account literals, that simulation is explicit metadata, and
that a provider secret can only live in the vault.
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from app.integrations.providers import (
    API_KEY_SCOPES,
    EVENT_OPTIONS,
    GITHUB,
    GOOGLE_DRIVE,
    ORCID,
    PROVIDER_BY_ID,
    PROVIDERS,
    SIMULATED_ENVIRONMENT,
    SLACK,
    ZOTERO,
    build_preview,
    derive_account_label,
    public_config,
    secret_last_four,
    validate_config,
    validate_webhook_url,
)
from app.integrations.vault import InMemorySecretVault

DEMO_ONLY_LITERALS = (
    "northlight",
    "demo library",
    "demo account",
    "demo folder",
    "not configured",
    "0000-0002-1825-0097",
)


# --- provider catalogue ----------------------------------------------------


def test_provider_catalogue_has_no_demo_account_literals() -> None:
    blob = json.dumps(
        [
            {
                "id": provider.id,
                "name": provider.name,
                "description": provider.description,
                "fields": [
                    {
                        "key": field.key,
                        "label": field.label,
                        "placeholder": field.placeholder,
                        "help": field.help,
                    }
                    for field in provider.config_fields
                ],
            }
            for provider in PROVIDERS
        ]
    ).lower()
    for literal in DEMO_ONLY_LITERALS:
        assert literal not in blob, f"demo-only literal leaked: {literal}"


def test_provider_registry_is_complete() -> None:
    assert set(PROVIDER_BY_ID) == {"zotero", "orcid", "google-drive", "github", "slack"}
    for provider in PROVIDERS:
        assert provider.name
        assert provider.description
    assert API_KEY_SCOPES
    assert EVENT_OPTIONS


def test_account_label_is_derived_from_user_configuration() -> None:
    assert derive_account_label(ZOTERO, {"libraryId": "1234567"}) == "1234567"
    assert derive_account_label(ORCID, {"orcidId": "0000-0002-1825-0098"}) == "0000-0002-1825-0098"
    assert derive_account_label(GITHUB, {"username": "my-lab"}) == "my-lab"
    assert derive_account_label(GOOGLE_DRIVE, {"folderName": "Shared datasets"}) == (
        "Shared datasets"
    )
    assert derive_account_label(SLACK, {"channel": "#lab"}) == "#lab"


def test_secret_fields_are_stripped_from_public_configuration() -> None:
    config = {"apiKey": "super-secret-1234", "libraryId": "42", "libraryType": "user"}
    assert public_config(ZOTERO, config) == {"libraryId": "42", "libraryType": "user"}
    assert secret_last_four(ZOTERO, config) == "1234"
    assert secret_last_four(ZOTERO, {"libraryId": "42"}) is None


# --- validation ------------------------------------------------------------


def test_zotero_requires_a_secret_only_when_none_is_stored() -> None:
    missing = validate_config(ZOTERO, {}, has_secret=False)
    assert {issue["field"] for issue in missing} == {"apiKey", "libraryId", "libraryType"}

    with_secret = validate_config(
        ZOTERO, {"libraryId": "42", "libraryType": "user"}, has_secret=True
    )
    assert with_secret == []

    with_new_secret = validate_config(
        ZOTERO,
        {"apiKey": "abcd1234", "libraryId": "42", "libraryType": "user"},
        has_secret=False,
    )
    assert with_new_secret == []


def test_orcid_identifier_format_is_validated() -> None:
    assert validate_config(ORCID, {"orcidId": "0000-0002-1825-0097"}, has_secret=False) == []
    assert validate_config(ORCID, {"orcidId": "0000-0002-1825-009X"}, has_secret=False) == []
    invalid = validate_config(ORCID, {"orcidId": "not-an-id"}, has_secret=False)
    assert invalid
    assert invalid[0]["field"] == "orcidId"


def test_github_username_and_drive_folder_are_validated() -> None:
    invalid_github = validate_config(GITHUB, {"username": "not a username"}, has_secret=False)
    assert invalid_github
    assert invalid_github[0]["field"] == "username"

    invalid_drive = validate_config(
        GOOGLE_DRIVE, {"folderId": "http://drive.google.com/x"}, has_secret=False
    )
    assert invalid_drive
    assert invalid_drive[0]["field"] == "folderId"

    valid_drive = validate_config(
        GOOGLE_DRIVE, {"folderId": "https://drive.google.com/drive/folders/abc"}, has_secret=False
    )
    assert valid_drive == []


# --- deterministic previews ------------------------------------------------


def test_preview_is_deterministic_and_marks_simulation() -> None:
    first = build_preview(ZOTERO)
    second = build_preview(ZOTERO)
    assert first == second
    assert first["simulated"] is True
    assert first["environment"] == SIMULATED_ENVIRONMENT
    assert first["provider_id"] == "zotero"
    assert len(first["items"]) == 4
    assert all(item["action"] in {"create", "skip"} for item in first["items"])


def test_preview_marks_duplicate_by_doi_title_and_external_id() -> None:
    preview = build_preview(
        ZOTERO,
        existing_dois={"10.1016/j.tics.2024.01.004"},
        existing_titles={"A reproducible pipeline for high-density EEG preprocessing"},
        existing_external_ids={"ZOTERO-DEMO-0003"},
    )
    by_id = {item["external_id"]: item for item in preview["items"]}
    assert by_id["ZOTERO-DEMO-0001"]["duplicate"] is True
    assert by_id["ZOTERO-DEMO-0002"]["duplicate"] is True
    assert by_id["ZOTERO-DEMO-0003"]["duplicate"] is True
    assert by_id["ZOTERO-DEMO-0004"]["duplicate"] is False
    assert any("already exist" in warning for warning in preview["warnings"])


def test_preview_selection_and_repository_filters() -> None:
    selected = build_preview(ZOTERO, selection=["ZOTERO-DEMO-0002"])
    assert [item["external_id"] for item in selected["items"]] == ["ZOTERO-DEMO-0002"]

    one_repo = build_preview(GITHUB, repository="eeg-preprocessing-pipeline")
    assert [item["title"] for item in one_repo["items"]] == ["eeg-preprocessing-pipeline"]

    unknown = build_preview(GITHUB, repository="missing-repo")
    assert unknown["items"] == []
    assert any("was not found" in warning for warning in unknown["warnings"])


def test_provider_without_sync_capability_returns_an_empty_preview() -> None:
    preview = build_preview(SLACK)
    assert preview["items"] == []
    assert preview["simulated"] is True
    assert preview["environment"] == SIMULATED_ENVIRONMENT
    assert preview["warnings"]


# --- webhook URL safety ----------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/hook",
        "https://localhost/hook",
        "https://127.0.0.1/hook",
        "https://10.0.0.5/hook",
        "https://user:pass@example.com/hook",
        "https://example.local/hook",
        "https://service.internal/hook",
        "file:///etc/passwd",
        "",
    ],
)
def test_webhook_url_rejects_unsafe_targets(url: str) -> None:
    assert validate_webhook_url(url) is not None


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.example.com/researchos",
        "https://api.example.org:8443/webhook",
    ],
)
def test_webhook_url_accepts_public_https_targets(url: str) -> None:
    assert validate_webhook_url(url) is None


# --- secret vault ----------------------------------------------------------


def test_vault_round_trip_and_workspace_isolation() -> None:
    vault = InMemorySecretVault()
    workspace = uuid4()
    other_workspace = uuid4()
    connection_id = uuid4()

    vault.store(workspace, f"integration:{connection_id}:apiKey", "secret-value")
    assert vault.retrieve(workspace, f"integration:{connection_id}:apiKey") == "secret-value"
    assert vault.retrieve(other_workspace, f"integration:{connection_id}:apiKey") is None
    assert len(vault) == 1

    vault.delete(workspace, f"integration:{connection_id}:apiKey")
    assert vault.retrieve(workspace, f"integration:{connection_id}:apiKey") is None


def test_vault_deletes_every_secret_for_one_connection_only() -> None:
    vault = InMemorySecretVault()
    workspace = uuid4()
    connection_id = uuid4()
    other_id = uuid4()

    vault.store(workspace, f"integration:{connection_id}:apiKey", "a")
    vault.store(workspace, f"integration:{connection_id}:token", "b")
    vault.store(workspace, f"integration:{other_id}:apiKey", "c")
    vault.delete_connection(workspace, connection_id)

    assert vault.retrieve(workspace, f"integration:{connection_id}:apiKey") is None
    assert vault.retrieve(workspace, f"integration:{connection_id}:token") is None
    assert vault.retrieve(workspace, f"integration:{other_id}:apiKey") == "c"
