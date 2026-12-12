"""Signed-backup envelope helpers (WP-8).

A JSON export is an envelope:

```json
{
  "kind": "researchos.backup" | "researchos.export",
  "schemaVersion": 8,
  "appVersion": "0.1.0",
  "manifest": { ...checksum, signature, counts... },
  "payload": { "projects": [ ... ], ... }
}
```

``checksum`` is the SHA-256 of the canonical payload JSON. ``signature`` is an
HMAC-SHA256 over the same canonical bytes. Canonicalization sorts keys and uses
compact separators so a checksum/signature is stable across processes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from app.core.errors import AppError, ErrorCode
from app.data.registry import (
    BACKUP_KIND,
    BACKUP_SCHEMA_VERSION,
    PARTIAL_EXPORT_KIND,
)


def canonical_json(value: Any) -> str:
    """Return deterministic JSON bytes-as-text for checksums and signatures."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def payload_checksum(payload: Any) -> str:
    """Return the lowercase SHA-256 of the canonical payload."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def payload_signature(payload: Any, key: str) -> str:
    """Return the lowercase HMAC-SHA256 of the canonical payload."""
    message = canonical_json(payload).encode("utf-8")
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _invalid(detail: str) -> AppError:
    return AppError(ErrorCode.VALIDATION_ERROR, detail)


def verify_payload(
    payload: Any,
    *,
    checksum: str | None,
    signature: str | None,
    signing_key: str,
) -> None:
    """Raise a validation error unless the payload matches both values."""
    if not isinstance(checksum, str) or not checksum:
        raise _invalid("The backup manifest is missing its checksum.")
    if not isinstance(signature, str) or not signature:
        raise _invalid("The backup manifest is missing its signature.")
    actual_checksum = payload_checksum(payload)
    if not hmac.compare_digest(actual_checksum, checksum):
        raise _invalid(
            "Backup checksum does not match. The file may be incomplete or was modified."
        )
    expected_signature = payload_signature(payload, signing_key)
    if not hmac.compare_digest(expected_signature, signature):
        raise _invalid("Backup signature does not match. The file was not produced by this server.")


def parse_envelope(content: Any) -> dict[str, Any]:
    """Validate and return a backup envelope from text or an already-parsed dict."""
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise _invalid("Backup must be valid JSON.") from exc
    else:
        parsed = content
    if not isinstance(parsed, dict):
        raise _invalid("Backup must be a JSON object.")

    kind = parsed.get("kind")
    if kind not in {BACKUP_KIND, PARTIAL_EXPORT_KIND}:
        raise _invalid("Backup envelope has an unsupported kind.")
    schema_version = parsed.get("schemaVersion")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool):
        raise _invalid("Backup envelope is missing a numeric schemaVersion.")
    if schema_version < 1:
        raise _invalid("Backup envelope has an invalid schemaVersion.")
    if schema_version > BACKUP_SCHEMA_VERSION:
        raise _invalid(
            f"Unsupported backup schema version {schema_version}. "
            f"This build supports up to v{BACKUP_SCHEMA_VERSION}."
        )
    app_version = parsed.get("appVersion")
    if not isinstance(app_version, str) or not app_version:
        raise _invalid("Backup envelope is missing appVersion.")
    manifest = parsed.get("manifest")
    if not isinstance(manifest, dict):
        raise _invalid("Backup envelope is missing its manifest.")
    payload = parsed.get("payload")
    if not isinstance(payload, dict):
        raise _invalid("Backup envelope is missing its payload.")
    for name, rows in payload.items():
        if not isinstance(name, str) or not isinstance(rows, list):
            raise _invalid("Backup payload collections must be arrays.")
        if not all(isinstance(row, dict) for row in rows):
            raise _invalid(f"Backup payload collection {name} contains a non-object record.")

    manifest_schema = manifest.get("schemaVersion")
    if manifest_schema is not None and manifest_schema != schema_version:
        raise _invalid("Backup schema version and manifest schema version do not match.")
    signature_algorithm = manifest.get("signatureAlgorithm")
    if signature_algorithm is not None and signature_algorithm != "HMAC-SHA256":
        raise _invalid("Backup uses an unsupported signature algorithm.")
    return parsed


def envelope_signature_values(envelope: dict[str, Any]) -> tuple[Any, str | None, str | None]:
    """Return ``(payload, checksum, signature)`` from a parsed envelope."""
    manifest = envelope.get("manifest") or {}
    return envelope.get("payload"), manifest.get("checksum"), manifest.get("signature")


__all__ = [
    "canonical_json",
    "envelope_signature_values",
    "parse_envelope",
    "payload_checksum",
    "payload_signature",
    "verify_payload",
]
