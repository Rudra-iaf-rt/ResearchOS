"""Server-side verification of generative provider output.

Provider answers are untrusted drafts. Every citation reference, passage ID,
exact quotation, inline marker, claim reference and reported conflict is
checked against the bounded evidence retrieved for this request. Fabricated
references are rejected; unsupported claims and conflict sides are excluded.
Conflicts never carry an inferred resolution.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.assistant.evidence import (
    ALLOWED_CLASSIFICATIONS,
    EvidenceConflict,
    conflict_pair_key,
)
from app.assistant.service import (
    DraftCitation,
    DraftClaim,
    DraftConflict,
    Evidence,
    ProviderOutput,
    enumerate_evidence,
)
from app.core.errors import AppError, ErrorCode

_MARKER_RE = re.compile(r"\[([^\[\]]*?E\d+[^\[\]]*?)\]")
_REF_RE = re.compile(r"\bE\d+\b", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]*")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|without|none|neither|nor|cannot|can't|didn't|doesn't|"
    r"isn't|wasn't|weren't|aren't|don't|won't|failed\s+to|lack(?:s|ed)?)\b",
    re.I,
)
_CONFLICT_TEXT = {
    "contradiction": "Sources report contradictory findings",
    "methodology_difference": "Sources differ in methodology",
    "population_difference": "Sources differ in population",
    "measurement_difference": "Sources differ in measurement",
    "condition_difference": "Sources differ in experimental condition",
    "definition_difference": "Sources differ in definition",
}


def _unverifiable(detail: str = "The assistant returned an unverifiable citation.") -> AppError:
    return AppError(ErrorCode.UNAVAILABLE, detail)


def _strip_markers(text: str) -> str:
    return _MARKER_RE.sub(" ", text)


def _normalize_numbers(text: str) -> set[str]:
    values: set[str] = set()
    for match in _NUMBER_RE.finditer(text):
        try:
            normalized = format(Decimal(match.group(0)).normalize(), "f")
        except InvalidOperation:
            normalized = match.group(0)
        if normalized in {"-0", "0"}:
            normalized = "0"
        values.add(normalized)
    return values


def _negated(text: str) -> bool:
    return bool(_NEGATION_RE.search(text))


def _statement_supported_by_text(text: str, sources: list[str]) -> bool:
    """Check a sentence or claim against cited source text.

    Every number in the statement must appear in the cited sources, most
    content terms must match, and the polarity (negation) must match a cited
    sentence or source. This rejects fabricated values and flipped findings
    while still allowing light paraphrase.
    """
    claim = _strip_markers(text)
    claim_terms = _content_terms(claim)
    claim_numbers = _normalize_numbers(claim)
    claim_negated = _negated(claim)
    units: list[tuple[str, bool]] = []
    for source in sources:
        sentences = [
            piece.strip()
            for piece in re.split(r"(?<=[.!?])\s+|\n+", source)
            if piece.strip()
        ]
        units.extend((sentence, _negated(sentence)) for sentence in sentences)
        units.append((source, _negated(source)))
    if len(sources) > 1:
        combined = " ".join(sources)
        # A positive synthesis across sources is allowed while a negated
        # synthesis requires all cited sources to carry negation.
        units.append((combined, all(_negated(source) for source in sources)))
    for unit, unit_negated in units:
        if unit_negated != claim_negated:
            continue
        if claim_numbers and not claim_numbers.issubset(_normalize_numbers(unit)):
            continue
        if claim_terms:
            tokens = [word.casefold() for word in _WORD.findall(unit)]
            matched = 0
            for term in claim_terms:
                if any(
                    token == term
                    or (
                        len(term) >= 4
                        and len(token) >= 4
                        and token[:4] == term[:4]
                    )
                    for token in tokens
                ):
                    matched += 1
            if matched * 4 < len(claim_terms) * 3:
                continue
        return True
    return False


def _content_terms(text: str) -> set[str]:
    stop = {
        "the",
        "and",
        "for",
        "that",
        "with",
        "this",
        "from",
        "were",
        "was",
        "are",
        "have",
        "has",
        "had",
        "which",
        "their",
        "there",
        "into",
        "about",
        "they",
        "them",
        "these",
        "those",
        "than",
        "then",
        "also",
        "not",
        "did",
        "does",
        "but",
    }
    return {
        word.casefold()
        for word in _WORD.findall(_strip_markers(text))
        if len(word) >= 3 and word.casefold() not in stop
    }


@dataclass(frozen=True)
class VerifiedCitation:
    source: Evidence
    quote: str
    ref: str


@dataclass
class ValidatedAnswer:
    answer: str
    citations: list[VerifiedCitation]
    claims: list[dict[str, object]] = field(default_factory=list)
    unsupported_claims: list[dict[str, object]] = field(default_factory=list)
    conflicts: list[dict[str, object]] = field(default_factory=list)
    points: list[dict[str, object]] = field(default_factory=list)
    insufficient_evidence: bool = False
    rejected_claim_count: int = 0
    mode: str = "extractive"

    def public_details(self) -> dict[str, object]:
        return {
            "verified": True,
            "mode": self.mode,
            "insufficientEvidence": self.insufficient_evidence,
            "claims": self.claims,
            "unsupportedClaims": self.unsupported_claims,
            "rejectedClaims": self.rejected_claim_count,
            "conflicts": self.conflicts,
            "points": self.points,
            "citationRefs": [citation.ref for citation in self.citations],
        }


class _Verifier:
    def __init__(self, evidence: tuple[Evidence, ...]) -> None:
        self.evidence = evidence
        enumerated = enumerate_evidence(evidence)
        self.ref_map: dict[str, Evidence] = dict(enumerated)
        self.refs: dict[str, str] = {
            ref: str(source.passage_id) for ref, source in enumerated
        }
        self.id_map: dict[str, Evidence] = {
            str(source.passage_id): source for source in evidence
        }
        self.canonical_ref: dict[str, str] = {
            str(source.passage_id): ref for ref, source in enumerated
        }

    def resolve_source(self, ref: str | None, passage_id: str | None) -> Evidence:
        normalized_ref: str | None = None
        if ref is not None and str(ref).strip():
            normalized_ref = str(ref).strip().upper()
            if normalized_ref not in self.ref_map:
                raise _unverifiable()
        normalized_id: str | None = None
        if passage_id is not None and str(passage_id).strip():
            normalized_id = str(passage_id).strip()
            if normalized_id not in self.id_map:
                raise _unverifiable()
        from_ref = self.ref_map.get(normalized_ref) if normalized_ref else None
        from_id = self.id_map.get(normalized_id) if normalized_id else None
        if from_ref is not None and from_id is not None and from_ref != from_id:
            raise _unverifiable()
        source = from_id or from_ref
        if source is None:
            raise _unverifiable()
        return source

    def verify_citation(self, citation: DraftCitation) -> VerifiedCitation:
        source = self.resolve_source(citation.ref, citation.passage_id)
        quote = citation.quote.strip()
        if not quote or quote not in source.text:
            raise _unverifiable()
        ref = self.canonical_ref[str(source.passage_id)]
        return VerifiedCitation(source=source, quote=quote, ref=ref)

    def marker_refs(self, text: str) -> list[str]:
        refs: list[str] = []
        for match in _MARKER_RE.finditer(text):
            refs.extend(ref.upper() for ref in _REF_RE.findall(match.group(1)))
        return refs

    def verify_inline_markers(
        self, text: str, cited_refs: set[str]
    ) -> list[str]:
        refs = self.marker_refs(text)
        for ref in refs:
            if ref not in self.ref_map or ref not in cited_refs:
                raise _unverifiable()
        return refs

    def claim_supported_by_text(self, claim: str, sources: list[Evidence]) -> bool:
        stripped = claim.strip()
        if not stripped:
            return False
        return _statement_supported_by_text(
            stripped, [source.text for source in sources]
        )

    def verify_claims(
        self,
        claims: list[DraftClaim],
        cited_ids: set[str],
    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
        supported: list[dict[str, object]] = []
        unsupported: list[dict[str, object]] = []
        for claim in claims:
            text = claim.text.strip()
            if not text:
                continue
            sources: list[Evidence] = []
            for reference in claim.passage_ids:
                token = str(reference).strip()
                if not token:
                    continue
                if token.upper() in self.ref_map:
                    source = self.ref_map[token.upper()]
                elif token in self.id_map:
                    source = self.id_map[token]
                else:
                    raise _unverifiable()
                if source not in sources:
                    sources.append(source)
            if not sources:
                if claim.kind == "insufficient":
                    supported.append(
                        {
                            "text": text[:1000],
                            "kind": claim.kind,
                            "refs": [],
                            "passageIds": [],
                            "supported": True,
                        }
                    )
                else:
                    unsupported.append(
                        {"text": text[:1000], "kind": claim.kind, "reason": "missing_citation"}
                    )
                continue
            if not any(str(source.passage_id) in cited_ids for source in sources):
                unsupported.append(
                    {"text": text[:1000], "kind": claim.kind, "reason": "reference_not_cited"}
                )
                continue
            if claim.kind not in {"insufficient"} and not self.claim_supported_by_text(
                text, sources
            ):
                unsupported.append(
                    {
                        "text": text[:1000],
                        "kind": claim.kind,
                        "reason": "not_supported_by_cited_sources",
                    }
                )
                continue
            supported.append(
                {
                    "text": text[:1000],
                    "kind": claim.kind,
                    "refs": [self.canonical_ref[str(source.passage_id)] for source in sources],
                    "passageIds": [str(source.passage_id) for source in sources],
                    "supported": True,
                }
            )
        return supported, unsupported

    def verify_answer_sentences(
        self,
        answer: str,
        *,
        mode: str,
        cited_refs: set[str],
        has_citations: bool,
        insufficient: bool,
    ) -> tuple[str, list[dict[str, object]], bool]:
        unsupported: list[dict[str, object]] = []
        if mode != "generative" or not answer.strip():
            if mode == "generative":
                self.verify_inline_markers(answer, cited_refs)
            return answer, unsupported, insufficient
        segments = [part.strip() for part in _SENTENCE_SPLIT.split(answer) if part.strip()]
        kept: list[str] = []
        for segment in segments:
            markers = self.verify_inline_markers(segment, cited_refs)
            if markers or insufficient and not has_citations:
                if markers:
                    cited_sources = [
                        self.ref_map[marker]
                        for marker in markers
                        if marker in self.ref_map
                    ]
                    if cited_sources and not self.claim_supported_by_text(
                        segment, cited_sources
                    ):
                        unsupported.append(
                            {
                                "text": segment[:1000],
                                "kind": "answer",
                                "reason": "not_supported_by_cited_sources",
                            }
                        )
                        continue
                kept.append(segment)
            elif segment.startswith("#") or segment.endswith(":"):
                # Section headings alone do not assert an unsupported fact.
                kept.append(segment)
            else:
                unsupported.append(
                    {"text": segment[:1000], "kind": "answer", "reason": "missing_inline_citation"}
                )
        cleaned = " ".join(kept).strip()
        if not cleaned and has_citations:
            insufficient = True
            return "", unsupported, insufficient
        return cleaned, unsupported, insufficient

    def verify_conflicts(
        self, conflicts: list[DraftConflict], cited_ids: set[str]
    ) -> list[dict[str, object]]:
        verified: list[dict[str, object]] = []
        for conflict in conflicts:
            classification = conflict.classification.strip()
            if classification not in ALLOWED_CLASSIFICATIONS:
                continue
            sides: list[dict[str, object]] = []
            seen_passages: set[str] = set()
            seen_documents: set[str] = set()
            for side in conflict.sides:
                try:
                    source = self.resolve_source(side.ref, side.passage_id)
                except AppError:
                    # Unknown references inside an otherwise discardable conflict
                    # are treated as invalid conflict sides rather than silently
                    # trusted. Other fabricated citations still fail hard above.
                    continue
                quote = side.quote.strip()
                if not quote or quote not in source.text:
                    continue
                passage_id = str(source.passage_id)
                if passage_id in seen_passages:
                    continue
                seen_passages.add(passage_id)
                seen_documents.add(str(source.document_id))
                sides.append(
                    {
                        "passageId": passage_id,
                        "documentId": str(source.document_id),
                        "title": source.title,
                        "page": source.page,
                        "section": source.section,
                        "excerpt": quote[:1200],
                        "ref": self.canonical_ref[passage_id],
                    }
                )
            if len(sides) < 2 or len(seen_documents) < 2:
                continue
            # A provider conflict must be anchored in passages that this answer
            # actually cites, otherwise it is speculative context, not evidence.
            if not any(side["passageId"] in cited_ids for side in sides):
                continue
            # Provider conflict prose is untrusted free text. Never persist a
            # provider-supplied explanation that could assert a resolution;
            # use deterministic wording keyed only by the validated class.
            statement = _CONFLICT_TEXT[classification]
            verified.append(
                {
                    "classification": classification,
                    "contradiction": classification == "contradiction",
                    "summary": f"{statement}.",
                    "explanation": f"{statement}; ResearchOS does not infer a resolution.",
                    "resolved": False,
                    "resolution": None,
                    "sides": sides,
                    "_passageIds": frozenset(seen_passages),
                }
            )
        return verified


def _normalize_conflict(
    conflict: dict[str, object], refs: dict[str, str]
) -> dict[str, object]:
    data = dict(conflict)
    data.pop("_passageIds", None)
    data["resolved"] = False
    data["resolution"] = None
    sides = data.get("sides")
    if isinstance(sides, list):
        normalized_sides = []
        for side in sides:
            if not isinstance(side, dict):
                continue
            item = dict(side)
            passage_id = str(item.get("passageId", ""))
            if passage_id in refs:
                item["ref"] = refs[passage_id]
            normalized_sides.append(item)
        data["sides"] = normalized_sides
    return data


def _derive_points(
    *,
    answer: str,
    claims: list[dict[str, object]],
    citations: list[VerifiedCitation],
) -> list[dict[str, object]]:
    points: list[dict[str, object]] = []
    if claims:
        for claim in claims:
            if claim.get("kind") == "insufficient" and not claim.get("passageIds"):
                continue
            text = str(claim.get("text", "")).strip()
            if not text:
                continue
            points.append(
                {
                    "index": len(points) + 1,
                    "text": text[:1200],
                    "refs": list(claim.get("refs", [])),
                    "passageIds": list(claim.get("passageIds", [])),
                    "kind": str(claim.get("kind", "fact")),
                }
            )
        if points:
            return points[:20]
    if citations:
        for citation in citations:
            points.append(
                {
                    "index": len(points) + 1,
                    "text": citation.quote[:1200],
                    "refs": [citation.ref],
                    "passageIds": [str(citation.source.passage_id)],
                    "kind": "fact",
                }
            )
        return points[:20]
    segments = [part.strip() for part in _SENTENCE_SPLIT.split(answer) if part.strip()]
    for segment in segments[:20]:
        points.append(
            {
                "index": len(points) + 1,
                "text": segment[:1200],
                "refs": [ref.upper() for ref in _REF_RE.findall(segment)],
                "passageIds": [],
                "kind": "fact",
            }
        )
    return points


def validate_provider_output(
    output: ProviderOutput,
    evidence: tuple[Evidence, ...] | list[Evidence],
    *,
    mode: str = "generative",
    deterministic_conflicts: list[EvidenceConflict] | None = None,
) -> ValidatedAnswer:
    """Validate one provider draft against the current bounded evidence set."""
    bounded = tuple(evidence)
    verifier = _Verifier(bounded)
    verified: list[VerifiedCitation] = []
    seen_passages: set[str] = set()
    for citation in output.citations:
        checked = verifier.verify_citation(citation)
        passage_id = str(checked.source.passage_id)
        if passage_id in seen_passages:
            continue
        seen_passages.add(passage_id)
        verified.append(checked)
    cited_refs = {citation.ref for citation in verified}
    cited_ids = {str(citation.source.passage_id) for citation in verified}

    claims, claim_unsupported = verifier.verify_claims(output.claims, cited_ids)
    insufficient = bool(output.insufficient_evidence or not verified)
    answer, answer_unsupported, insufficient = verifier.verify_answer_sentences(
        output.answer.strip(),
        mode=mode,
        cited_refs=cited_refs,
        has_citations=bool(verified),
        insufficient=insufficient,
    )
    unsupported = answer_unsupported + claim_unsupported
    if not answer:
        if insufficient:
            answer = "The selected sources did not provide enough matching evidence."
        else:
            answer = "The selected sources did not provide enough verified evidence."
            insufficient = True

    conflicts: list[dict[str, object]] = []
    seen_pairs: set[frozenset[str]] = set()
    all_refs = {
        str(source.passage_id): verifier.canonical_ref[str(source.passage_id)]
        for source in bounded
    }
    for conflict in deterministic_conflicts or []:
        pair = conflict_pair_key(conflict)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        conflicts.append(_normalize_conflict(conflict.to_dict(all_refs), all_refs))
    for conflict in verifier.verify_conflicts(output.conflicts, cited_ids):
        pair = conflict_pair_key(conflict)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        conflicts.append(_normalize_conflict(conflict, all_refs))
    conflicts = conflicts[:8]

    points = _derive_points(answer=answer, claims=claims, citations=verified)
    return ValidatedAnswer(
        answer=answer,
        citations=verified,
        claims=claims,
        unsupported_claims=unsupported,
        conflicts=conflicts,
        points=points,
        insufficient_evidence=insufficient,
        rejected_claim_count=len(unsupported),
        mode=mode,
    )


__all__ = ["ValidatedAnswer", "VerifiedCitation", "validate_provider_output"]
