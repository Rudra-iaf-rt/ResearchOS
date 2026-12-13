"""Classify verified quarantine evidence without changing the source backup."""

from collections import Counter
from typing import Any

from app.etl.source import PreparedSource

_DERIVED_NODE_COLLECTIONS = {
    "project": "projects",
    "paper": "papers",
    "notebook": "notebooks",
    "dataset": "files",
}


def review_quarantine(prepared: PreparedSource) -> list[dict[str, Any]]:
    ids = {
        name: Counter(row.get("id") for row in records if isinstance(row.get("id"), str))
        for name, records in prepared.payload.items()
    }
    external_papers = {
        row["id"]
        for row in prepared.valid_records["graphNodes"]
        if row.get("type") == "paper"
        and isinstance(row.get("metadata"), dict)
        and row["metadata"].get("inLibrary") is False
    }
    graph_ids = ids["graphNodes"]
    review: list[dict[str, Any]] = []
    for finding in prepared.quarantined:
        row = prepared.payload[finding.collection][finding.index]
        record: dict[str, Any] = finding.as_dict()
        if finding.reason.startswith("duplicate source id"):
            classification = "duplicate"
        elif finding.reason.startswith("ambiguous member"):
            classification = "ambiguous"
        elif finding.reason == "missing source id":
            classification = "truly_corrupt"
        elif finding.collection in {"graphEdges", "citations"}:
            endpoints = {field: row.get(field) for field in ("from", "to")}
            record["endpoints"] = endpoints
            missing: list[str] = []
            proposals: dict[str, dict[str, str]] = {}
            classification = "valid_and_recoverable"
            for field, value in endpoints.items():
                if not isinstance(value, str) or not value.strip():
                    classification = "invalid_reference"
                    break
                target_ids = graph_ids if finding.collection == "graphEdges" else ids["papers"]
                if target_ids[value] > 1:
                    classification = "ambiguous"
                    break
                if target_ids[value] == 1:
                    continue
                if finding.collection == "citations" and value in external_papers:
                    classification = "unsupported"
                    missing.append(field)
                    continue
                prefix, separator, legacy_id = value.partition(":")
                collection = _DERIVED_NODE_COLLECTIONS.get(prefix)
                if finding.collection == "graphEdges" and separator and collection:
                    matches = ids[collection][legacy_id]
                    alias = prefix == "paper" and legacy_id in external_papers
                    if matches + (graph_ids[legacy_id] if alias else 0) > 1:
                        classification = "ambiguous"
                        break
                    if alias:
                        proposals[field] = {"action": "use_existing_graph_node", "id": legacy_id}
                        continue
                    if matches == 1:
                        proposals[field] = {
                            "action": "materialize_derived_node",
                            "collection": collection,
                            "id": legacy_id,
                        }
                        continue
                missing.append(field)
            if missing and classification == "valid_and_recoverable":
                classification = "missing_endpoint"
            if missing:
                record["unmappedEndpoints"] = missing
            if proposals and classification == "valid_and_recoverable":
                record["proposedEndpoints"] = proposals
        elif finding.reason.startswith("unknown artifact type"):
            classification = "unsupported"
        else:
            classification = "invalid_reference"
        record["classification"] = classification
        review.append(record)
    return review
