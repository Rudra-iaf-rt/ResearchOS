"""Streaming multipart/form-data parser for document uploads.

Reads chunks directly from ``request.stream()`` into a temporary staging file
while calculating SHA-256 and enforcing byte-size limits without buffering the
uploaded file in memory.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from fastapi import Request

from app.core.errors import AppError, ErrorCode, FieldError

_BOUNDARY_RE = re.compile(r'boundary=(?:"([^"]+)"|([^;\s]+))', re.IGNORECASE)
_PARAM_RE = re.compile(r'([a-zA-Z0-9_*]+)=(?:"([^"]*)"|([^;\s]*))')
_MAX_HEADER_BYTES = 16 * 1024
_MAX_FIELD_BYTES = 64 * 1024


@dataclass(slots=True)
class StagedMultipartUpload:
    """Result of streaming a multipart/form-data upload into staging."""

    fields: dict[str, str]
    filename: str
    content_type: str | None
    staging_path: Path
    size: int
    checksum_sha256: str

    def cleanup(self) -> None:
        """Delete the temporary staging file if it still exists."""
        with contextlib.suppress(OSError):
            self.staging_path.unlink(missing_ok=True)


def _extract_boundary(content_type: str | None) -> bytes:
    if not content_type:
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "Content-Type must be multipart/form-data.",
        )
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "multipart/form-data":
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "Content-Type must be multipart/form-data.",
        )
    match = _BOUNDARY_RE.search(content_type)
    if match is None:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Multipart Content-Type header is missing a boundary parameter.",
        )
    boundary = (match.group(1) or match.group(2) or "").strip()
    if not boundary or len(boundary) > 200:
        raise AppError(ErrorCode.BAD_REQUEST, "Invalid multipart boundary.")
    return boundary.encode("latin-1")


def _parse_part_headers(raw_headers: bytes) -> tuple[str | None, str | None, str | None]:
    """Return ``(field_name, filename, content_type)`` from multipart headers."""
    text = raw_headers.decode("utf-8", errors="replace")
    field_name: str | None = None
    filename: str | None = None
    ext_filename: str | None = None
    content_type: str | None = None

    for line in text.split("\r\n"):
        if ":" not in line:
            continue
        header_name, _, header_value = line.partition(":")
        lowered = header_name.strip().lower()
        value = header_value.strip()
        if lowered == "content-type":
            content_type = value
        elif lowered == "content-disposition":
            for match in _PARAM_RE.finditer(value):
                key = match.group(1).lower()
                raw_val = match.group(2) if match.group(2) is not None else (match.group(3) or "")
                if key == "name":
                    field_name = raw_val
                elif key == "filename":
                    filename = raw_val
                elif key == "filename*" and raw_val.lower().startswith("utf-8''"):
                    ext_filename = unquote(raw_val[7:])
    return field_name, (ext_filename if ext_filename is not None else filename), content_type


async def parse_streaming_multipart(
    request: Request,
    *,
    max_file_bytes: int,
    staging_dir: Path | None = None,
) -> StagedMultipartUpload:
    """Stream a ``multipart/form-data`` request to disk and compute SHA-256."""
    boundary = _extract_boundary(request.headers.get("content-type"))
    first_delimiter = b"--" + boundary
    part_delimiter = b"\r\n--" + boundary
    keep_tail = len(part_delimiter) + 4

    if staging_dir is not None:
        staging_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="researchos-upload-",
        suffix=".part",
        dir=str(staging_dir) if staging_dir is not None else None,
    )
    staging_path = Path(tmp_name)

    fields: dict[str, str] = {}
    uploaded_filename: str | None = None
    uploaded_content_type: str | None = None
    uploaded_size = 0
    hasher = hashlib.sha256()

    stream = request.stream()
    buf = bytearray()
    stream_done = False

    async def fill(min_bytes: int = 1) -> bool:
        nonlocal stream_done
        while len(buf) < min_bytes and not stream_done:
            try:
                chunk = await anext(stream)
            except StopAsyncIteration:
                stream_done = True
                break
            if chunk:
                buf.extend(chunk)
        return len(buf) >= min_bytes

    def _interrupted() -> AppError:
        return AppError(
            ErrorCode.BAD_REQUEST,
            "Upload stream was interrupted before completion.",
        )

    try:
        os.close(fd)

        # Locate opening boundary (--boundary\r\n).
        while True:
            idx = buf.find(first_delimiter)
            if idx != -1:
                del buf[: idx + len(first_delimiter)]
                break
            if len(buf) > _MAX_HEADER_BYTES:
                raise AppError(ErrorCode.BAD_REQUEST, "Malformed multipart preamble.")
            if not await fill(len(buf) + 1):
                raise _interrupted()

        if not await fill(2):
            raise _interrupted()
        if bytes(buf[:2]) == b"--":
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "No file was provided in the upload request.",
                errors=[
                    FieldError(
                        field="file",
                        code="REQUIRED",
                        message="A file part is required.",
                    )
                ],
            )
        if bytes(buf[:2]) != b"\r\n":
            raise AppError(ErrorCode.BAD_REQUEST, "Malformed multipart boundary.")
        del buf[:2]

        while True:
            # Read part headers terminated by \r\n\r\n.
            while True:
                header_end = buf.find(b"\r\n\r\n")
                if header_end != -1:
                    raw_headers = bytes(buf[:header_end])
                    del buf[: header_end + 4]
                    break
                if len(buf) > _MAX_HEADER_BYTES:
                    raise AppError(ErrorCode.BAD_REQUEST, "Multipart part headers too large.")
                if not await fill(len(buf) + 1):
                    raise _interrupted()

            field_name, filename, part_content_type = _parse_part_headers(raw_headers)
            if not field_name:
                raise AppError(ErrorCode.BAD_REQUEST, "Multipart part is missing a field name.")

            is_file_part = field_name == "file" or filename is not None
            if is_file_part:
                if field_name != "file":
                    raise AppError(
                        ErrorCode.VALIDATION_ERROR,
                        "Unexpected file field name; use 'file'.",
                    )
                if uploaded_filename is not None:
                    raise AppError(
                        ErrorCode.VALIDATION_ERROR,
                        "Only one file may be uploaded per request.",
                    )
                if filename is None:
                    raise AppError(
                        ErrorCode.VALIDATION_ERROR,
                        "Uploaded file part must include a filename.",
                    )
                uploaded_filename = filename
                uploaded_content_type = part_content_type

                with staging_path.open("wb") as out_file:
                    while True:
                        idx = buf.find(part_delimiter)
                        if idx != -1:
                            tail = bytes(buf[:idx])
                            if tail:
                                uploaded_size += len(tail)
                                if uploaded_size > max_file_bytes:
                                    raise AppError(
                                        ErrorCode.PAYLOAD_TOO_LARGE,
                                        f"Uploaded file exceeds the {max_file_bytes}-byte limit.",
                                    )
                                out_file.write(tail)
                                hasher.update(tail)
                            del buf[: idx + len(part_delimiter)]
                            break

                        safe_flush_len = len(buf) - keep_tail
                        if safe_flush_len > 0:
                            chunk_to_write = bytes(buf[:safe_flush_len])
                            uploaded_size += len(chunk_to_write)
                            if uploaded_size > max_file_bytes:
                                raise AppError(
                                    ErrorCode.PAYLOAD_TOO_LARGE,
                                    f"Uploaded file exceeds the {max_file_bytes}-byte limit.",
                                )
                            out_file.write(chunk_to_write)
                            hasher.update(chunk_to_write)
                            del buf[:safe_flush_len]

                        if not await fill(len(buf) + 1):
                            raise _interrupted()
            else:
                field_bytes = bytearray()
                while True:
                    idx = buf.find(part_delimiter)
                    if idx != -1:
                        field_bytes.extend(buf[:idx])
                        if len(field_bytes) > _MAX_FIELD_BYTES:
                            raise AppError(
                                ErrorCode.VALIDATION_ERROR,
                                f"Form field '{field_name}' exceeds maximum length.",
                            )
                        del buf[: idx + len(part_delimiter)]
                        break

                    safe_flush_len = len(buf) - keep_tail
                    if safe_flush_len > 0:
                        field_bytes.extend(buf[:safe_flush_len])
                        if len(field_bytes) > _MAX_FIELD_BYTES:
                            raise AppError(
                                ErrorCode.VALIDATION_ERROR,
                                f"Form field '{field_name}' exceeds maximum length.",
                            )
                        del buf[:safe_flush_len]

                    if not await fill(len(buf) + 1):
                        raise _interrupted()

                fields[field_name] = field_bytes.decode("utf-8", errors="replace")

            # After delimiter, expect either "--" (end of multipart) or "\r\n" (next part).
            if not await fill(2):
                raise _interrupted()
            marker = bytes(buf[:2])
            if marker == b"--":
                break
            if marker != b"\r\n":
                raise AppError(ErrorCode.BAD_REQUEST, "Malformed multipart closing delimiter.")
            del buf[:2]

        if uploaded_filename is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "No file was provided in the upload request.",
                errors=[
                    FieldError(
                        field="file",
                        code="REQUIRED",
                        message="A file part is required.",
                    )
                ],
            )

        return StagedMultipartUpload(
            fields=fields,
            filename=uploaded_filename,
            content_type=uploaded_content_type,
            staging_path=staging_path,
            size=uploaded_size,
            checksum_sha256=hasher.hexdigest(),
        )
    except Exception:
        staging_path.unlink(missing_ok=True)
        raise


__all__ = ["StagedMultipartUpload", "parse_streaming_multipart"]
