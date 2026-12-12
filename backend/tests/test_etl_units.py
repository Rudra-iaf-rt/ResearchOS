"""WP-10 unit tests for the v8 ETL dry-run.

These tests do not touch PostgreSQL. They pin the JavaScript-compatible
checksum serializer, the declarative collection accounting, the two-pass source
validation, the record transformer, and the signed report. The integration
suite exercises the real fixture against the database.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from app.etl.jsjson import js_checksum, js_json_dumps
from app.etl.report import (
    REPORT_KIND,
    build_report,
    report_body,
    sign_report,
    verify_report,
)
from app.etl.spec import (
    EXCLUDED_COLLECTIONS,
    FULL_BACKUP_COLLECTIONS,
    MAPPINGS,
    mapping_for,
    source_accounting,
)
from app.etl.transform import (
    EtlContext,
    PersonDirectory,
    Quarantined,
    QuarantineRecord,
    build_row,
    coerce_column,
    rewrite_artifact_ref,
    rewrite_metadata,
    validate_source,
)

FIXTURE = Path(__file__).parent / "fixtures" / "v8_workspace_backup.json"
WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000a1")
OPERATOR_ID = UUID("0192f5c0-0000-7000-8000-0000000000a2")
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# JavaScript-compatible JSON
# --------------------------------------------------------------------------- #


def test_js_json_dumps_matches_javascript_number_and_boolean_semantics() -> None:
    assert js_json_dumps(1.0) == "1"
    assert js_json_dumps(1) == "1"
    assert js_json_dumps(1.5) == "1.5"
    assert js_json_dumps(True) == "true"
    assert js_json_dumps(False) == "false"
    assert js_json_dumps(None) == "null"
    assert js_json_dumps("Tomás") == '"Tomás"'


def test_js_json_dumps_preserves_key_order_and_compacts() -> None:
    value = {"b": 1, "a": [True, None, {"x": 2.0}]}
    assert js_json_dumps(value) == '{"b":1,"a":[true,null,{"x":2}]}'


def test_js_json_dumps_normalizes_exponents_like_ecmascript() -> None:
    # Python renders 1e-07; JavaScript renders 1e-7.
    assert js_json_dumps(1e-07) == "1e-7"
    assert js_json_dumps(1.5e20) == "150000000000000000000"


def test_js_checksum_is_sha256_of_the_java_script_encoding() -> None:
    value = {"k": [1.0, "x"]}
    expected = hashlib.sha256(js_json_dumps(value).encode("utf-8")).hexdigest()
    assert js_checksum(value) == expected


def test_js_checksum_rejects_non_json_types() -> None:
    with pytest.raises(TypeError):
        js_json_dumps({1, 2, 3})


# --------------------------------------------------------------------------- #
# Collection accounting and mapping coverage
# --------------------------------------------------------------------------- #


def test_every_backup_collection_is_accounted_for() -> None:
    assert len(FULL_BACKUP_COLLECTIONS) == 38
    accounting = source_accounting()
    assert set(accounting) == set(FULL_BACKUP_COLLECTIONS)
    assert all(value in {"mapped", "excluded"} for value in accounting.values())
    excluded = {name for name, kind in accounting.items() if kind == "excluded"}
    assert excluded == {"backupManifests"}
    # Non-payload collections are documented as excluded but are not part of
    # the 38-collection backup payload.
    assert set(EXCLUDED_COLLECTIONS) - set(FULL_BACKUP_COLLECTIONS) == {
        "analytics",
        "user",
        "workspace",
        "preferences",
    }


def test_mapping_sources_are_unique_and_ordered() -> None:
    from app.etl.spec import INSERT_ORDER

    sources = [mapping.source for mapping in MAPPINGS]
    assert len(sources) == len(set(sources))
    assert set(sources) == set(FULL_BACKUP_COLLECTIONS) - set(EXCLUDED_COLLECTIONS)
    assert list(INSERT_ORDER) == sorted(sources, key=lambda name: mapping_for(name).order)


def test_mapping_targets_are_real_columns() -> None:
    from app.data.registry import column_map

    for mapping in MAPPINGS:
        columns = column_map(mapping.model)
        for target in mapping.direct:
            assert target in columns, f"{mapping.source}.{target} missing from {mapping.target}"
        for target in mapping.references:
            assert target in columns
        for target, (_source, snapshot) in mapping.people.items():
            assert target in columns
            assert snapshot in columns
        if mapping.self_reference:
            assert mapping.self_reference in columns
        # A target must not be driven by both a direct value and a reference.
        overlap = set(mapping.direct) & (set(mapping.references) | set(mapping.people))
        assert not overlap, f"{mapping.source} maps {overlap} twice"


def test_required_references_are_declared_for_references() -> None:
    for mapping in MAPPINGS:
        assert mapping.required_references <= set(mapping.references), mapping.source


# --------------------------------------------------------------------------- #
# Coercion
# --------------------------------------------------------------------------- #


def _column(model: Any, name: str) -> Any:
    from app.data.registry import column_types

    return column_types(model)[name]


def test_coerce_column_handles_scalars_and_containers() -> None:
    from app.models.projects import Project

    assert coerce_column(_column(Project, "progress"), "42") == 42
    assert coerce_column(_column(Project, "tags"), ["a", "b"]) == ["a", "b"]
    assert coerce_column(_column(Project, "start_date"), "2026-01-02") is not None
    assert coerce_column(_column(Project, "objectives"), ("x",)) == ["x"]


def test_coerce_column_rejects_bad_values() -> None:
    from app.models.projects import Project

    with pytest.raises(Quarantined):
        coerce_column(_column(Project, "start_date"), "not-a-date")
    with pytest.raises(Quarantined):
        coerce_column(_column(Project, "progress"), "many")


# --------------------------------------------------------------------------- #
# Person directory and context
# --------------------------------------------------------------------------- #


def test_person_directory_resolves_by_id_and_identity() -> None:
    directory = PersonDirectory()
    user_id = uuid5(NAMESPACE_URL, "user:test")
    directory.add_user("user_1", user_id, "Dr. Maya Chen", "MC")

    assert directory.resolve({"id": "user_1", "name": "Dr. Maya Chen", "initials": "MC"}) == user_id
    # Alias id resolves by name/initials and is cached.
    alias = {"id": "person_maya", "name": "Dr. Maya Chen", "initials": "MC"}
    assert directory.resolve(alias) == user_id
    assert directory.by_legacy_id["person_maya"] == user_id
    assert directory.stats["resolvedById"] == 1
    assert directory.stats["resolvedByIdentity"] == 1


def test_person_directory_reports_unresolved_snapshots() -> None:
    directory = PersonDirectory()
    assert directory.resolve({"id": "person_x", "name": "Nobody", "initials": "NO"}) is None
    assert directory.stats["unresolved"] == 1
    assert directory.unresolved[0]["legacyId"] == "person_x"
    # Non-dict snapshots are ignored entirely.
    assert directory.resolve(None) is None
    assert directory.stats["snapshots"] == 1


def test_person_directory_detects_ambiguous_identity() -> None:
    directory = PersonDirectory()
    first = uuid5(NAMESPACE_URL, "user:first")
    second = uuid5(NAMESPACE_URL, "user:second")
    directory.add_user("user_a", first, "Same Name", "SN")
    directory.add_user("user_b", second, "Same Name", "SN")
    assert directory.by_identity[("same name", "SN")] is None
    assert directory.resolve({"name": "Same Name", "initials": "SN"}) is None


def _context(**ids: str) -> EtlContext:
    ctx = EtlContext(workspace_id=WORKSPACE_ID, operator_id=OPERATOR_ID, now=NOW)
    for key, legacy in ids.items():
        collection = key.split("__", 1)[0]
        ctx.ids[(collection, legacy)] = uuid5(NAMESPACE_URL, f"{collection}:{legacy}")
    return ctx


def test_context_audit_user_falls_back_to_operator() -> None:
    ctx = _context()
    assert ctx.audit_user("missing") == OPERATOR_ID
    assert ctx.audit_actor_fallbacks == 1


def test_context_id_for_raises_quarantined_when_missing() -> None:
    ctx = _context()
    with pytest.raises(Quarantined):
        ctx.id_for("projects", "proj_missing")


# --------------------------------------------------------------------------- #
# Source validation (two passes, severity)
# --------------------------------------------------------------------------- #


def _minimal_payload() -> dict[str, list[dict[str, Any]]]:
    """Return a payload with one valid record in every mapped collection."""
    payload: dict[str, list[dict[str, Any]]] = {name: [] for name in FULL_BACKUP_COLLECTIONS}
    # Seed a project with a member user and a notebook entry so references can
    # resolve; other collections stay empty, which is valid.
    payload["projects"] = [
        {
            "id": "proj_1",
            "title": "Project",
            "createdBy": "user_maya",
            "members": [{"id": "person_maya", "name": "Dr. Maya Chen", "initials": "MC"}],
        }
    ]
    payload["members"] = [
        {
            "id": "member_1",
            "userId": "user_maya",
            "name": "Dr. Maya Chen",
            "initials": "MC",
            "email": "maya@example.org",
        }
    ]
    payload["notebooks"] = [{"id": "nb_1", "title": "Notebook", "entries": []}]
    payload["tasks"] = [{"id": "task_1", "title": "Task", "projectId": "proj_1"}]
    return payload


def test_validate_source_accepts_a_consistent_graph() -> None:
    assert validate_source(_minimal_payload()) == []


def test_validate_source_rejects_missing_and_duplicate_ids() -> None:
    payload = _minimal_payload()
    payload["tasks"].append({"title": "No id"})
    payload["tasks"].append({"id": "task_1", "title": "Duplicate"})
    quarantined = validate_source(payload)
    reasons = {(record.collection, record.reason) for record in quarantined}
    assert ("tasks", "missing source id") in reasons
    assert ("tasks", "duplicate source id within collection") in reasons
    assert all(record.severity == "error" for record in quarantined)
    assert {record.index for record in quarantined} == {1, 2}


def test_validate_source_quarantines_missing_required_reference() -> None:
    payload = _minimal_payload()
    payload["milestones"] = [{"id": "ms_1", "title": "Orphan", "projectId": "proj_missing"}]
    quarantined = validate_source(payload)
    assert len(quarantined) == 1
    record = quarantined[0]
    assert record.collection == "milestones"
    assert record.severity == "error"
    assert "proj_missing" in record.reason


def test_validate_source_marks_unresolved_graph_edges_as_warnings() -> None:
    payload = _minimal_payload()
    payload["graphNodes"] = [
        {"id": "node_1", "type": "note", "label": "One"},
    ]
    payload["graphEdges"] = [
        {"id": "edge_bad", "from": "node_1", "to": "node_missing"},
        {"id": "edge_good", "from": "node_1", "to": "node_1"},
    ]
    quarantined = validate_source(payload)
    bad = [record for record in quarantined if record.legacy_id == "edge_bad"]
    assert len(bad) == 1
    assert bad[0].severity == "warning"
    assert not [record for record in quarantined if record.legacy_id == "edge_good"]


def test_validate_source_marks_unresolved_citations_as_warnings() -> None:
    payload = _minimal_payload()
    payload["papers"] = [{"id": "paper_1", "title": "Paper"}]
    payload["citations"] = [
        {"id": "cite_bad", "from": "paper_1", "to": "paper_missing"},
        {"id": "cite_good", "from": "paper_1", "to": "paper_1"},
    ]
    quarantined = validate_source(payload)
    bad = [record for record in quarantined if record.legacy_id == "cite_bad"]
    assert bad
    assert bad[0].severity == "warning"
    assert not [record for record in quarantined if record.legacy_id == "cite_good"]


def test_validate_source_rejects_child_of_rejected_parent() -> None:
    # Milestones require a project. If the project itself has no id and is
    # rejected in the first pass, the milestone must not look valid in the
    # second pass merely because it names the rejected project.
    payload = _minimal_payload()
    payload["projects"][0].pop("id")
    payload["milestones"] = [{"id": "ms_orphan", "title": "Milestone", "projectId": "proj_1"}]
    quarantined = validate_source(payload)
    collections = {record.collection for record in quarantined}
    assert "projects" in collections
    assert "milestones" in collections


def test_validate_source_rejects_unknown_artifact_type() -> None:
    payload = _minimal_payload()
    payload["comments"] = [
        {"id": "comment_1", "artifactType": "mystery", "artifactId": "x", "body": "hi"}
    ]
    quarantined = validate_source(payload)
    assert [record for record in quarantined if record.collection == "comments"]


def test_quarantine_record_as_dict_is_stable() -> None:
    record = QuarantineRecord("tasks", "task_1", "why", index=3, severity="warning")
    assert record.as_dict() == {
        "collection": "tasks",
        "legacyId": "task_1",
        "reason": "why",
        "index": 3,
        "severity": "warning",
    }


# --------------------------------------------------------------------------- #
# Row building
# --------------------------------------------------------------------------- #


def _row(ctx: EtlContext, source: str, record: dict[str, Any]) -> dict[str, Any]:
    return build_row(ctx, mapping_for(source), record)


def test_build_row_marks_system_templates_global() -> None:
    ctx = _context(templates__tpl_sys="tpl_sys", templates__tpl_ws="tpl_ws")
    system = _row(
        ctx,
        "templates",
        {"id": "tpl_sys", "kind": "project", "name": "System", "system": True},
    )
    workspace = _row(
        ctx,
        "templates",
        {"id": "tpl_ws", "kind": "project", "name": "Mine", "system": False},
    )
    assert system["workspace_id"] is None
    assert workspace["workspace_id"] == WORKSPACE_ID


def test_build_row_regenerates_missing_share_token() -> None:
    ctx = _context(notebooks__nb_1="nb_1", shareLinks__link_1="link_1")
    record = {
        "id": "link_1",
        "artifactType": "notebook",
        "artifactId": "nb_1",
        "enabled": True,
        "access": "view",
    }
    row = _row(ctx, "shareLinks", record)
    assert len(row["token_hash"]) == 64
    assert ctx.regenerated_share_tokens == 1
    assert row["artifact_id"] == ctx.ids[("notebooks", "nb_1")]


def test_build_row_hashes_supplied_share_token() -> None:
    ctx = _context(notebooks__nb_1="nb_1", shareLinks__link_1="link_1")
    record = {
        "id": "link_1",
        "artifactType": "notebook",
        "artifactId": "nb_1",
        "token": "known-token",
        "access": "view",
    }
    row = _row(ctx, "shareLinks", record)
    assert row["token_hash"] == hashlib.sha256(b"known-token").hexdigest()
    assert ctx.regenerated_share_tokens == 0


def test_build_row_trash_pointer_falls_back_without_dangling_fk() -> None:
    ctx = _context(trash__trash_1="trash_1")
    record = {
        "id": "trash_1",
        "artifactType": "paper",
        "artifactId": "paper_legacy_export",
        "label": "Legacy",
        "deletedAt": "2026-01-01T00:00:00.000Z",
        "artifact": {"id": "paper_legacy_export", "title": "Legacy"},
        "related": {},
    }
    row = _row(ctx, "trash", record)
    # Stable synthetic pointer derived from the namespaced artifact, never NULL.
    assert row["artifact_id"] == uuid5(NAMESPACE_URL, "researchos:trash:paper:paper_legacy_export")
    assert ctx.nested_unresolved


def test_build_row_resolves_people_and_preserves_snapshot() -> None:
    ctx = _context(projects__proj_1="proj_1")
    user_id = uuid5(NAMESPACE_URL, "user:maya")
    ctx.people.add_user("user_maya", user_id, "Dr. Maya Chen", "MC")
    owner = {"id": "person_maya", "name": "Dr. Maya Chen", "initials": "MC"}
    row = _row(
        ctx,
        "projects",
        {"id": "proj_1", "title": "Project", "owner": owner, "createdBy": "user_maya"},
    )
    assert row["owner_id"] == user_id
    assert row["owner_person"] == owner
    assert row["created_by"] == user_id


def test_build_row_clears_optional_unresolved_self_reference() -> None:
    ctx = _context(tasks__task_1="task_1", projects__proj_1="proj_1")
    row = _row(
        ctx,
        "tasks",
        {
            "id": "task_1",
            "title": "Task",
            "projectId": "proj_1",
            "parentTaskId": "task_missing",
        },
    )
    assert row["parent_task_id"] is None
    assert any(item["context"] == "parentTaskId" for item in ctx.nested_unresolved)


def test_build_row_records_unknown_source_fields() -> None:
    ctx = _context(projects__proj_1="proj_1")
    _row(ctx, "projects", {"id": "proj_1", "title": "P", "mysteryKey": "surprise"})
    assert ctx.unknown_fields["projects.mysteryKey"] == 1


def test_rewrite_artifact_ref_rewrites_and_reports() -> None:
    ctx = _context(notebooks__nb_1="nb_1")
    rewritten = rewrite_artifact_ref(ctx, {"type": "notebook", "id": "nb_1"}, context="test")
    assert rewritten["id"] == str(ctx.ids[("notebooks", "nb_1")])
    missing = rewrite_artifact_ref(ctx, {"type": "notebook", "id": "nb_missing"}, context="test")
    assert missing["id"] == "nb_missing"
    assert ctx.nested_unresolved[-1]["legacyId"] == "nb_missing"


def test_rewrite_metadata_rewrites_project_and_artifact() -> None:
    ctx = _context(projects__proj_1="proj_1", papers__paper_1="paper_1")
    metadata = rewrite_metadata(
        ctx, {"projectId": "proj_1", "artifactType": "paper", "artifactId": "paper_1"}
    )
    assert metadata["projectId"] == str(ctx.ids[("projects", "proj_1")])
    assert metadata["artifactId"] == str(ctx.ids[("papers", "paper_1")])


def test_rewrite_metadata_reports_unresolved_project() -> None:
    ctx = _context()
    rewrite_metadata(ctx, {"projectId": "proj_missing"})
    assert ctx.nested_unresolved[-1]["target"] == "projects"


# --------------------------------------------------------------------------- #
# Signed report
# --------------------------------------------------------------------------- #


def test_report_sign_verify_and_detect_tampering() -> None:
    body = {"mode": "dry-run", "passed": True, "checks": {"a": True}}
    report = build_report(body=body, key="secret", generated_at=NOW)
    assert report["kind"] == REPORT_KIND
    assert verify_report(report, "secret") is True
    assert verify_report(report, "wrong-key") is False

    tampered = copy.deepcopy(report)
    tampered["passed"] = False
    assert verify_report(tampered, "secret") is False


def test_report_rejects_missing_or_malformed_signature() -> None:
    body: dict[str, Any] = {"mode": "dry-run"}
    assert verify_report(body, "secret") is False
    broken: dict[str, Any] = dict(body)
    broken["signature"] = {"algorithm": "HMAC-SHA256", "value": ""}
    assert verify_report(broken, "secret") is False
    wrong_alg = sign_report(body, "secret")
    wrong_alg["signature"]["algorithm"] = "SHA-1"
    assert verify_report(wrong_alg, "secret") is False


def test_report_body_excludes_signature_only() -> None:
    body = {"a": 1}
    signed = sign_report(body, "secret")
    assert set(report_body(signed)) == set(body)


def test_report_digest_changes_with_body() -> None:
    from app.etl.report import report_digest

    first = build_report(body={"a": 1}, key="secret", generated_at=NOW)
    second = build_report(body={"a": 2}, key="secret", generated_at=NOW)
    assert report_digest(first) != report_digest(second)


# --------------------------------------------------------------------------- #
# Fixture sanity (unit-level, no database)
# --------------------------------------------------------------------------- #


def test_fixture_is_a_complete_v8_backup() -> None:
    envelope = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert envelope["kind"] == "researchos.backup"
    assert envelope["schemaVersion"] == 8
    assert envelope["manifest"]["complete"] is True
    assert envelope["manifest"]["scope"] == "workspace"
    assert js_checksum(envelope["payload"]) == envelope["manifest"]["checksum"]
    assert set(envelope["payload"]) == set(FULL_BACKUP_COLLECTIONS)


def test_fixture_records_are_json_round_trippable() -> None:
    envelope = json.loads(FIXTURE.read_text(encoding="utf-8"))
    project = envelope["payload"]["projects"][0]
    assert json.loads(json.dumps(project)) == project
    assert project["id"].startswith("proj_")


# --------------------------------------------------------------------------- #
# Source verification (no database)
# --------------------------------------------------------------------------- #


def _fixture_envelope() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_prepare_source_verifies_and_quarantines_only_warnings() -> None:
    from app.etl.source import prepare_source

    prepared = prepare_source(_fixture_envelope())
    assert prepared.source_verified is True
    assert prepared.critical_quarantine == []
    # 36 unresolvable graph edges + 6 external citations.
    assert len(prepared.warning_quarantine) == 42
    assert {record.collection for record in prepared.warning_quarantine} == {
        "graphEdges",
        "citations",
    }
    assert prepared.source_counts["projects"] == 6
    assert prepared.source_counts["tasks"] == 23
    assert prepared.source_workspace_id == "ws_northlight"


def test_prepare_source_rejects_tampered_payload() -> None:
    from app.etl.source import EtlSourceError, prepare_source

    envelope = _fixture_envelope()
    envelope["payload"]["projects"][0]["title"] = "tampered"
    with pytest.raises(EtlSourceError, match="checksum"):
        prepare_source(envelope)


def test_prepare_source_rejects_incomplete_backup() -> None:
    from app.etl.source import EtlSourceError, prepare_source

    envelope = _fixture_envelope()
    envelope["manifest"]["complete"] = False
    with pytest.raises(EtlSourceError, match="complete"):
        prepare_source(envelope)


def test_prepare_source_rejects_wrong_kind_and_schema() -> None:
    from app.etl.source import EtlSourceError, prepare_source

    envelope = _fixture_envelope()
    envelope["kind"] = "researchos.export"
    with pytest.raises(EtlSourceError):
        prepare_source(envelope)

    envelope = _fixture_envelope()
    envelope["schemaVersion"] = 7
    with pytest.raises(EtlSourceError):
        prepare_source(envelope)


def test_prepare_source_rejects_manifest_count_mismatch() -> None:
    from app.etl.source import EtlSourceError, prepare_source

    envelope = _fixture_envelope()
    envelope["manifest"]["recordCounts"]["projects"] = 999
    with pytest.raises(EtlSourceError, match="counts"):
        prepare_source(envelope)
