"""Run file parsers in a short-lived subprocess separate from the API."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from app.core.config import Settings
from app.intelligence.extraction import (
    ExtractedDocument,
    ExtractedPage,
    ExtractionError,
    extract_document,
)
from app.intelligence.providers import build_ocr_provider

CONFIG_FIELDS = {
    "extraction_max_chars_per_page",
    "extraction_max_total_chars",
    "extraction_min_text_chars_scanned",
    "extraction_max_pdf_pages",
    "ocr_provider",
    "ocr_tesseract_path",
    "ocr_timeout_seconds",
}


def extract_isolated(source: Path, extension: str, settings: Settings) -> ExtractedDocument:
    output = source.with_suffix(".extracted.json")
    safe_env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "LANG", "LC_ALL"}
    }
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.intelligence.extract_worker",
                str(source),
                extension,
                str(output),
            ],
            input=json.dumps(settings.model_dump(include=CONFIG_FIELDS)),
            encoding="utf-8",
            timeout=settings.extraction_timeout_seconds,
            env=safe_env,
            cwd=Path(__file__).resolve().parents[2],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ExtractionError(
            "Document parser did not finish within its processing budget."
        ) from exc
    if result.returncode != 0:
        raise ExtractionError("Document parser rejected the file or could not finish extraction.")
    try:
        content = json.loads(output.read_text(encoding="utf-8"))
        pages = [ExtractedPage(**page) for page in content.pop("pages")]
        return ExtractedDocument(pages=pages, **content)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ExtractionError("Document parser produced an invalid result.") from exc


def main() -> None:
    source, extension, output = sys.argv[1:]
    settings = Settings(_env_file=None, **json.load(sys.stdin))
    result = extract_document(
        Path(source), extension, settings=settings, ocr_provider=build_ocr_provider(settings)
    )
    Path(output).write_text(json.dumps(asdict(result), ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
