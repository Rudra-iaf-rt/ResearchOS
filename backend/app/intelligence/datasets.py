"""Bounded dataset inspection of already stored source files."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.documents.service import open_document_stream
from app.models.knowledge import ResearchFile
from app.storage.base import StorageError, StorageProvider


def _csv_summary(
    path: Path, settings: Settings
) -> tuple[dict[str, object], dict[str, object], list[object]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        columns = [value.strip() for value in next(reader, [])]
        if not columns or len(columns) > 500 or "" in columns or len(set(columns)) != len(columns):
            raise ValueError("CSV requires unique, nonempty column names (up to 500).")
        missing = dict.fromkeys(columns, 0)
        types = {name: set[str]() for name in columns}
        preview: list[object] = []
        count = 0
        for count, values in enumerate(reader, start=1):
            if count > settings.dataset_max_rows or len(values) != len(columns):
                raise ValueError("CSV row count or column width is invalid.")
            for key, value in zip(columns, values, strict=True):
                cell = value.strip()
                if not cell:
                    missing[key] += 1
                elif cell.lower() in {"true", "false"}:
                    types[key].add("boolean")
                else:
                    try:
                        int(cell)
                        types[key].add("integer")
                    except ValueError:
                        try:
                            float(cell)
                            types[key].add("number")
                        except ValueError:
                            types[key].add("text")
            if count <= settings.dataset_preview_rows:
                preview.append([value[:250] for value in values])
        return (
            {"columns": columns, "types": {key: sorted(values) for key, values in types.items()}},
            {"rowCount": count, "missing": missing},
            preview,
        )


def summarize_dataset(
    record: ResearchFile,
    extension: str,
    settings: Settings,
    provider: StorageProvider,
) -> tuple[dict[str, object], dict[str, object], list[object]]:
    if record.size > settings.dataset_max_upload_bytes:
        raise AppError(ErrorCode.PAYLOAD_TOO_LARGE, "Dataset exceeds the inspection size limit.")
    with TemporaryDirectory(prefix="researchos-dataset-") as directory:
        path = Path(directory) / "source"
        digest = hashlib.sha256()
        count = 0
        try:
            with path.open("wb") as handle:
                for chunk in open_document_stream(
                    provider, record, chunk_size=settings.document_upload_chunk_bytes
                ):
                    count += len(chunk)
                    if count > record.size:
                        raise AppError(ErrorCode.UNAVAILABLE, "Dataset integrity check failed.")
                    digest.update(chunk)
                    handle.write(chunk)
            if count != record.size or digest.hexdigest() != record.checksum_sha256:
                raise AppError(ErrorCode.UNAVAILABLE, "Dataset integrity check failed.")
            if extension == "csv":
                return _csv_summary(path, settings)
            with path.open(encoding="utf-8-sig") as stream:
                text = stream.read(settings.extraction_max_total_chars + 1)
            if len(text) > settings.extraction_max_total_chars:
                raise ValueError("Dataset exceeds the text inspection limit.")
            if extension == "txt":
                return {"type": "text"}, {"characters": len(text)}, [text[:1000]]
            value = json.loads(text)
            if isinstance(value, dict):
                return {"type": "object", "keys": sorted(value)[:200]}, {"items": len(value)}, []
            if isinstance(value, list):
                return {"type": "array"}, {"items": len(value)}, []
            return {"type": type(value).__name__}, {}, []
        except (ValueError, RecursionError, csv.Error) as exc:
            raise AppError(
                ErrorCode.VALIDATION_ERROR, "Dataset content could not be validated."
            ) from exc
        except (StorageError, OSError) as exc:
            raise AppError(ErrorCode.UNAVAILABLE, "Dataset binary could not be read.") from exc
