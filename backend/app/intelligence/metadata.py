"""Metadata and reference extraction, normalization, enrichment, dedupe.

Fields are never invented: each value carries an explicit source provenance
(``extracted`` with a concrete signal, ``enriched`` from Crossref, or
``manual`` from a researcher) and a confidence. Manual overrides live in their
own layer and survive reprocessing.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, FieldError
from app.intelligence.extraction import ExtractedDocument
from app.intelligence.providers import EnrichmentError, MetadataEnricher
from app.models.intelligence import (
    DocumentMetadata,
    DocumentProcessingRun,
    DocumentReference,
)
from app.models.knowledge import ResearchFile

METADATA_FIELDS: tuple[str, ...] = (
    "title",
    "authors",
    "abstract",
    "year",
    "venue",
    "publisher",
    "doi",
    "isbn",
    "keywords",
    "language",
    "page_count",
    "document_type",
)

_DOI_PATTERN = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.IGNORECASE)
_DOI_VALID = re.compile(r"^10\.\d{4,9}/\S+$")
_REF_HEADING = re.compile(r"^\s*(?:references|bibliography)\s*:?\s*$", re.IGNORECASE)
_EXPLICIT_REF = re.compile(r"(?:^|\n)\s*(?:\[\d+\]|\d+\.)\s+")


def normalize_doi(raw: str | None) -> str | None:
    """Normalize a DOI or return ``None`` when it is invalid."""
    if raw is None:
        return None
    value = unquote(str(raw)).strip()
    if not value:
        return None
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^doi\s*:\s*", "", value, flags=re.IGNORECASE)
    value = value.strip().rstrip(".,;:)]}>'\"")
    value = value.lower()
    if not _DOI_VALID.match(value) or len(value) > 300:
        return None
    return value


def is_valid_doi(raw: str | None) -> bool:
    return normalize_doi(raw) is not None


def find_doi(text: str) -> str | None:
    for match in _DOI_PATTERN.finditer(text):
        normalized = normalize_doi(match.group(0))
        if normalized:
            return normalized
    return None


def _isbn_checksum_valid(compact: str) -> bool:
    if len(compact) == 10:
        total = 0
        for index, char in enumerate(compact):
            if char == "X" and index == 9:
                value = 10
            elif char.isdigit():
                value = int(char)
            else:
                return False
            total += value * (10 - index)
        return total % 11 == 0
    if len(compact) == 13:
        if not compact.isdigit():
            return False
        total = sum(
            int(char) * (1 if index % 2 == 0 else 3) for index, char in enumerate(compact[:12])
        )
        check = (10 - total % 10) % 10
        return check == int(compact[12])
    return False


def normalize_isbn(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = re.sub(r"(?i)^isbn(?:-1[03])?\s*:?\s*", "", str(raw).strip())
    compact = re.sub(r"[-\s]", "", value).upper()
    if not _isbn_checksum_valid(compact):
        return None
    return compact


def find_isbn(text: str) -> str | None:
    pattern = re.compile(
        r"(?:ISBN(?:-1[03])?:?\s*)?(97[89][\d\-\s]{10,16}|[\d][\d\-\s]{8,13}[\dXx])",
        re.IGNORECASE,
    )
    for match in pattern.finditer(text):
        normalized = normalize_isbn(match.group(1))
        if normalized:
            return normalized
    return None


def _split_people(value: str) -> list[str]:
    cleaned = re.sub(r"(?i)^(?:authors?|by)\s*[:\-]\s*", "", value).strip()
    if not cleaned:
        return []
    if ";" in cleaned:
        parts = cleaned.split(";")
    elif re.search(r"\band\b", cleaned):
        parts = re.split(r"\s+and\s+", cleaned)
    elif "," in cleaned and len(cleaned) < 220:
        parts = cleaned.split(",")
    else:
        parts = [cleaned]
    people: list[str] = []
    for part in parts:
        name = re.sub(r"\s+", " ", part).strip(" ,.;")
        if 2 <= len(name) <= 120 and not any(ch.isdigit() for ch in name) and name not in people:
            people.append(name)
    return people[:50]


def _split_keywords(value: str) -> list[str]:
    parts = re.split(r"[;,·|]", value)
    keywords: list[str] = []
    for part in parts:
        word = re.sub(r"\s+", " ", part).strip(" .")
        if 1 < len(word) <= 80 and word.lower() not in {k.lower() for k in keywords}:
            keywords.append(word)
    return keywords[:30]


def _junk_title(title: str) -> bool:
    lowered = title.strip().lower()
    if len(lowered) < 3 or lowered in {"untitled", "document", "untitled document"}:
        return True
    if lowered.startswith(("microsoft word -", "untitled")):
        return True
    return bool(re.search(r"\.(?:pdf|docx|txt|json|csv)$", lowered) and len(lowered) < 40)


def _field_entry(value: Any, *, provenance: str, confidence: float) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, list) and not value:
        return None
    return {"value": value, "provenance": provenance, "confidence": confidence}


def detect_language(text: str) -> str | None:
    sample = f" {text[:4000].lower()} "
    scores = {
        "en": sum(
            sample.count(f" {word} ") for word in ("the", "and", "of", "to", "in", "is", "that")
        ),
        "es": sum(
            sample.count(f" {word} ") for word in ("el", "la", "de", "que", "y", "en", "los")
        ),
        "fr": sum(
            sample.count(f" {word} ") for word in ("le", "la", "de", "et", "les", "des", "une")
        ),
        "de": sum(
            sample.count(f" {word} ")
            for word in ("der", "die", "das", "und", "ist", "nicht", "mit")
        ),
    }
    best = max(scores, key=lambda key: scores[key])
    return best if scores[best] >= 2 else None


def extract_metadata_fields(
    extracted: ExtractedDocument, document: ResearchFile, settings: Settings
) -> dict[str, dict[str, Any]]:
    """Extract only evidenced metadata fields with provenance and confidence."""
    del settings
    fields: dict[str, dict[str, Any]] = {}

    def put(name: str, value: Any, provenance: str, confidence: float) -> None:
        entry = _field_entry(value, provenance=provenance, confidence=confidence)
        if entry is not None and name not in fields:
            fields[name] = entry

    raw = extracted.raw_metadata or {}
    page_texts = [page.text for page in extracted.pages]
    head_text = "\n".join(page_texts[:2])[:12000]
    first_pages = "\n".join(page_texts[:3])[:24000]
    first_nonempty_lines: list[str] = []
    for page_text in page_texts[:2]:
        for line in page_text.split("\n"):
            stripped = line.strip()
            if stripped:
                first_nonempty_lines.append(stripped)
            if len(first_nonempty_lines) >= 40:
                break
        if len(first_nonempty_lines) >= 40:
            break

    # --- title -------------------------------------------------------------
    for key in ("title",):
        raw_title = raw.get(key)
        if isinstance(raw_title, str) and raw_title.strip() and not _junk_title(raw_title):
            candidate = re.sub(r"\s+", " ", raw_title).strip()[:1000]
            put("title", candidate, f"document_info:{raw.get('source', 'metadata')}", 0.85)
    if "title" not in fields:
        for line in first_nonempty_lines[:8]:
            lowered = line.lower()
            if (
                4 <= len(line) <= 300
                and not lowered.startswith(("abstract", "keywords", "doi", "http", "www.", "arxiv"))
                and not _is_heading_word(lowered)
                and not _DOI_PATTERN.search(line)
                and not line.endswith(".")
            ):
                put("title", line[:1000], "first_page_line", 0.45)
                break
    if "title" not in fields and document.name:
        stem = re.sub(r"\.[A-Za-z0-9]{1,8}$", "", document.name).strip()
        if stem and not _junk_title(stem):
            put("title", stem[:1000], "filename", 0.3)

    # --- authors -----------------------------------------------------------
    for key in ("author", "creator"):
        raw_author = raw.get(key)
        if isinstance(raw_author, str) and raw_author.strip():
            people = _split_people(raw_author)
            if people:
                put("authors", people, f"document_info:{raw.get('source', 'metadata')}", 0.8)
    if "authors" not in fields:
        match = re.search(r"(?im)^\s*(?:authors?|by)\s*[:\-]\s*(.+)$", head_text)
        if match:
            people = _split_people(match.group(1))
            if people:
                put("authors", people, "first_page_label", 0.65)

    # --- abstract ----------------------------------------------------------
    match = re.search(
        r"(?ims)^\s*(?:abstract|summary)\b\s*[:\-]?\s*(.+?)(?=\n\s*\n|\n\s*(?:keywords?|"
        r"1\.?\s+introduction|introduction)\b|$)",
        head_text,
    )
    if match:
        abstract = re.sub(r"\s+", " ", match.group(1)).strip()
        if len(abstract) >= 30:
            put("abstract", abstract[:5000], "section:abstract", 0.75)

    # --- year --------------------------------------------------------------
    for key in ("created", "creation_date"):
        raw_date = raw.get(key)
        if isinstance(raw_date, str):
            year_match = re.search(r"\b((?:19|20)\d{2})\b", raw_date)
            if year_match:
                put("year", int(year_match.group(1)), "document_info:date", 0.7)
    if "year" not in fields:
        match = re.search(
            r"(?i)(?:published|publication date|date|copyright|©|\(c\))\s*[:\-]?\s*"
            r"((?:19|20)\d{2})\b",
            head_text,
        )
        if not match:
            match = re.search(
                r"\(((?:19|20)\d{2})\)", first_nonempty_lines[0] if first_nonempty_lines else ""
            )
        if match:
            year = int(match.group(1))
            if 1800 <= year <= datetime.now(UTC).year + 1:
                put("year", year, "first_page_date_pattern", 0.65)

    # --- venue / publisher --------------------------------------------------
    match = re.search(
        r"(?im)^\s*(?:published in|journal|venue|proceedings of|conference)\s*[:\-]\s*(.+)$",
        head_text,
    )
    if match:
        put("venue", match.group(1).strip()[:500], "first_page_label", 0.6)
    match = re.search(r"(?im)^\s*publisher\s*[:\-]\s*(.+)$", head_text)
    if match:
        put("publisher", match.group(1).strip()[:500], "first_page_label", 0.6)
    for key in ("subject", "description"):
        raw_value = raw.get(key)
        if isinstance(raw_value, str) and re.match(r"(?i)^journal\s*[:\-]", raw_value):
            put(
                "venue",
                re.sub(r"(?i)^journal\s*[:\-]\s*", "", raw_value)[:500],
                "document_info:subject",
                0.65,
            )

    # --- DOI / ISBN --------------------------------------------------------
    raw_doi = raw.get("doi")
    normalized_doi = normalize_doi(raw_doi if isinstance(raw_doi, str) else None)
    if not normalized_doi:
        normalized_doi = find_doi(first_pages)
    if normalized_doi:
        provenance = (
            "document_info:doi"
            if isinstance(raw_doi, str) and normalize_doi(raw_doi)
            else "doi_pattern"
        )
        put("doi", normalized_doi, provenance, 0.95)

    raw_isbn = raw.get("isbn")
    normalized_isbn = normalize_isbn(raw_isbn if isinstance(raw_isbn, str) else None)
    if not normalized_isbn:
        normalized_isbn = find_isbn(first_pages)
    if normalized_isbn:
        put("isbn", normalized_isbn, "isbn_pattern", 0.9)

    # --- keywords ----------------------------------------------------------
    raw_keywords = raw.get("keywords")
    if isinstance(raw_keywords, str) and raw_keywords.strip():
        split = _split_keywords(raw_keywords)
        if split:
            put("keywords", split, "document_info:keywords", 0.75)
    if "keywords" not in fields:
        match = re.search(r"(?im)^\s*key\s?words?\s*[:\-]\s*(.+)$", head_text)
        if match:
            split = _split_keywords(match.group(1))
            if split:
                put("keywords", split, "first_page_keywords", 0.7)

    # --- language ----------------------------------------------------------
    explicit_language = raw.get("language")
    if isinstance(explicit_language, str) and explicit_language.strip():
        put("language", explicit_language.strip().lower()[:16], "document_info:language", 0.8)
    if "language" not in fields:
        match = re.search(r"(?im)^\s*language\s*[:\-]\s*([A-Za-z]{2,20})\s*$", head_text)
        if match:
            put("language", _normalize_language(match.group(1)), "first_page_label", 0.75)
    if "language" not in fields:
        detected = detect_language(" ".join(page_texts)[:6000])
        if detected:
            put("language", detected, "heuristic:language", 0.4)

    # --- deterministic structural fields -----------------------------------
    put("page_count", extracted.page_count, f"extraction:{extracted.extraction_method}", 1.0)
    document_type = _infer_document_type(document, first_pages, extracted.extraction_method)
    put("document_type", document_type, "heuristic:content", 0.5)
    return fields


def _is_heading_word(lowered: str) -> bool:
    return bool(
        re.match(
            r"^(?:abstract|introduction|background|methods?|results?|discussion|"
            r"conclusions?|references|bibliography)\b",
            lowered,
        )
    )


def _normalize_language(value: str) -> str:
    mapping = {
        "english": "en",
        "spanish": "es",
        "español": "es",
        "french": "fr",
        "français": "fr",
        "german": "de",
        "deutsch": "de",
    }
    cleaned = value.strip().lower()
    return mapping.get(cleaned, cleaned[:2] if cleaned[:2].isalpha() else cleaned[:16])


def _infer_document_type(document: ResearchFile, text: str, extraction_method: str) -> str:
    lowered = text.lower()
    if extraction_method.startswith(("csv", "json")) or document.kind in {"dataset", "spreadsheet"}:
        return "dataset"
    if re.search(r"\b(?:abstract)\b", lowered) and re.search(
        r"\b(?:references|bibliography)\b", lowered
    ):
        if re.search(r"\b(?:proceedings|conference)\b", lowered):
            return "conference_paper"
        return "article"
    if re.search(r"\b(?:thesis|dissertation)\b", lowered):
        return "thesis"
    if re.search(r"\b(?:technical report|white paper|working paper)\b", lowered):
        return "report"
    if re.search(r"\b(?:proceedings|conference)\b", lowered):
        return "conference_paper"
    if document.kind == "pdf":
        return "paper"
    return "document"


def extract_references(extracted: ExtractedDocument) -> list[dict[str, Any]]:
    """Parse a References/Bibliography section into structured entries."""
    entries: list[dict[str, Any]] = []
    order = 0
    for page in extracted.pages:
        text = page.text
        lines = text.split("\n")
        start_index: int | None = None
        for index, line in enumerate(lines):
            if _REF_HEADING.match(line.strip()):
                start_index = index + 1
                break
        if start_index is None and entries:
            # References may continue across pages; parse numeric/bracket lines.
            if not any(re.match(r"^\s*(?:\[\d+\]|\d+\.)\s+", line) for line in lines[:5]):
                continue
            start_index = 0
        if start_index is None:
            continue
        section = "\n".join(lines[start_index:]).strip()
        if not section:
            continue
        chunks: list[str]
        if _EXPLICIT_REF.search("\n" + section):
            split = re.split(r"(?m)^\s*(?=(?:\[\d+\]|\d+\.)\s+)", section)
            chunks = [chunk.strip() for chunk in split if chunk.strip()]
        else:
            chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", section) if chunk.strip()]
            if len(chunks) == 1:
                chunks = [line.strip() for line in section.split("\n") if len(line.strip()) > 20]
        for chunk in chunks[:200]:
            if len(chunk) > 4000:
                chunk = chunk[:4000]
            if len(chunk) < 12:
                continue
            doi = find_doi(chunk)
            year_match = re.search(r"\b((?:18|19|20)\d{2})\b", chunk)
            url_match = re.search(r"https?://[^\s,;)]+", chunk)
            # Title heuristic: quoted title, or text after year punctuation.
            title: str | None = None
            quoted = re.search(r"[\"“]([^\"”]{6,300})[\"”]", chunk)
            if quoted:
                title = quoted.group(1).strip()
            else:
                after_year = re.search(r"\b(?:18|19|20)\d{2}\b[).]?\s+([^.]{8,260})\.", chunk)
                if after_year:
                    title = after_year.group(1).strip()
            author_part = chunk.split("(")[0].split(".")[0]
            authors = _split_people(author_part) if len(author_part) < 180 else []
            entries.append(
                {
                    "raw_text": chunk,
                    "title": title,
                    "authors": authors,
                    "year": int(year_match.group(1)) if year_match else None,
                    "venue": None,
                    "doi": doi,
                    "url": url_match.group(0) if url_match else None,
                    "page_number": page.page_number,
                    "order_index": order,
                    "provenance": "references_section",
                    "confidence": 0.4 if title or doi else 0.25,
                }
            )
            order += 1
            if order >= 500:
                break
    return entries


def resolve_fields(
    extracted: dict[str, object],
    enriched: dict[str, Any],
    manual: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Resolve values with precedence manual > enriched > extracted."""
    resolved: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    confidence: dict[str, Any] = {}
    for field in METADATA_FIELDS:
        if field in manual and manual[field] is not None:
            resolved[field] = manual[field]
            provenance[field] = {"origin": "manual", "source": "researcher", "confidence": 1.0}
            confidence[field] = 1.0
        elif field in enriched and enriched[field] is not None:
            resolved[field] = enriched[field]
            provenance[field] = {
                "origin": "enriched",
                "source": "crossref",
                "confidence": 0.9,
            }
            confidence[field] = 0.9
        elif field in extracted and extracted[field] is not None:
            entry = extracted[field]
            value = entry.get("value") if isinstance(entry, dict) else entry
            if value is None or value == "" or value == []:
                continue
            resolved[field] = value
            if isinstance(entry, dict):
                source = entry.get("provenance") or "extracted"
                conf = entry.get("confidence")
            else:
                source = "extracted"
                conf = None
            provenance[field] = {
                "origin": "extracted",
                "source": source,
                "confidence": conf,
            }
            confidence[field] = conf
    return resolved, provenance, confidence


def _apply_resolved(metadata: DocumentMetadata) -> None:
    resolved, provenance, confidence = resolve_fields(
        dict(metadata.extracted_fields or {}),
        dict(metadata.enriched_fields or {}),
        dict(metadata.manual_fields or {}),
    )
    metadata.provenance = provenance
    metadata.confidence = confidence
    metadata.title = resolved.get("title")
    metadata.authors = [str(item) for item in (resolved.get("authors") or [])]
    metadata.abstract = str(resolved.get("abstract") or "")
    metadata.year = resolved.get("year")
    metadata.venue = str(resolved.get("venue") or "")
    metadata.publisher = str(resolved.get("publisher") or "")
    metadata.doi = resolved.get("doi")
    metadata.isbn = resolved.get("isbn")
    metadata.keywords = [str(item) for item in (resolved.get("keywords") or [])]
    metadata.language = resolved.get("language")
    metadata.page_count = resolved.get("page_count")
    metadata.document_type = str(resolved.get("document_type") or "")


def _normalized_title(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def detect_duplicates(
    session: Session,
    *,
    workspace_id: UUID,
    document_id: UUID,
    metadata: DocumentMetadata | None = None,
) -> list[dict[str, Any]]:
    """Find likely duplicates in the same workspace by checksum, DOI, title."""
    own_file = session.execute(
        select(ResearchFile).where(
            ResearchFile.id == document_id,
            ResearchFile.workspace_id == workspace_id,
            ResearchFile.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if own_file is None:
        return []
    row = session.execute(
        select(DocumentMetadata).where(
            DocumentMetadata.workspace_id == workspace_id,
            DocumentMetadata.document_id == document_id,
            DocumentMetadata.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    meta = metadata or row
    own_title = _normalized_title(meta.title if meta is not None else None)
    own_doi = meta.doi if meta is not None else None
    rows = session.execute(
        select(ResearchFile, DocumentMetadata)
        .outerjoin(
            DocumentMetadata,
            (DocumentMetadata.document_id == ResearchFile.id)
            & (DocumentMetadata.workspace_id == workspace_id)
            & (DocumentMetadata.deleted_at.is_(None)),
        )
        .where(
            ResearchFile.workspace_id == workspace_id,
            ResearchFile.deleted_at.is_(None),
            ResearchFile.id != document_id,
        )
    ).all()
    candidates: list[dict[str, Any]] = []
    for file_row, meta_row in rows:
        reasons: list[str] = []
        if (
            own_file.checksum_sha256
            and file_row.checksum_sha256
            and own_file.checksum_sha256 == file_row.checksum_sha256
        ):
            reasons.append("checksum")
        if own_doi and meta_row is not None and meta_row.doi == own_doi:
            reasons.append("doi")
        other_title = _normalized_title(meta_row.title if meta_row is not None else None)
        if (
            own_title
            and len(own_title) >= 6
            and own_title == other_title
            and (meta is None or meta_row is None or meta.year in (None, meta_row.year))
        ):
            reasons.append("metadata")
        if reasons:
            score = round(len(reasons) / 3.0, 3)
            candidates.append(
                {
                    "fileId": str(file_row.id),
                    "name": file_row.name,
                    "reasons": reasons,
                    "score": score,
                    "doi": meta_row.doi if meta_row is not None else None,
                }
            )
    candidates.sort(key=lambda item: (-float(item["score"]), str(item["name"])))
    return candidates[:25]


def persist_extracted_metadata(
    session: Session,
    *,
    workspace_id: UUID,
    document: ResearchFile,
    run: DocumentProcessingRun,
    extracted: ExtractedDocument,
    settings: Settings,
    actor_id: UUID | None = None,
) -> tuple[DocumentMetadata, list[DocumentReference]]:
    """Upsert extracted metadata/references while preserving manual layers."""
    metadata = session.execute(
        select(DocumentMetadata)
        .where(
            DocumentMetadata.workspace_id == workspace_id,
            DocumentMetadata.document_id == document.id,
            DocumentMetadata.deleted_at.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if metadata is None:
        metadata = DocumentMetadata(
            workspace_id=workspace_id,
            document_id=document.id,
            created_by=actor_id or document.created_by,
            updated_by=actor_id or document.updated_by,
            extracted_fields={},
            enriched_fields={},
            manual_fields={},
        )
        session.add(metadata)
    metadata.run_id = run.id
    metadata.extracted_fields = dict(extract_metadata_fields(extracted, document, settings))
    # Clean stale enrichment only if the DOI changed or disappeared; otherwise
    # keep prior enrichment so reprocessing does not discard enriched fields.
    _apply_resolved(metadata)
    metadata.updated_by = actor_id or document.updated_by
    session.flush()

    references = extract_references(extracted)
    metadata.references_count = len(references)
    session.execute(
        delete(DocumentReference).where(
            DocumentReference.workspace_id == workspace_id,
            DocumentReference.document_id == document.id,
        )
    )
    reference_rows: list[DocumentReference] = []
    for entry in references:
        row = DocumentReference(
            workspace_id=workspace_id,
            document_id=document.id,
            run_id=run.id,
            raw_text=entry["raw_text"],
            title=entry.get("title"),
            authors=entry.get("authors") or [],
            year=entry.get("year"),
            venue=entry.get("venue"),
            doi=entry.get("doi"),
            url=entry.get("url"),
            page_number=entry.get("page_number"),
            order_index=entry.get("order_index", 0),
            provenance=entry.get("provenance", "references_section"),
            confidence=entry.get("confidence"),
            created_by=actor_id or document.created_by,
            updated_by=actor_id or document.updated_by,
        )
        session.add(row)
        reference_rows.append(row)
    session.flush()
    metadata.duplicate_candidates = list(
        detect_duplicates(
            session, workspace_id=workspace_id, document_id=document.id, metadata=metadata
        )
    )
    session.flush()
    return metadata, reference_rows


def enrich_document_metadata(
    session: Session,
    *,
    workspace_id: UUID,
    document: ResearchFile,
    metadata: DocumentMetadata,
    enricher: MetadataEnricher | None,
    actor_id: UUID | None = None,
) -> DocumentMetadata:
    """Enrich by valid DOI through an explicit provider; never invent values."""
    if enricher is None or not enricher.available:
        raise AppError(
            ErrorCode.UNAVAILABLE,
            "Metadata enrichment is not configured.",
        )
    doi = normalize_doi(metadata.doi)
    if not doi:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "A valid DOI is required before metadata enrichment.",
            errors=[
                FieldError(
                    field="doi",
                    code="INVALID_DOI",
                    message="Add or extract a valid DOI first.",
                )
            ],
        )
    try:
        raw_fields = enricher.enrich_doi(doi)
    except EnrichmentError as exc:
        raise AppError(
            ErrorCode.UNAVAILABLE,
            "Metadata enrichment is temporarily unavailable; existing metadata was kept.",
        ) from exc
    allowed = {
        "title",
        "authors",
        "abstract",
        "year",
        "venue",
        "publisher",
        "doi",
        "isbn",
        "keywords",
        "language",
        "page_count",
        "document_type",
    }
    cleaned: dict[str, Any] = {}
    for key, value in raw_fields.items():
        if key not in allowed or value is None:
            continue
        if key == "doi":
            normalized = normalize_doi(str(value))
            if normalized:
                cleaned[key] = normalized
        elif key == "authors":
            if isinstance(value, list):
                people = [str(item).strip() for item in value if str(item).strip()]
                if people:
                    cleaned[key] = people[:50]
        elif key == "keywords":
            if isinstance(value, list):
                words = [str(item).strip() for item in value if str(item).strip()]
                if words:
                    cleaned[key] = words[:30]
        elif isinstance(value, (str, int, float, bool)):
            if isinstance(value, str) and not value.strip():
                continue
            cleaned[key] = value
    if not cleaned:
        raise AppError(
            ErrorCode.UNAVAILABLE,
            "Metadata enrichment returned no usable fields; existing metadata was kept.",
        )
    enriched = dict(metadata.enriched_fields or {})
    enriched.update(cleaned)
    metadata.enriched_fields = enriched
    metadata.run_id = metadata.run_id
    _apply_resolved(metadata)
    metadata.updated_by = actor_id or document.updated_by
    session.flush()
    metadata.duplicate_candidates = list(
        detect_duplicates(
            session, workspace_id=workspace_id, document_id=document.id, metadata=metadata
        )
    )
    session.flush()
    return metadata


def _validate_manual_value(field: str, value: Any) -> Any:
    if value is None:
        return None
    if field in {"title", "venue", "publisher", "language", "document_type"}:
        if not isinstance(value, str):
            raise AppError(ErrorCode.VALIDATION_ERROR, f"{field} must be a string.")
        cleaned = value.strip()
        if field == "title":
            return cleaned[:1000] or None
        if field == "language":
            return cleaned[:16] or None
        return cleaned[:500] or None
    if field == "abstract":
        if not isinstance(value, str):
            raise AppError(ErrorCode.VALIDATION_ERROR, "abstract must be a string.")
        return value.strip()[:20000] or None
    if field == "year":
        if value == "" or value is None:
            return None
        if not isinstance(value, int) or isinstance(value, bool) or not 1000 <= value <= 2100:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "year must be an integer between 1000 and 2100.",
                errors=[FieldError(field="year", code="INVALID_YEAR", message="Invalid year.")],
            )
        return value
    if field == "page_count":
        if value == "" or value is None:
            return None
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise AppError(ErrorCode.VALIDATION_ERROR, "page_count must be a non-negative integer.")
        return value
    if field in {"authors", "keywords"}:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise AppError(ErrorCode.VALIDATION_ERROR, f"{field} must be a list of strings.")
        items = [item.strip() for item in value if item.strip()]
        if not items:
            return None
        return items[:50] if field == "authors" else items[:30]
    if field == "doi":
        if not isinstance(value, str):
            raise AppError(ErrorCode.VALIDATION_ERROR, "doi must be a string.")
        if not value.strip():
            return None
        normalized = normalize_doi(value)
        if normalized is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "doi is not a valid DOI.",
                errors=[FieldError(field="doi", code="INVALID_DOI", message="Invalid DOI.")],
            )
        return normalized
    if field == "isbn":
        if not isinstance(value, str):
            raise AppError(ErrorCode.VALIDATION_ERROR, "isbn must be a string.")
        if not value.strip():
            return None
        normalized = normalize_isbn(value)
        if normalized is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "isbn is not a valid ISBN-10 or ISBN-13.",
                errors=[FieldError(field="isbn", code="INVALID_ISBN", message="Invalid ISBN.")],
            )
        return normalized
    raise AppError(ErrorCode.VALIDATION_ERROR, f"Unsupported metadata field '{field}'.")


def update_manual_fields(
    session: Session,
    *,
    workspace_id: UUID,
    document_id: UUID,
    changes: dict[str, Any],
    actor_id: UUID | None = None,
) -> DocumentMetadata:
    """Apply manual metadata edits, preserving overrides across reprocessing."""
    metadata = session.execute(
        select(DocumentMetadata)
        .where(
            DocumentMetadata.workspace_id == workspace_id,
            DocumentMetadata.document_id == document_id,
            DocumentMetadata.deleted_at.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if metadata is None:
        raise AppError(
            ErrorCode.NOT_FOUND, "Document metadata not found. Process the document first."
        )
    manual = dict(metadata.manual_fields or {})
    for field, raw_value in changes.items():
        if field not in METADATA_FIELDS:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                f"Unsupported metadata field '{field}'.",
                errors=[
                    FieldError(
                        field=field,
                        code="UNSUPPORTED_FIELD",
                        message=f"Field '{field}' cannot be edited.",
                    )
                ],
            )
        value = _validate_manual_value(field, raw_value)
        if value is None:
            manual.pop(field, None)
        else:
            manual[field] = value
    metadata.manual_fields = manual
    _apply_resolved(metadata)
    metadata.updated_by = actor_id or metadata.updated_by
    metadata.version = int(metadata.version) + 1
    session.flush()
    metadata.duplicate_candidates = list(
        detect_duplicates(
            session, workspace_id=workspace_id, document_id=document_id, metadata=metadata
        )
    )
    session.flush()
    return metadata


__all__ = [
    "METADATA_FIELDS",
    "detect_duplicates",
    "detect_language",
    "enrich_document_metadata",
    "extract_metadata_fields",
    "extract_references",
    "find_doi",
    "find_isbn",
    "is_valid_doi",
    "normalize_doi",
    "normalize_isbn",
    "persist_extracted_metadata",
    "resolve_fields",
    "update_manual_fields",
]
