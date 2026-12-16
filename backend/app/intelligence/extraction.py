"""Safe document extraction for PDF, DOCX, TXT, CSV, and JSON.

Extraction never modifies the stored original: callers stream the object to a
temporary copy and delete it afterwards. Page text, geometry, layout blocks,
headings, paragraphs, reading order, and separate OCR fields/failures are
produced with configurable character bounds.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO
from xml.etree import ElementTree as ET

from app.core.config import Settings
from app.intelligence.providers import (
    DisabledOcrProvider,
    OcrProvider,
    OcrUnavailableError,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_CORE_NS = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
}
_MAX_DOCX_ENTRIES = 10_000
_MAX_DOCX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
_HEADING_WORDS = re.compile(
    r"^(?:abstract|introduction|background|related work|methods?|methodology|"
    r"materials and methods|results?|discussion|conclusions?|references|"
    r"bibliography|acknowledg(?:e)?ments?|appendix|limitations|future work)\b",
    re.IGNORECASE,
)
_NUMBERED_HEADING = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+\S")
_SENTENCE_END = (".", "?", "!", ",", ";")


class ExtractionError(Exception):
    """Raised when a document cannot be extracted safely."""


@dataclass(slots=True)
class ExtractedPage:
    page_number: int
    text: str
    native_text: str | None = None
    ocr_text: str | None = None
    width: float | None = None
    height: float | None = None
    blocks: list[dict[str, Any]] = field(default_factory=list)
    headings: list[dict[str, Any]] = field(default_factory=list)
    paragraphs: list[dict[str, Any]] = field(default_factory=list)
    reading_order: list[int] = field(default_factory=list)
    is_scanned: bool = False
    ocr_used: bool = False
    ocr_confidence: float | None = None
    ocr_error: str | None = None
    extraction_method: str = "text"


@dataclass(slots=True)
class ExtractedDocument:
    pages: list[ExtractedPage]
    raw_metadata: dict[str, Any]
    extraction_method: str
    ocr_used: bool
    ocr_provider: str | None
    ocr_failures: list[dict[str, Any]]
    page_count: int


def _normalize_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.split("\n")]
    return "\n".join(lines).strip()


def _is_heading(line: str) -> tuple[bool, int]:
    stripped = line.strip()
    if not stripped or len(stripped) > 140:
        return False, 0
    if stripped.endswith(_SENTENCE_END):
        return False, 0
    if _HEADING_WORDS.match(stripped) or _NUMBERED_HEADING.match(stripped):
        return True, 1
    letters = [ch for ch in stripped if ch.isalpha()]
    if len(letters) >= 3 and all(ch.isupper() for ch in letters):
        return True, 1
    return False, 0


def _split_paragraphs(text: str) -> list[str]:
    raw_parts = re.split(r"\n\s*\n", text)
    paragraphs: list[str] = []
    for part in raw_parts:
        lines = [line.strip() for line in part.split("\n") if line.strip()]
        if not lines:
            continue
        current: list[str] = []
        for line in lines:
            is_heading, _ = _is_heading(line)
            if is_heading:
                if current:
                    paragraphs.append(" ".join(current))
                    current = []
                paragraphs.append(line)
            else:
                if current and current[-1].endswith((".", "!", "?", ":")):
                    paragraphs.append(" ".join(current))
                    current = [line]
                else:
                    current.append(line)
        if current:
            paragraphs.append(" ".join(current))
    if not paragraphs and text.strip():
        paragraphs = [line.strip() for line in text.split("\n") if line.strip()]
    return paragraphs


def _populate_layout(page: ExtractedPage, text: str, method: str) -> None:
    page.text = text
    page.extraction_method = method
    paragraphs = _split_paragraphs(text)
    blocks: list[dict[str, Any]] = []
    headings: list[dict[str, Any]] = []
    paragraph_rows: list[dict[str, Any]] = []
    for order, paragraph in enumerate(paragraphs):
        is_heading, level = _is_heading(paragraph)
        block_type = "heading" if is_heading else "paragraph"
        block = {"order": order, "type": block_type, "text": paragraph}
        if is_heading:
            block["level"] = level
            headings.append({"order": order, "text": paragraph, "level": level})
        else:
            paragraph_rows.append({"order": order, "text": paragraph})
        blocks.append(block)
    page.blocks = blocks
    page.headings = headings
    page.paragraphs = paragraph_rows
    page.reading_order = [block["order"] for block in blocks]


def _text_page(
    page_number: int, text: str, *, width: float | None, height: float | None, method: str
) -> ExtractedPage:
    page = ExtractedPage(
        page_number=page_number,
        text="",
        width=width,
        height=height,
        extraction_method=method,
    )
    _populate_layout(page, _normalize_text(text), method)
    return page


def _parse_xml(data: bytes) -> ET.Element:
    try:
        from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]

        result: ET.Element = fromstring(data)
        return result
    except ImportError:  # pragma: no cover - defusedxml is installed in production
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise ExtractionError("DOCX XML declarations are not allowed.") from None
        return ET.fromstring(data)  # noqa: S314 - size-bounded package XML


def _extract_docx(file_path: Path, settings: Settings) -> ExtractedDocument:
    try:
        with zipfile.ZipFile(file_path, "r") as archive:
            infos = archive.infolist()
            if len(infos) > _MAX_DOCX_ENTRIES:
                raise ExtractionError("DOCX package exceeds maximum entry limit.")
            if sum(info.file_size for info in infos) > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ExtractionError("DOCX package exceeds uncompressed size limit.")
            names = {info.filename for info in infos}
            if "word/document.xml" not in names:
                raise ExtractionError("DOCX package has no document body.")
            document_xml = archive.read("word/document.xml")
            core_xml = archive.read("docProps/core.xml") if "docProps/core.xml" in names else None
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ExtractionError("DOCX package could not be read.") from exc
    except OSError as exc:
        raise ExtractionError("DOCX document could not be read.") from exc

    root = _parse_xml(document_xml)
    body = root.find(f"{W}body")
    blocks: list[dict[str, Any]] = []
    headings: list[dict[str, Any]] = []
    paragraphs: list[dict[str, Any]] = []
    lines: list[str] = []
    order = 0
    if body is not None:
        for child in list(body):
            if child.tag == f"{W}p":
                style_el = child.find(f"{W}pPr/{W}pStyle")
                style = style_el.get(f"{W}val") if style_el is not None else ""
                text_parts = [node.text or "" for node in child.iter(f"{W}t")]
                text = _normalize_text("".join(text_parts))
                if not text:
                    continue
                style_str = style or ""
                is_heading = style_str.lower().startswith(("heading", "title", "subtitle"))
                if not is_heading:
                    is_heading, _ = _is_heading(text)
                block: dict[str, Any] = {
                    "order": order,
                    "type": "heading" if is_heading else "paragraph",
                    "text": text,
                    "style": style_str,
                }
                if is_heading:
                    level = 1
                    if style_str.lower().startswith("heading"):
                        digits = re.sub(r"\D", "", style_str)
                        level = int(digits) if digits else 1
                    block["level"] = max(1, min(level, 9))
                    headings.append(
                        {"order": order, "text": text, "level": block["level"], "style": style_str}
                    )
                else:
                    paragraphs.append({"order": order, "text": text, "style": style_str})
                blocks.append(block)
                lines.append(text)
                order += 1
            elif child.tag == f"{W}tbl":
                rows: list[list[str]] = []
                for row in child.findall(f"{W}tr"):
                    cells: list[str] = []
                    for cell in row.findall(f"{W}tc"):
                        cell_text = _normalize_text(
                            " ".join(
                                "".join(t.text or "" for t in paragraph.iter(f"{W}t"))
                                for paragraph in cell.findall(f"{W}p")
                            )
                        )
                        cells.append(cell_text)
                    if cells:
                        rows.append(cells)
                if rows:
                    text = "\n".join(" | ".join(cell for cell in row) for row in rows)
                    blocks.append({"order": order, "type": "table", "text": text, "rows": rows})
                    paragraphs.append({"order": order, "text": text, "style": "table"})
                    lines.append(text)
                    order += 1
    text = "\n\n".join(lines)
    if len(text) > settings.extraction_max_total_chars:
        text = text[: settings.extraction_max_total_chars]
    page = _text_page(1, text, width=None, height=None, method="docx")
    page.blocks = blocks
    page.headings = headings
    page.paragraphs = paragraphs
    page.reading_order = [block["order"] for block in blocks]

    metadata: dict[str, Any] = {"source": "docx_core"}
    if core_xml is not None:
        try:
            core = _parse_xml(core_xml)
            for field_name, tag in (
                ("title", "dc:title"),
                ("creator", "dc:creator"),
                ("subject", "dc:subject"),
                ("description", "dc:description"),
                ("keywords", "cp:keywords"),
                ("created", "dc:created"),
                ("language", "dc:language"),
            ):
                prefix, local = tag.split(":")
                element = core.find(f"{{{_CORE_NS[prefix]}}}{local}")
                if element is not None and element.text and element.text.strip():
                    metadata[field_name] = element.text.strip()
        except Exception:  # noqa: BLE001 - malformed optional metadata is ignored
            metadata["core_properties_error"] = True
    return ExtractedDocument(
        pages=[page],
        raw_metadata=metadata,
        extraction_method="docx",
        ocr_used=False,
        ocr_provider=None,
        ocr_failures=[],
        page_count=1,
    )


def _extract_pdf(
    source: BinaryIO, settings: Settings, ocr_provider: OcrProvider
) -> ExtractedDocument:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("PDF extraction dependency is not installed.") from exc

    try:
        reader = PdfReader(source, strict=False)
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ExtractionError("Encrypted PDF documents are not supported.")
            except Exception as exc:  # noqa: BLE001
                raise ExtractionError("Encrypted PDF documents are not supported.") from exc
        pdf_pages = reader.pages
        if len(pdf_pages) > settings.extraction_max_pdf_pages:
            raise ExtractionError("PDF exceeds the configured page limit.")
    except ExtractionError:
        raise
    except (PdfReadError, OSError, ValueError) as exc:
        raise ExtractionError("PDF document could not be read.") from exc

    raw_metadata: dict[str, Any] = {"source": "pdf_document_info"}
    try:
        info = reader.metadata
        if info is not None:
            for key in (
                "title",
                "author",
                "subject",
                "keywords",
                "creator",
                "producer",
                "creation_date",
            ):
                value = None
                try:
                    value = getattr(info, key, None)
                except Exception:  # noqa: BLE001
                    value = None
                if value is None and hasattr(info, "get"):
                    try:
                        value = info.get(key)
                    except Exception:  # noqa: BLE001
                        value = None
                if value is not None and str(value).strip():
                    raw_metadata[key] = str(value).strip()
    except Exception:  # noqa: BLE001
        pass

    pages: list[ExtractedPage] = []
    ocr_failures: list[dict[str, Any]] = []
    ocr_used = False
    total_chars = 0
    for index, pdf_page in enumerate(pdf_pages):
        page_number = index + 1
        width: float | None = None
        height: float | None = None
        try:
            box = pdf_page.mediabox
            width = float(box.width)
            height = float(box.height)
        except Exception:  # noqa: BLE001
            pass
        try:
            raw_text = pdf_page.extract_text() or ""
        except Exception:  # noqa: BLE001
            raw_text = ""
        text = _normalize_text(raw_text)
        limit = min(
            settings.extraction_max_chars_per_page,
            max(0, settings.extraction_max_total_chars - total_chars),
        )
        if len(text) > limit:
            text = text[:limit]
        page = _text_page(page_number, text, width=width, height=height, method="pdf_text")
        page.native_text = text
        if limit > 0 and len(text.strip()) < settings.extraction_min_text_chars_scanned:
            page.is_scanned = True
            if not ocr_provider.available:
                failure: dict[str, Any] = {
                    "page": page_number,
                    "provider": ocr_provider.name,
                    "code": "OCR_UNAVAILABLE",
                    "message": "OCR provider is not configured or unavailable.",
                }
                ocr_failures.append(failure)
                page.ocr_error = failure["message"]
            else:
                try:
                    images = []
                    try:
                        images = list(pdf_page.images)
                    except Exception:  # noqa: BLE001
                        images = []
                    image_bytes = b""
                    for image in images:
                        data = getattr(image, "data", b"") or b""
                        if data:
                            image_bytes = bytes(data)
                            break
                    if not image_bytes:
                        raise OcrUnavailableError("Scanned page has no extractable image.")
                    result = ocr_provider.extract_page(image_bytes, page_number)
                    ocr_used = True
                    page.ocr_used = True
                    page.ocr_confidence = result.confidence
                    page.ocr_error = None
                    ocr_text = _normalize_text(result.text)
                    combined = (text + "\n\n" + ocr_text).strip() if text else ocr_text
                    page.ocr_text = ocr_text[:limit]
                    combined = combined[:limit]
                    _populate_layout(page, combined, f"pdf+ocr:{result.provider}")
                except Exception as exc:  # noqa: BLE001 - OCR failure is isolated per page
                    message = (
                        str(exc) if isinstance(exc, OcrUnavailableError) else "OCR failed on page."
                    )
                    failure = {
                        "page": page_number,
                        "provider": ocr_provider.name,
                        "code": "OCR_FAILED",
                        "message": message,
                    }
                    ocr_failures.append(failure)
                    page.ocr_error = message
        total_chars += len(page.text)
        pages.append(page)

    return ExtractedDocument(
        pages=pages,
        raw_metadata=raw_metadata,
        extraction_method="pdf_text" if not ocr_used else "pdf+ocr",
        ocr_used=ocr_used,
        ocr_provider=ocr_provider.name if ocr_provider.available else None,
        ocr_failures=ocr_failures,
        page_count=len(pages),
    )


def _extract_text_like(file_path: Path, extension: str, settings: Settings) -> ExtractedDocument:
    try:
        with file_path.open(encoding="utf-8-sig") as stream:
            raw = stream.read(settings.extraction_max_total_chars + 1)
        if len(raw) > settings.extraction_max_total_chars:
            raise ExtractionError("Text document exceeds the extraction character limit.")
    except (OSError, UnicodeDecodeError) as exc:
        raise ExtractionError("Text document could not be decoded as UTF-8.") from exc
    if extension == "json":
        try:
            json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ExtractionError("JSON document is not valid JSON.") from exc
    text = _normalize_text(raw)
    if extension == "csv":
        # Preserve CSV line structure so every row is searchable.
        preview = "\n".join(line for line in raw.replace("\r\n", "\n").split("\n")[:5000])
        text = _normalize_text(preview)
    if len(text) > settings.extraction_max_total_chars:
        text = text[: settings.extraction_max_total_chars]
    page = _text_page(1, text, width=None, height=None, method=f"{extension}_text")
    if extension == "json":
        page.paragraphs = [{"order": 0, "text": text[:4000], "style": "json"}]
        page.blocks = [{"order": 0, "type": "paragraph", "text": text[:4000]}]
        page.reading_order = [0]
    elif extension == "csv":
        rows = list(csv.reader(io.StringIO(raw), strict=True))
        page.paragraphs = [
            {"order": index, "text": " | ".join(row), "style": "csv_row"}
            for index, row in enumerate(rows[:500])
            if row
        ]
        page.blocks = [
            {"order": row["order"], "type": "table_row", "text": row["text"]}
            for row in page.paragraphs
        ]
        page.reading_order = [row["order"] for row in page.paragraphs]
    return ExtractedDocument(
        pages=[page],
        raw_metadata={"source": f"{extension}_text"},
        extraction_method=f"{extension}_text",
        ocr_used=False,
        ocr_provider=None,
        ocr_failures=[],
        page_count=1,
    )


def extract_document(
    file_path: Path,
    extension: str,
    *,
    settings: Settings,
    ocr_provider: OcrProvider | None = None,
) -> ExtractedDocument:
    """Extract one document copy by extension with bounded memory/text."""
    ext = extension.lower().lstrip(".")
    provider = ocr_provider or DisabledOcrProvider()
    try:
        if ext == "pdf":
            with file_path.open("rb") as source:
                return _extract_pdf(source, settings, provider)
        if ext == "docx":
            return _extract_docx(file_path, settings)
        if ext in {"txt", "csv", "json"}:
            return _extract_text_like(file_path, ext, settings)
    except ExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("Document extraction failed.") from exc
    raise ExtractionError(f"Unsupported document extension '.{ext}'.")


__all__ = ["ExtractedDocument", "ExtractedPage", "ExtractionError", "extract_document"]
