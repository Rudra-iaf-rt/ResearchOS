"""Simulated provider catalog and deterministic sync previews (WP-9).

The backend mirrors the provider contract in ``src/features/integrations`` but
never calls a network. Simulation is explicit metadata (``simulated`` and
``environment``) rather than a demo-only account literal in a production DTO.
Account labels are derived from the user's own configuration.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

SIMULATED_ENVIRONMENT = "demo"

EVENT_OPTIONS: tuple[str, ...] = (
    "project.created",
    "project.updated",
    "notebook.updated",
    "research_log.created",
    "experiment_run.completed",
    "hypothesis.updated",
    "decision.created",
    "snapshot.created",
    "review.approved",
    "comment.created",
    "import.completed",
    "export.completed",
    "backup.restored",
    "integration.connected",
    "integration.synced",
    "webhook.changed",
)

API_KEY_SCOPES: tuple[str, ...] = (
    "papers:read",
    "papers:write",
    "experiments:read",
    "reviews:read",
    "comments:read",
    "imports:write",
    "exports:read",
)


@dataclass(frozen=True, slots=True)
class ConfigField:
    key: str
    label: str
    required: bool = False
    secret: bool = False
    kind: str = "text"
    placeholder: str = ""
    help: str = ""
    options: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderDefinition:
    id: str
    name: str
    description: str
    category: str
    capabilities: tuple[str, ...]
    scopes: tuple[str, ...]
    config_fields: tuple[ConfigField, ...] = field(default_factory=tuple)

    @property
    def secret_fields(self) -> tuple[ConfigField, ...]:
        return tuple(item for item in self.config_fields if item.secret)


ZOTERO = ProviderDefinition(
    id="zotero",
    name="Zotero",
    description="Import references and collections from a reference manager library.",
    category="reference",
    capabilities=("import", "sync_preview"),
    scopes=("library:read", "collections:read"),
    config_fields=(
        ConfigField(
            key="apiKey",
            label="Zotero API key",
            required=True,
            secret=True,
            placeholder="Paste a key (only the last four characters persist)",
        ),
        ConfigField(
            key="libraryId",
            label="Library ID or username",
            required=True,
            placeholder="e.g. 1234567",
        ),
        ConfigField(
            key="libraryType",
            label="Library type",
            required=True,
            kind="select",
            options=(("user", "User library"), ("group", "Group library")),
        ),
    ),
)

ORCID = ProviderDefinition(
    id="orcid",
    name="ORCID",
    description="Display a researcher identity and publication record from an ORCID iD.",
    category="identity",
    capabilities=("import", "identity", "sync_preview"),
    scopes=("profile:read", "works:read"),
    config_fields=(
        ConfigField(
            key="orcidId",
            label="ORCID iD",
            required=True,
            placeholder="0000-0000-0000-0000",
            help="Four groups of four characters, ending in a digit or X.",
        ),
    ),
)

GOOGLE_DRIVE = ProviderDefinition(
    id="google-drive",
    name="Google Drive",
    description="Reference datasets and documents from a shared folder.",
    category="storage",
    capabilities=("import", "file_metadata", "sync_preview"),
    scopes=("drive.metadata:read", "drive.file:read"),
    config_fields=(
        ConfigField(
            key="folderId",
            label="Shared folder ID or URL",
            required=True,
            placeholder="Folder ID or https://drive.google.com/...",
        ),
        ConfigField(
            key="folderName",
            label="Folder display name",
            placeholder="e.g. Shared datasets",
        ),
    ),
)

GITHUB = ProviderDefinition(
    id="github",
    name="GitHub",
    description="Link analysis repositories and commit references to research projects.",
    category="code",
    capabilities=("import", "repository_link", "sync_preview"),
    scopes=("repo:read", "metadata:read"),
    config_fields=(
        ConfigField(
            key="username",
            label="GitHub username or organisation",
            required=True,
            placeholder="e.g. lab-org",
        ),
        ConfigField(
            key="token",
            label="Personal access token",
            secret=True,
            placeholder="Paste a token (only the last four characters persist)",
        ),
    ),
)

SLACK = ProviderDefinition(
    id="slack",
    name="Slack",
    description="Post review and import summaries to a lab channel.",
    category="communication",
    capabilities=(),
    scopes=("channels:read", "chat:write"),
    config_fields=(ConfigField(key="channel", label="Channel name", placeholder="e.g. #lab"),),
)

PROVIDERS: tuple[ProviderDefinition, ...] = (ZOTERO, ORCID, GOOGLE_DRIVE, GITHUB, SLACK)
PROVIDER_BY_ID: dict[str, ProviderDefinition] = {provider.id: provider for provider in PROVIDERS}

ORCID_PATTERN = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
GITHUB_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def normalize_doi(value: str) -> str:
    cleaned = value.strip().lower()
    cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", cleaned)
    cleaned = re.sub(r"^doi:\s*", "", cleaned)
    return cleaned.strip()


def normalize_title(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def split_authors(value: str) -> list[str]:
    if not value:
        return []
    if " and " in value:
        return [item.strip() for item in value.split(" and ") if item.strip()]
    return [item.strip() for item in re.split(r"[;|]", value) if item.strip()]


def validate_config(
    provider: ProviderDefinition,
    config: dict[str, str],
    *,
    has_secret: bool,
) -> list[dict[str, str]]:
    """Return field errors. Errors use the stable ``{field, message}`` shape."""
    issues: list[dict[str, str]] = []
    for field_spec in provider.config_fields:
        value = (config.get(field_spec.key) or "").strip()
        if field_spec.secret:
            if value and len(value) <= 4:
                issues.append(
                    {"field": field_spec.key, "message": "Use more than four characters."}
                )
            elif field_spec.required and not value and not has_secret:
                issues.append(
                    {"field": field_spec.key, "message": f"{field_spec.label} is required."}
                )
            continue
        if field_spec.required and not value:
            issues.append({"field": field_spec.key, "message": f"{field_spec.label} is required."})
            continue
        if not value:
            continue
        if (
            provider.id == "orcid"
            and field_spec.key == "orcidId"
            and not ORCID_PATTERN.match(value.upper())
        ):
            issues.append(
                {
                    "field": "orcidId",
                    "message": "Use the ORCID format 0000-0000-0000-0000 (last may be X).",
                }
            )
        if (
            provider.id == "github"
            and field_spec.key == "username"
            and not GITHUB_PATTERN.match(value)
        ):
            issues.append(
                {
                    "field": "username",
                    "message": "Use a valid GitHub username (letters, numbers, hyphens).",
                }
            )
        if (
            provider.id == "google-drive"
            and field_spec.key == "folderId"
            and (" " in value or ("://" in value and not value.startswith("https://")))
        ):
            issues.append(
                {
                    "field": "folderId",
                    "message": "Use a folder ID or an https:// Drive folder URL.",
                }
            )
    return issues


def public_config(provider: ProviderDefinition, config: dict[str, str]) -> dict[str, str]:
    """Strip secret fields; keep only declared, non-secret values."""
    result: dict[str, str] = {}
    for field_spec in provider.config_fields:
        if field_spec.secret:
            continue
        value = config.get(field_spec.key)
        if value is not None:
            result[field_spec.key] = value
    return result


def secret_last_four(provider: ProviderDefinition, config: dict[str, str]) -> str | None:
    for field_spec in provider.secret_fields:
        value = (config.get(field_spec.key) or "").strip()
        if len(value) > 4:
            return value[-4:]
    return None


def derive_account_label(provider: ProviderDefinition, config: dict[str, str]) -> str:
    if provider.id == "orcid":
        return (config.get("orcidId") or "").strip() or provider.name
    if provider.id == "zotero":
        return (config.get("libraryId") or "").strip() or provider.name
    if provider.id == "github":
        return (config.get("username") or "").strip() or provider.name
    if provider.id == "google-drive":
        return (
            (config.get("folderName") or "").strip()
            or (config.get("folderId") or "").strip()
            or provider.name
        )
    return (config.get("channel") or "").strip() or provider.name


# --- deterministic simulation fixtures ------------------------------------


def _zotero_items() -> list[dict[str, Any]]:
    return [
        {
            "external_id": "ZOTERO-DEMO-0001",
            "title": "Oscillatory mechanisms of visual working memory",
            "kind": "paper",
            "collection": "Working Memory",
            "doi": "10.1016/j.tics.2024.01.004",
            "source_url": "https://doi.org/10.1016/j.tics.2024.01.004",
            "metadata": {
                "provider": "zotero",
                "itemType": "journalArticle",
                "authors": "Jensen, Ole; Bonnefond, Mathilde",
                "year": 2024,
                "journal": "Trends in Cognitive Sciences",
                "doi": "10.1016/j.tics.2024.01.004",
                "tags": "working memory; oscillations; review",
                "citation": "Jensen, O., & Bonnefond, M. (2024). Trends in Cognitive Sciences.",
            },
        },
        {
            "external_id": "ZOTERO-DEMO-0002",
            "title": "A reproducible pipeline for high-density EEG preprocessing",
            "kind": "paper",
            "collection": "Methods & Pipelines",
            "doi": "10.1016/j.jneumeth.2025.110012",
            "source_url": "https://doi.org/10.1016/j.jneumeth.2025.110012",
            "metadata": {
                "provider": "zotero",
                "itemType": "journalArticle",
                "authors": "Rao, Arjun; Chen, Maya",
                "year": 2025,
                "journal": "Journal of Neuroscience Methods",
                "doi": "10.1016/j.jneumeth.2025.110012",
                "tags": "EEG; preprocessing; reproducibility",
                "citation": "Rao, A., & Chen, M. (2025). Journal of Neuroscience Methods.",
            },
        },
        {
            "external_id": "ZOTERO-DEMO-0003",
            "title": "Urban heat exposure and canopy intervention priorities",
            "kind": "paper",
            "collection": "Climate & Cities",
            "doi": "10.1016/j.uclim.2026.100221",
            "source_url": "https://doi.org/10.1016/j.uclim.2026.100221",
            "metadata": {
                "provider": "zotero",
                "itemType": "journalArticle",
                "authors": "Nair, Priya; Alvarez, Tomas",
                "year": 2026,
                "journal": "Urban Climate",
                "doi": "10.1016/j.uclim.2026.100221",
                "tags": "urban heat; remote sensing; climate",
                "citation": "Nair, P., & Alvarez, T. (2026). Urban Climate.",
            },
        },
        {
            "external_id": "ZOTERO-DEMO-0004",
            "title": "Photocatalytic hydrogen evolution on doped oxide heterostructures",
            "kind": "paper",
            "collection": "Catalysis",
            "doi": "10.1021/acscatal.5b00421",
            "source_url": "https://doi.org/10.1021/acscatal.5b00421",
            "metadata": {
                "provider": "zotero",
                "itemType": "journalArticle",
                "authors": "Fischer, Lena; Okafor, Samuel",
                "year": 2025,
                "journal": "ACS Catalysis",
                "doi": "10.1021/acscatal.5b00421",
                "tags": "catalysis; hydrogen; materials",
                "citation": "Fischer, L., & Okafor, S. (2025). ACS Catalysis.",
            },
        },
    ]


def _orcid_items() -> list[dict[str, Any]]:
    return [
        {
            "external_id": "ORCID-PROFILE",
            "title": "Researcher profile",
            "kind": "profile",
            "metadata": {
                "provider": "orcid",
                "name": "Researcher",
                "employmentCount": 1,
                "educationCount": 1,
                "workCount": 2,
            },
        },
        {
            "external_id": "ORCID-EMPLOYMENT-1",
            "title": "Principal Investigator",
            "kind": "employment",
            "metadata": {
                "provider": "orcid",
                "role": "Principal Investigator",
                "startYear": 2021,
                "endYear": None,
            },
        },
        {
            "external_id": "ORCID-EDUCATION-1",
            "title": "PhD, Cognitive Neuroscience",
            "kind": "education",
            "metadata": {
                "provider": "orcid",
                "role": "Doctor of Philosophy",
                "startYear": 2015,
                "endYear": 2019,
            },
        },
        {
            "external_id": "ORCID-WORK-1",
            "title": "Theta-gamma coupling in working memory",
            "kind": "work",
            "metadata": {
                "provider": "orcid",
                "year": 2026,
                "journal": "Journal of Cognitive Neuroscience",
                "doi": "10.1162/jocn.2026.0001",
            },
            "source_url": "https://doi.org/10.1162/jocn.2026.0001",
        },
        {
            "external_id": "ORCID-WORK-2",
            "title": "Oscillatory mechanisms of visual working memory",
            "kind": "work",
            "metadata": {
                "provider": "orcid",
                "year": 2024,
                "journal": "Trends in Cognitive Sciences",
                "doi": "10.1016/j.tics.2024.01.004",
            },
            "source_url": "https://doi.org/10.1016/j.tics.2024.01.004",
        },
    ]


def _drive_items() -> list[dict[str, Any]]:
    return [
        {
            "external_id": "drive-folder-datasets",
            "title": "Shared datasets",
            "kind": "folder",
            "metadata": {
                "provider": "google-drive",
                "name": "Shared datasets",
                "mimeType": "application/vnd.google-apps.folder",
                "fileCount": 4,
            },
        },
        {
            "external_id": "drive-file-001",
            "title": "cohort-a-raw.zip",
            "kind": "file",
            "source_url": "https://drive.google.com/file/d/simulated-1/view",
            "metadata": {
                "provider": "google-drive",
                "name": "cohort-a-raw.zip",
                "mimeType": "application/zip",
                "sizeBytes": 744_000_000,
                "lastModified": "2026-11-20",
            },
        },
        {
            "external_id": "drive-file-002",
            "title": "behaviour.csv",
            "kind": "file",
            "source_url": "https://drive.google.com/file/d/simulated-2/view",
            "metadata": {
                "provider": "google-drive",
                "name": "behaviour.csv",
                "mimeType": "text/csv",
                "sizeBytes": 2_480_000,
                "lastModified": "2026-11-21",
            },
        },
        {
            "external_id": "drive-file-003",
            "title": "protocol.md",
            "kind": "file",
            "source_url": "https://drive.google.com/file/d/simulated-3/view",
            "metadata": {
                "provider": "google-drive",
                "name": "protocol.md",
                "mimeType": "text/markdown",
                "sizeBytes": 18_400,
                "lastModified": "2026-11-19",
            },
        },
        {
            "external_id": "drive-file-004",
            "title": "priority.xlsx",
            "kind": "file",
            "source_url": "https://drive.google.com/file/d/simulated-4/view",
            "metadata": {
                "provider": "google-drive",
                "name": "priority.xlsx",
                "mimeType": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                "sizeBytes": 940_000,
                "lastModified": "2026-10-28",
            },
        },
    ]


def _github_items() -> list[dict[str, Any]]:
    repositories = (
        ("eeg-preprocessing-pipeline", "main", "9f3c2ab", "MIT"),
        ("working-memory-oscillations", "main", "d41e77c", "Apache-2.0"),
        ("urban-heat-priority-index", "develop", "a0b91de", "BSD-3-Clause"),
    )
    items: list[dict[str, Any]] = []
    for name, branch, commit, license_name in repositories:
        url = f"https://github.com/simulated-lab/{name}"
        items.append(
            {
                "external_id": f"gh:{name}",
                "title": name,
                "kind": "repository",
                "source_url": url,
                "metadata": {
                    "provider": "github",
                    "repository": name,
                    "defaultBranch": branch,
                    "commitSha": commit,
                    "license": license_name,
                    "url": url,
                },
            }
        )
    return items


def _duplicate(
    item: dict[str, Any],
    *,
    existing_dois: set[str],
    existing_titles: set[str],
    existing_external_ids: set[str],
) -> bool:
    if str(item["external_id"]).strip() in existing_external_ids:
        return True
    doi = str(item.get("doi") or (item.get("metadata") or {}).get("doi") or "")
    if doi and normalize_doi(doi) in existing_dois:
        return True
    return normalize_title(str(item["title"])) in existing_titles


def build_preview(
    provider: ProviderDefinition,
    *,
    folder_id: str | None = None,
    repository: str | None = None,
    selection: list[str] | None = None,
    existing_dois: set[str] | None = None,
    existing_titles: set[str] | None = None,
    existing_external_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Build a deterministic preview. Never contacts a provider."""
    notice = (
        "Simulated preview from bundled fixture data. No provider API or account was contacted."
    )
    warnings: list[str] = [notice]
    collections: list[str] = []
    library: dict[str, Any] | None = None

    if provider.id == "zotero":
        collections = ["Working Memory", "Methods & Pipelines", "Climate & Cities", "Catalysis"]
        items = _zotero_items()
        if folder_id:
            if folder_id not in collections:
                warnings.append(f'Unknown collection "{folder_id}".')
                items = []
            else:
                items = [item for item in items if item["collection"] == folder_id]
        library = {
            "name": provider.name,
            "item_count": len(_zotero_items()),
            "collection_count": len(collections),
        }
        kind = "import"
    elif provider.id == "orcid":
        items = _orcid_items()
        collections = ["Employment", "Education", "Works"]
        kind = "profile"
        warnings.append(
            "ORCID identifiers are external identifiers; matching names never merge researchers."
        )
    elif provider.id == "google-drive":
        items = _drive_items()
        collections = ["Shared datasets"]
        library = {"name": provider.name, "item_count": len(items), "collection_count": 1}
        kind = "file_metadata"
        warnings.append("Only file metadata is imported. Binary content is not downloaded.")
    elif provider.id == "github":
        items = _github_items()
        collections = ["simulated-lab"]
        kind = "repository_link"
        if repository:
            items = [
                item
                for item in items
                if item["external_id"] == repository or item["title"] == repository
            ]
            if not items:
                warnings.append(f'Repository "{repository}" was not found.')
        warnings.append("Linking a repository stores metadata and a commit reference only.")
    else:
        return {
            "provider_id": provider.id,
            "kind": "import",
            "simulated": True,
            "environment": SIMULATED_ENVIRONMENT,
            "label": f"{provider.name} (simulated)",
            "collections": [],
            "library": None,
            "items": [],
            "warnings": [
                "This provider has no simulated sync capability. No network request is made."
            ],
        }

    dois = {normalize_doi(value) for value in (existing_dois or set()) if value}
    titles = {normalize_title(value) for value in (existing_titles or set()) if value}
    external_ids = {value.strip() for value in (existing_external_ids or set()) if value}
    check_duplicates = provider.id in {"zotero", "github"}
    rendered: list[dict[str, Any]] = []
    for item in items:
        duplicate = (
            _duplicate(
                item,
                existing_dois=dois,
                existing_titles=titles,
                existing_external_ids=external_ids,
            )
            if check_duplicates
            else False
        )
        rendered.append(
            {
                "external_id": item["external_id"],
                "title": item["title"],
                "kind": item["kind"],
                "metadata": item.get("metadata") or {},
                "source_url": item.get("source_url"),
                "collection": item.get("collection"),
                "duplicate": duplicate,
                "action": "skip" if duplicate else "create",
            }
        )
    if any(item["duplicate"] for item in rendered):
        warnings.append(
            "Some records already exist in the library. They are skipped by default and are "
            "never overwritten silently."
        )
    if selection:
        selected = set(selection)
        rendered = [item for item in rendered if item["external_id"] in selected]
    return {
        "provider_id": provider.id,
        "kind": kind,
        "simulated": True,
        "environment": SIMULATED_ENVIRONMENT,
        "label": f"{provider.name} (simulated)",
        "collections": collections,
        "library": library,
        "items": rendered,
        "warnings": warnings,
    }


def validate_webhook_url(url: str) -> str | None:
    """Return an error message, or ``None`` when the URL is acceptable."""
    import ipaddress

    value = url.strip()
    if not value:
        return "Webhook URL is required."
    try:
        parsed = urlparse(value)
    except ValueError:
        return "Webhook URL is not valid."
    if parsed.scheme != "https":
        return "Use an https:// endpoint."
    if not parsed.hostname:
        return "Webhook URL must include a host."
    if parsed.username or parsed.password:
        return "Webhook URLs must not contain credentials."
    host = parsed.hostname.lower()
    if host in {"localhost"} or host.endswith(".local") or host.endswith(".internal"):
        return "Webhook URLs must not target local or private hosts."
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_unspecified
    ):
        return "Webhook URLs must not target local or private hosts."
    return None


__all__ = [
    "API_KEY_SCOPES",
    "EVENT_OPTIONS",
    "GITHUB",
    "GOOGLE_DRIVE",
    "ORCID",
    "PROVIDERS",
    "PROVIDER_BY_ID",
    "ProviderDefinition",
    "SLACK",
    "SIMULATED_ENVIRONMENT",
    "ZOTERO",
    "build_preview",
    "derive_account_label",
    "normalize_doi",
    "normalize_title",
    "public_config",
    "secret_last_four",
    "split_authors",
    "validate_config",
    "validate_webhook_url",
]
