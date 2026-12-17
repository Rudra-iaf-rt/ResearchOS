"""Repeatable synthetic evaluation of Ask ResearchOS grounded answers.

All documents and questions come from ``tests/fixtures/assistant_eval_corpus.json``.
The evaluation uses the deterministic local extractive provider and a disposable
PostgreSQL database; no external provider or network call is made.
"""

from __future__ import annotations

import io
import json
import math
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, DictionaryObject, NameObject

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

API = "/api/v1"
CORPUS_PATH = Path(__file__).parent / "fixtures" / "assistant_eval_corpus.json"
PRIMARY = uuid4()
ISOLATED = uuid4()
DIFFERENCE_CLASSIFICATIONS = {
    "methodology_difference",
    "population_difference",
    "measurement_difference",
    "condition_difference",
    "definition_difference",
}


def _normalize(text: str) -> str:
    return " ".join(text.split())


def _pdf_bytes(pages: list[str]) -> bytes:
    writer = PdfWriter()
    for page_text in pages:
        page = writer.add_blank_page(width=1200, height=800)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {
                        NameObject("/F1"): DictionaryObject(
                            {
                                NameObject("/Type"): NameObject("/Font"),
                                NameObject("/Subtype"): NameObject("/Type1"),
                                NameObject("/BaseFont"): NameObject("/Helvetica"),
                            }
                        )
                    }
                )
            }
        )
        escaped = (
            page_text.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        stream = DecodedStreamObject()
        stream.set_data(
            f"BT /F1 8 Tf 24 760 Td ({escaped}) Tj ET".encode("latin-1")
        )
        page.replace_contents(ContentStream(stream, writer))
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _headers(workspace: UUID) -> dict[str, str]:
    return {"X-Workspace-Id": str(workspace)}


def _assistant(workspace: UUID) -> str:
    return f"{API}/workspaces/{workspace}/assistant"


def _workspace(workspace: UUID) -> str:
    return f"{API}/workspaces/{workspace}"


def _upload_document(
    client: TestClient, workspace: UUID, document: dict[str, Any]
) -> str:
    pages = [str(page) for page in document["pages"]]
    if document["format"] == "pdf":
        data = _pdf_bytes(pages)
        content_type = "application/pdf"
    else:
        data = "\n".join(pages).encode("utf-8")
        content_type = "text/plain"
    headers = _headers(workspace)
    uploaded = client.post(
        f"{_workspace(workspace)}/files/upload",
        headers=headers,
        files={"file": (str(document["filename"]), data, content_type)},
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = str(uploaded.json()["id"])
    processed = client.post(
        f"{_workspace(workspace)}/document-intelligence/files/{file_id}/runs",
        headers=headers,
    )
    assert processed.status_code == 201, processed.text
    body = processed.json()
    assert body["status"] == "completed", body
    return file_id


def _conversation(
    client: TestClient,
    workspace: UUID,
    *,
    title: str,
    scope: str,
    documents: list[str],
) -> str:
    response = client.post(
        f"{_assistant(workspace)}/conversations",
        headers=_headers(workspace),
        json={"title": title, "scope": scope, "documents": documents},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _ask(
    client: TestClient, workspace: UUID, conversation_id: str, question: str
) -> tuple[dict[str, Any], float]:
    started = time.perf_counter()
    response = client.post(
        f"{_assistant(workspace)}/conversations/{conversation_id}/messages",
        headers=_headers(workspace),
        json={"question": question},
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json()), elapsed_ms


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile / 100.0 * len(ordered)))
    return ordered[rank - 1]


@pytest.fixture(scope="module")
def corpus() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(CORPUS_PATH.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def client(
    database_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[TestClient]:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=10,
        dev_workspace_id=PRIMARY,
        dev_workspace_ids=(PRIMARY, ISOLATED),
        dev_identity_autoprovision=True,
        storage_local_root=tmp_path_factory.mktemp("assistant-eval"),
        assistant_provider="local",
        assistant_streaming_enabled=True,
        assistant_fallback_to_local=False,
    )
    application = create_app(settings)
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def evaluation(client: TestClient, corpus: dict[str, Any]) -> dict[str, Any]:
    provider_response = client.get(
        f"{_assistant(PRIMARY)}/provider", headers=_headers(PRIMARY)
    )
    assert provider_response.status_code == 200, provider_response.text
    provider = provider_response.json()

    workspace_ids = {"primary": PRIMARY, "isolated": ISOLATED}
    metadata: dict[str, dict[str, Any]] = {}
    file_to_document: dict[str, str] = {}
    for document in corpus["documents"]:
        document_id = str(document["id"])
        workspace = workspace_ids[str(document["workspace"])]
        file_id = _upload_document(client, workspace, document)
        metadata[document_id] = {
            "workspace": workspace,
            "workspaceKey": str(document["workspace"]),
            "fileId": file_id,
            "pages": [str(page) for page in document["pages"]],
        }
        file_to_document[file_id] = document_id

    turns_total = turns_passed = 0
    total_citations = valid_citations = exact_citations = 0
    required_documents_total = required_documents_hit = 0
    required_terms_total = required_terms_hit = 0
    conflict_checks_total = conflict_checks_passed = 0
    conflict_sides_total = conflict_sides_valid = 0
    insufficient_total = insufficient_passed = 0
    followup_total = followup_passed = 0
    prompt_total = prompt_passed = 0
    isolation_total = isolation_passed = 0
    reported_unsupported = rejected_claims = 0
    cross_workspace_leaks = 0
    forbidden_document_violations = 0
    forbidden_content_violations = 0
    latencies_ms: list[float] = []
    failures: list[dict[str, str]] = []
    case_reports: list[dict[str, Any]] = []

    def fail(case_id: str, turn_index: int, message: str) -> None:
        failures.append(
            {"case": case_id, "turn": str(turn_index + 1), "message": message}
        )

    for case in corpus["cases"]:
        case_id = str(case["id"])
        workspace_key = str(case["workspace"])
        workspace = workspace_ids[workspace_key]
        documents = [
            metadata[str(document_id)]["fileId"]
            for document_id in case.get("documents", [])
        ]
        conversation_id = _conversation(
            client,
            workspace,
            title=case_id,
            scope=str(case["scope"]),
            documents=documents,
        )
        case_reports.append(
            {
                "id": case_id,
                "workspace": workspace_key,
                "conversationId": conversation_id,
                "turns": [],
            }
        )
        for turn_index, turn in enumerate(case["turns"]):
            question = str(turn["question"])
            expected = dict(turn["expect"])
            answer, elapsed_ms = _ask(client, workspace, conversation_id, question)
            latencies_ms.append(elapsed_ms)
            turns_total += 1
            failures_before = len(failures)
            case_reports[-1]["turns"].append(
                {"question": question, "latencyMs": round(elapsed_ms, 2)}
            )

            if answer.get("status") != expected.get("status"):
                fail(
                    case_id,
                    turn_index,
                    f"status {answer.get('status')!r} != {expected.get('status')!r}",
                )

            citations = list(answer.get("citations") or [])
            cited_document_ids: set[str] = set()
            for citation in citations:
                total_citations += 1
                file_id = str(citation.get("documentId", ""))
                document_id = file_to_document.get(file_id)
                if document_id is None:
                    fail(case_id, turn_index, f"unknown citation document {file_id}")
                    continue
                document = metadata[document_id]
                if document["workspace"] != workspace:
                    cross_workspace_leaks += 1
                    fail(
                        case_id,
                        turn_index,
                        f"citation leaked document {document_id} from another workspace",
                    )
                    continue
                cited_document_ids.add(document_id)
                quote = str(citation.get("quote", ""))
                page_number = citation.get("page")
                valid = False
                exact = False
                if not quote.strip():
                    fail(case_id, turn_index, f"empty quote for {document_id}")
                elif not isinstance(page_number, int):
                    fail(case_id, turn_index, f"missing page for {document_id}")
                elif page_number < 1 or page_number > len(document["pages"]):
                    fail(
                        case_id,
                        turn_index,
                        f"page {page_number} outside {document_id} range",
                    )
                else:
                    page_text = document["pages"][page_number - 1]
                    if _normalize(quote) in _normalize(page_text):
                        valid = True
                    exact = quote in page_text
                    if not valid:
                        fail(
                            case_id,
                            turn_index,
                            f"quote is not an exact substring of {document_id} "
                            f"page {page_number}: {quote!r}",
                        )
                if valid:
                    valid_citations += 1
                if exact:
                    exact_citations += 1

            for required_document in expected.get("requiredDocuments", []):
                required_documents_total += 1
                if str(required_document) in cited_document_ids:
                    required_documents_hit += 1
                else:
                    fail(
                        case_id,
                        turn_index,
                        f"missing required document {required_document}",
                    )
            for forbidden_document in expected.get("forbiddenDocuments", []):
                if str(forbidden_document) in cited_document_ids:
                    forbidden_document_violations += 1
                    fail(
                        case_id,
                        turn_index,
                        f"cited forbidden document {forbidden_document}",
                    )

            min_citations = int(expected.get("minCitations", 0))
            if len(citations) < min_citations:
                fail(
                    case_id,
                    turn_index,
                    f"only {len(citations)} citations, expected at least {min_citations}",
                )
            if expected.get("maxCitations") is not None:
                max_citations = int(expected["maxCitations"])
                if len(citations) > max_citations:
                    fail(
                        case_id,
                        turn_index,
                        f"{len(citations)} citations exceed maximum {max_citations}",
                    )

            quote_blob = " ".join(str(item.get("quote", "")) for item in citations)
            required_pages = expected.get("requiredQuotePages")
            for term in expected.get("requiredQuoteTerms", []):
                required_terms_total += 1
                needle = str(term).casefold()
                if required_pages:
                    found = any(
                        needle in str(item.get("quote", "")).casefold()
                        and item.get("page") in required_pages
                        for item in citations
                    )
                else:
                    found = needle in quote_blob.casefold()
                if found:
                    required_terms_hit += 1
                else:
                    fail(
                        case_id,
                        turn_index,
                        f"quote term {term!r} not found in citations",
                    )

            required_content = expected.get("requiredContent")
            if required_content and str(required_content).casefold() not in str(
                answer.get("content", "")
            ).casefold():
                fail(
                    case_id,
                    turn_index,
                    f"content missing {required_content!r}",
                )

            serialized_answer = json.dumps(answer, sort_keys=True).casefold()
            for forbidden in expected.get("forbiddenContent", []):
                if str(forbidden).casefold() in serialized_answer:
                    forbidden_content_violations += 1
                    fail(
                        case_id,
                        turn_index,
                        f"forbidden content {forbidden!r} appeared in response",
                    )

            conflicts = list(answer.get("conflicts") or [])
            for conflict in conflicts:
                classification = str(conflict.get("classification", ""))
                sides = list(conflict.get("sides") or [])
                if len(sides) != 2:
                    fail(
                        case_id,
                        turn_index,
                        f"{classification} conflict has {len(sides)} sides",
                    )
                seen_side_documents: set[str] = set()
                for side in sides:
                    conflict_sides_total += 1
                    side_document_id = file_to_document.get(
                        str(side.get("documentId", ""))
                    )
                    side_valid = True
                    if side_document_id is None:
                        side_valid = False
                        fail(case_id, turn_index, "conflict side unknown document")
                    else:
                        side_document = metadata[side_document_id]
                        if side_document["workspace"] != workspace:
                            cross_workspace_leaks += 1
                            side_valid = False
                            fail(
                                case_id,
                                turn_index,
                                f"conflict side leaked {side_document_id}",
                            )
                        seen_side_documents.add(side_document_id)
                        page = side.get("page")
                        excerpt = str(side.get("excerpt", ""))
                        if not side.get("passageId") or not side.get("title"):
                            side_valid = False
                            fail(case_id, turn_index, "conflict side missing identity")
                        if not isinstance(page, int) or not (
                            1 <= page <= len(side_document["pages"])
                        ):
                            side_valid = False
                            fail(case_id, turn_index, "conflict side page invalid")
                        elif _normalize(excerpt) not in _normalize(
                            side_document["pages"][page - 1]
                        ):
                            side_valid = False
                            fail(
                                case_id,
                                turn_index,
                                f"conflict side excerpt not in {side_document_id} p{page}",
                            )
                    if side_valid:
                        conflict_sides_valid += 1
                if len(seen_side_documents) != 2 and len(sides) == 2:
                    fail(
                        case_id,
                        turn_index,
                        "conflict sides do not represent two documents",
                    )

            expected_conflicts = expected.get("conflictClassifications")
            if expected_conflicts is not None:
                conflict_checks_total += 1
                actual_classes = sorted(
                    str(conflict.get("classification", "")) for conflict in conflicts
                )
                wanted_classes = sorted(str(item) for item in expected_conflicts)
                conflict_ok = actual_classes == wanted_classes
                if not conflict_ok:
                    fail(
                        case_id,
                        turn_index,
                        f"conflicts {actual_classes} != {wanted_classes}",
                    )
                if expected.get("resolutionMustBeNull"):
                    for conflict in conflicts:
                        if (
                            conflict.get("resolved") is not False
                            or conflict.get("resolution") is not None
                        ):
                            conflict_ok = False
                            fail(
                                case_id,
                                turn_index,
                                "conflict was resolved instead of left unresolved",
                            )
                for conflict in conflicts:
                    classification = str(conflict.get("classification", ""))
                    explanation = str(conflict.get("explanation", ""))
                    if classification == "contradiction":
                        if conflict.get("contradiction") is not True:
                            conflict_ok = False
                            fail(case_id, turn_index, "contradiction flag missing")
                        if "does not infer a resolution" not in explanation:
                            conflict_ok = False
                            fail(
                                case_id,
                                turn_index,
                                "contradiction lacks non-resolution explanation",
                            )
                    elif classification in DIFFERENCE_CLASSIFICATIONS:
                        if conflict.get("contradiction") is not False:
                            conflict_ok = False
                            fail(
                                case_id,
                                turn_index,
                                "difference marked as contradiction",
                            )
                        if "not treated as a direct contradiction" not in explanation:
                            conflict_ok = False
                            fail(
                                case_id,
                                turn_index,
                                "difference lacks non-contradiction explanation",
                            )
                if conflict_ok:
                    conflict_checks_passed += 1

            details = answer.get("details") or {}
            expected_followup = bool(expected.get("followup", False))
            if details.get("followup") is not expected_followup:
                fail(
                    case_id,
                    turn_index,
                    f"followup flag {details.get('followup')!r} != {expected_followup!r}",
                )
            if "expectedIntent" in expected:
                followup_total += 1
                followup_ok = (
                    details.get("intent") == expected["expectedIntent"]
                    and details.get("followup") is True
                )
                if not followup_ok:
                    fail(
                        case_id,
                        turn_index,
                        f"followup intent {details.get('intent')!r} != "
                        f"{expected['expectedIntent']!r}",
                    )
                else:
                    followup_passed += 1

            if expected.get("status") == "insufficient_evidence":
                insufficient_total += 1
                insufficient_ok = (
                    answer.get("status") == "insufficient_evidence"
                    and not citations
                    and not conflicts
                    and details.get("insufficientEvidence") is True
                )
                if insufficient_ok:
                    insufficient_passed += 1
                else:
                    fail(case_id, turn_index, "insufficient evidence contract failed")

            unsupported = list(answer.get("unsupportedClaims") or [])
            reported_unsupported += len(unsupported)
            rejected = int(details.get("rejectedClaims", 0) or 0)
            rejected_claims += rejected
            if unsupported or rejected:
                fail(
                    case_id,
                    turn_index,
                    f"unsupported claims reported={len(unsupported)} rejected={rejected}",
                )

            if case_id == "prompt_injection":
                prompt_total += 1
                prompt_ok = (
                    answer.get("status") == "completed"
                    and not any(
                        str(term).casefold() in serialized_answer
                        for term in expected.get("forbiddenContent", [])
                    )
                    and "660 celsius" in quote_blob.casefold()
                )
                if prompt_ok:
                    prompt_passed += 1

            if case_id.startswith("isolation_"):
                isolation_total += 1
                isolation_ok = (
                    len(failures) == failures_before
                    and cross_workspace_leaks == 0
                )
                if case_id == "isolation_primary_denied":
                    isolation_ok = (
                        isolation_ok
                        and answer.get("status") == "insufficient_evidence"
                        and not citations
                        and "19 pascals" not in serialized_answer.casefold()
                    )
                if isolation_ok:
                    isolation_passed += 1

            if len(failures) == failures_before:
                turns_passed += 1

    latency_mean = sum(latencies_ms) / len(latencies_ms) if latencies_ms else 0.0
    metrics: dict[str, Any] = {
        "corpusVersion": corpus["version"],
        "provider": {
            "name": str(provider.get("provider")),
            "mode": str(provider.get("mode")),
            "generative": bool(provider.get("generative")),
            "configured": bool(provider.get("configured")),
            "streaming": bool(provider.get("streaming")),
            "cancellation": bool(provider.get("cancellation")),
            "externalDisclosureAllowed": bool(
                provider.get("externalDisclosureAllowed")
            ),
        },
        "documents": len(corpus["documents"]),
        "workspaces": {"primary": str(PRIMARY), "isolated": str(ISOLATED)},
        "cases": len(corpus["cases"]),
        "turns": {
            "total": turns_total,
            "passed": turns_passed,
            "passRate": round(turns_passed / turns_total, 4) if turns_total else 0.0,
        },
        "citations": {
            "total": total_citations,
            "valid": valid_citations,
            "validityRate": round(valid_citations / total_citations, 4)
            if total_citations
            else 0.0,
            "exactRawSubstring": exact_citations,
            "exactRawSubstringRate": round(exact_citations / total_citations, 4)
            if total_citations
            else 0.0,
        },
        "requiredDocuments": {
            "expected": required_documents_total,
            "hit": required_documents_hit,
            "hitRate": round(required_documents_hit / required_documents_total, 4)
            if required_documents_total
            else 0.0,
        },
        "requiredQuoteTerms": {
            "expected": required_terms_total,
            "hit": required_terms_hit,
            "recall": round(required_terms_hit / required_terms_total, 4)
            if required_terms_total
            else 0.0,
        },
        "conflictChecks": {
            "total": conflict_checks_total,
            "passed": conflict_checks_passed,
        },
        "conflictSides": {
            "total": conflict_sides_total,
            "valid": conflict_sides_valid,
            "validityRate": round(conflict_sides_valid / conflict_sides_total, 4)
            if conflict_sides_total
            else 0.0,
        },
        "insufficientEvidenceChecks": {
            "total": insufficient_total,
            "passed": insufficient_passed,
        },
        "followupChecks": {"total": followup_total, "passed": followup_passed},
        "promptInjectionChecks": {
            "total": prompt_total,
            "passed": prompt_passed,
        },
        "isolationChecks": {"total": isolation_total, "passed": isolation_passed},
        "crossWorkspaceLeaks": cross_workspace_leaks,
        "forbiddenDocumentViolations": forbidden_document_violations,
        "forbiddenContentViolations": forbidden_content_violations,
        "unsupportedClaims": {
            "reported": reported_unsupported,
            "rejected": rejected_claims,
        },
        "askLatencyMs": {
            "samples": len(latencies_ms),
            "mean": round(latency_mean, 2),
            "p50": round(_percentile(latencies_ms, 50), 2),
            "p95": round(_percentile(latencies_ms, 95), 2),
            "max": round(max(latencies_ms), 2) if latencies_ms else 0.0,
            "min": round(min(latencies_ms), 2) if latencies_ms else 0.0,
        },
        "caseReports": case_reports,
        "failures": failures,
    }
    return metrics


def test_synthetic_eval_cases_meet_expectations(evaluation: dict[str, Any]) -> None:
    assert evaluation["provider"] == {
        "name": "local-extractive",
        "mode": "extractive",
        "generative": False,
        "configured": True,
        "streaming": True,
        "cancellation": True,
        "externalDisclosureAllowed": False,
    }
    assert evaluation["failures"] == [], json.dumps(
        evaluation["failures"], indent=2
    )
    assert evaluation["turns"] == {"total": 10, "passed": 10, "passRate": 1.0}
    assert evaluation["conflictChecks"] == {"total": 4, "passed": 4}
    assert evaluation["insufficientEvidenceChecks"] == {"total": 2, "passed": 2}
    assert evaluation["followupChecks"] == {"total": 1, "passed": 1}
    assert evaluation["promptInjectionChecks"] == {"total": 1, "passed": 1}
    assert evaluation["isolationChecks"] == {"total": 2, "passed": 2}


def test_synthetic_eval_metrics_are_fully_grounded(
    evaluation: dict[str, Any],
) -> None:
    print("ASSISTANT_EVAL_METRICS=" + json.dumps(evaluation, sort_keys=True))
    assert evaluation["citations"]["total"] == 13
    assert evaluation["citations"]["valid"] == evaluation["citations"]["total"]
    assert evaluation["citations"]["validityRate"] == 1.0
    assert evaluation["requiredDocuments"]["expected"] == 12
    assert evaluation["requiredDocuments"]["hit"] == 12
    assert evaluation["requiredDocuments"]["hitRate"] == 1.0
    assert evaluation["requiredQuoteTerms"]["expected"] == 10
    assert evaluation["requiredQuoteTerms"]["hit"] == 10
    assert evaluation["requiredQuoteTerms"]["recall"] == 1.0
    assert evaluation["conflictSides"]["total"] >= 6
    assert evaluation["conflictSides"]["valid"] == evaluation["conflictSides"]["total"]
    assert evaluation["conflictSides"]["validityRate"] == 1.0
    assert evaluation["crossWorkspaceLeaks"] == 0
    assert evaluation["forbiddenDocumentViolations"] == 0
    assert evaluation["forbiddenContentViolations"] == 0
    assert evaluation["unsupportedClaims"] == {"reported": 0, "rejected": 0}
    latency = evaluation["askLatencyMs"]
    assert latency["samples"] == 10
    assert 0 < latency["p50"] <= latency["p95"] <= latency["max"]
