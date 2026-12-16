"""File type, MIME content-type, size, and binary-signature validation.

Validation inspects container headers and UTF-8 text validity without executing
or interpreting uploaded documents (no PDF rendering, XML entity expansion,
macro evaluation, or script execution).
"""

from __future__ import annotations

import codecs
import posixpath
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AppError, ErrorCode, FieldError

_MAX_DOCX_ENTRIES = 10_000
_MAX_DOCX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024

_DISALLOWED_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"%PDF-",
    b"PK\x03\x04",
    b"MZ",  # PE / Windows executable
    b"\x7fELF",  # ELF executable
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",  # JPEG
    b"GIF87a",
    b"GIF89a",
)


@dataclass(frozen=True, slots=True)
class SupportedDocumentSpec:
    """Metadata and MIME rules for one supported WP-9.1 document format."""

    extension: str
    kind: str
    canonical_mime: str
    allowed_mimes: frozenset[str]


SUPPORTED_DOCUMENTS: dict[str, SupportedDocumentSpec] = {
    "pdf": SupportedDocumentSpec(
        extension="pdf",
        kind="pdf",
        canonical_mime="application/pdf",
        allowed_mimes=frozenset({"application/pdf"}),
    ),
    "docx": SupportedDocumentSpec(
        extension="docx",
        kind="document",
        canonical_mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        allowed_mimes=frozenset(
            {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
        ),
    ),
    "txt": SupportedDocumentSpec(
        extension="txt",
        kind="document",
        canonical_mime="text/plain",
        allowed_mimes=frozenset({"text/plain"}),
    ),
    "csv": SupportedDocumentSpec(
        extension="csv",
        kind="spreadsheet",
        canonical_mime="text/csv",
        allowed_mimes=frozenset(
            {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"}
        ),
    ),
    "json": SupportedDocumentSpec(
        extension="json",
        kind="dataset",
        canonical_mime="application/json",
        allowed_mimes=frozenset({"application/json", "text/json"}),
    ),
}


def normalize_mime_type(raw_content_type: str | None) -> str | None:
    """Extract lowercase media type without parameters (e.g. ``; charset=utf-8``)."""
    if raw_content_type is None:
        return None
    base = raw_content_type.split(";", 1)[0].strip().lower()
    return base or None


def validate_document_declaration(
    filename: str,
    raw_content_type: str | None,
) -> SupportedDocumentSpec:
    """Verify the file extension and declared Content-Type match supported formats."""
    _, dot, ext = posixpath.basename(filename).rpartition(".")
    normalized_ext = ext.lower() if dot else ""
    spec = SUPPORTED_DOCUMENTS.get(normalized_ext)
    if spec is None:
        supported = ", ".join(f".{item}" for item in sorted(SUPPORTED_DOCUMENTS))
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported file type. Supported formats: {supported}.",
            errors=[
                FieldError(
                    field="file",
                    code="UNSUPPORTED_FILE_TYPE",
                    message=f"Extension '.{normalized_ext or ''}' is not supported.",
                )
            ],
        )

    declared_mime = normalize_mime_type(raw_content_type)
    if declared_mime is None or declared_mime not in spec.allowed_mimes:
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            (
                f"Content-Type '{declared_mime or 'missing'}' is not valid for "
                f".{spec.extension} files."
            ),
            errors=[
                FieldError(
                    field="contentType",
                    code="INVALID_CONTENT_TYPE",
                    message=f"Expected one of {sorted(spec.allowed_mimes)} for .{spec.extension}.",
                )
            ],
        )

    return spec


def _validate_utf8_text(file_path: Path, *, chunk_size: int = 65536) -> bytes:
    """Stream-verify UTF-8 text without NUL bytes and return the initial sample."""
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    head_sample = b""
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            if not head_sample:
                head_sample = chunk[:1024]
            if b"\x00" in chunk:
                raise AppError(
                    ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                    "Text-based document contains binary NUL bytes.",
                )
            try:
                decoder.decode(chunk, final=False)
            except UnicodeDecodeError as exc:
                raise AppError(
                    ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                    "Document content is not valid UTF-8 text.",
                ) from exc
        try:
            decoder.decode(b"", final=True)
        except UnicodeDecodeError as exc:
            raise AppError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                "Document content is not valid UTF-8 text.",
            ) from exc

    trimmed = head_sample.lstrip(b"\xef\xbb\xbf")
    for signature in _DISALLOWED_BINARY_SIGNATURES:
        if trimmed.startswith(signature):
            raise AppError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                "File content signature does not match the declared text format.",
            )
    return trimmed


def _validate_pdf(file_path: Path) -> None:
    with file_path.open("rb") as handle:
        head = handle.read(1024)
    if not head.lstrip(b"\xef\xbb\xbf").startswith(b"%PDF-"):
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "File content does not have a valid PDF header.",
        )


def _validate_docx(file_path: Path) -> None:
    with file_path.open("rb") as handle:
        head = handle.read(4)
    if head != b"PK\x03\x04":
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "File content is not a valid DOCX package.",
        )
    try:
        with zipfile.ZipFile(file_path, "r") as archive:
            infos = archive.infolist()
            if len(infos) > _MAX_DOCX_ENTRIES:
                raise AppError(
                    ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                    "DOCX package exceeds maximum entry limit.",
                )
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise AppError(
                    ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                    "DOCX package exceeds uncompressed safety limit.",
                )
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names or not any(
                name.startswith("word/") for name in names
            ):
                raise AppError(
                    ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                    "File content is not a valid DOCX document structure.",
                )
    except zipfile.BadZipFile as exc:
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "File content is not a valid DOCX archive.",
        ) from exc


def _validate_json(file_path: Path) -> None:
    head = _validate_utf8_text(file_path)
    stripped = head.lstrip()
    if not stripped:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "JSON document must not be empty.",
        )
    if stripped[:1] not in {b"{", b"[", b'"', b"-", b"t", b"f", b"n"} and not (
        b"0" <= stripped[:1] <= b"9"
    ):
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "File content does not match JSON syntax.",
        )


def validate_document_content(
    file_path: Path,
    spec: SupportedDocumentSpec,
    size: int,
    *,
    max_bytes: int,
) -> None:
    """Verify byte size and non-executing binary/text signature checks."""
    if size <= 0:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Uploaded file must not be empty.",
            errors=[
                FieldError(
                    field="file",
                    code="EMPTY_FILE",
                    message="Uploaded file has 0 bytes.",
                )
            ],
        )
    if size > max_bytes:
        raise AppError(
            ErrorCode.PAYLOAD_TOO_LARGE,
            f"Uploaded file exceeds the {max_bytes}-byte limit.",
        )

    if spec.extension == "pdf":
        _validate_pdf(file_path)
    elif spec.extension == "docx":
        _validate_docx(file_path)
    elif spec.extension in {"txt", "csv"}:
        _validate_utf8_text(file_path)
    elif spec.extension == "json":
        _validate_json(file_path)


__all__ = [
    "SUPPORTED_DOCUMENTS",
    "SupportedDocumentSpec",
    "normalize_mime_type",
    "validate_document_content",
    "validate_document_declaration",
]
