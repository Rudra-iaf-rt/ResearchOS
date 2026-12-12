"""Signed report for the WP-10 v8 ETL dry-run.

The report is the audit artifact for a migration run. It records the source
file identity, verification results, per-collection accounting, quarantined
records, reconciliation checks, and the resulting staging workspace. The body
is signed with the same HMAC-SHA256 key used for portable backups so a reviewer
can prove the file was produced by this process and was not edited afterwards.

The signature is computed over the canonical JSON of the report with the
``signature`` member removed. Canonicalization matches
:func:`app.data.envelope.payload_signature` (sorted keys, compact separators).
"""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Any

from app.data.envelope import canonical_json, payload_signature

REPORT_KIND = "researchos.etl_report"
REPORT_VERSION = 1
SIGNATURE_ALGORITHM = "HMAC-SHA256"


def report_body(report: dict[str, Any]) -> dict[str, Any]:
    """Return the report without its signature member."""
    return {key: value for key, value in report.items() if key != "signature"}


def sign_report(report: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a new report with an HMAC-SHA256 signature attached."""
    body = report_body(report)
    signature = payload_signature(body, key)
    signed = dict(body)
    signed["signature"] = {
        "algorithm": SIGNATURE_ALGORITHM,
        "value": signature,
        "signedFields": "report without this signature member",
    }
    return signed


def verify_report(report: dict[str, Any], key: str) -> bool:
    """Return ``True`` when the report signature matches its body."""
    signature = report.get("signature")
    if not isinstance(signature, dict):
        return False
    if signature.get("algorithm") != SIGNATURE_ALGORITHM:
        return False
    value = signature.get("value")
    if not isinstance(value, str) or not value:
        return False
    expected = payload_signature(report_body(report), key)
    return hmac.compare_digest(value, expected)


def build_report(
    *,
    body: dict[str, Any],
    key: str,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Attach report metadata and a signature to a body."""
    report = {
        "kind": REPORT_KIND,
        "version": REPORT_VERSION,
        "generatedAt": (generated_at or datetime.now(UTC)).isoformat(),
        **body,
    }
    return sign_report(report, key)


def report_digest(report: dict[str, Any]) -> str:
    """Return the SHA-256 of the canonical signed report (without payload)."""
    import hashlib

    return hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest()


__all__ = [
    "REPORT_KIND",
    "REPORT_VERSION",
    "SIGNATURE_ALGORITHM",
    "build_report",
    "report_body",
    "report_digest",
    "sign_report",
    "verify_report",
]
