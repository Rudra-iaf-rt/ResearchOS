"""Provider interfaces and environment-configured adapters.

No provider secret is ever persisted, logged, or returned. Default providers
are deterministic/local or disabled; HTTP providers only call an explicitly
configured base URL and API key from settings/environment variables.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from app.core.config import Settings

logger = logging.getLogger("researchos.intelligence")

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_TAG_RE = re.compile(r"<[^>]+>")


class ProviderError(Exception):
    """Base error for optional intelligence provider failures."""


class OcrUnavailableError(ProviderError):
    pass


class EmbeddingProviderError(ProviderError):
    pass


class AnalysisProviderError(ProviderError):
    pass


class EnrichmentError(ProviderError):
    pass


# --- OCR --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OcrPageResult:
    text: str
    confidence: float | None
    provider: str


class OcrProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def available(self) -> bool: ...

    def extract_page(self, image_bytes: bytes, page_number: int) -> OcrPageResult: ...


class DisabledOcrProvider:
    @property
    def name(self) -> str:
        return "disabled"

    @property
    def available(self) -> bool:
        return False

    def extract_page(self, image_bytes: bytes, page_number: int) -> OcrPageResult:
        del image_bytes, page_number
        raise OcrUnavailableError("OCR provider is disabled.")


class TesseractOcrProvider:
    """Optional subprocess OCR adapter. Requires the Tesseract binary."""

    def __init__(self, executable: str = "tesseract", *, timeout_seconds: float = 30.0) -> None:
        self._configured = executable
        self._timeout = timeout_seconds
        self._resolved = shutil.which(executable)

    @property
    def name(self) -> str:
        return "tesseract"

    @property
    def available(self) -> bool:
        return self._resolved is not None

    def extract_page(self, image_bytes: bytes, page_number: int) -> OcrPageResult:
        if self._resolved is None:
            raise OcrUnavailableError("Tesseract binary is not installed or not on PATH.")
        if not image_bytes:
            raise OcrUnavailableError("Page has no embedded image for OCR.")
        suffix = ".png"
        if image_bytes[:3] == b"\xff\xd8\xff":
            suffix = ".jpg"
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
                handle.write(image_bytes)
                temp_path = Path(handle.name)
            completed = subprocess.run(  # noqa: S603 - fixed executable and arguments
                [self._resolved, str(temp_path), "stdout", "--psm", "6", "tsv"],
                capture_output=True,
                timeout=self._timeout,
                check=False,
            )
            if completed.returncode != 0:
                raise OcrUnavailableError(
                    f"Tesseract exited with status {completed.returncode} on page {page_number}."
                )
            lines: list[str] = []
            confidences: list[float] = []
            raw = completed.stdout.decode("utf-8", errors="replace")
            for line in raw.splitlines()[1:]:
                cells = line.split("\t")
                if len(cells) < 12:
                    continue
                word = cells[11].strip()
                if not word:
                    continue
                lines.append(word)
                try:
                    value = float(cells[10])
                except ValueError:
                    value = -1.0
                if value >= 0:
                    confidences.append(value)
            text = " ".join(lines)
            confidence = (
                round(sum(confidences) / len(confidences) / 100.0, 4) if confidences else None
            )
            return OcrPageResult(text=text, confidence=confidence, provider=self.name)
        except subprocess.TimeoutExpired as exc:
            raise OcrUnavailableError(f"OCR timed out on page {page_number}.") from exc
        except OSError as exc:
            raise OcrUnavailableError("OCR executable could not be started.") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


def build_ocr_provider(settings: Settings) -> OcrProvider:
    if settings.ocr_provider == "tesseract":
        return TesseractOcrProvider(
            settings.ocr_tesseract_path, timeout_seconds=settings.ocr_timeout_seconds
        )
    return DisabledOcrProvider()


# --- Embeddings -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EmbeddingBatch:
    vectors: list[list[float]]
    provider: str
    model: str
    dimensions: int


class EmbeddingProvider(Protocol):
    @property
    def provider_name(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    @property
    def available(self) -> bool: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class DisabledEmbeddingProvider:
    @property
    def provider_name(self) -> str:
        return "disabled"

    @property
    def model(self) -> str:
        return "disabled"

    @property
    def dimensions(self) -> int:
        return 0

    @property
    def available(self) -> bool:
        return False

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        del texts
        raise EmbeddingProviderError("Embedding provider is not configured.")


class HashingEmbeddingProvider:
    """Deterministic local feature-hashing embeddings for tests/offline use."""

    def __init__(self, *, model: str = "researchos-hash-v1", dimensions: int = 256) -> None:
        if dimensions < 8:
            raise ValueError("Hashing embeddings need at least 8 dimensions.")
        self._model = model
        self._dimensions = dimensions

    @property
    def provider_name(self) -> str:
        return "hash"

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def available(self) -> bool:
        return True

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        tokens = [token.lower() for token in _TOKEN_RE.findall(text)]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self._dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm > 0:
            vector = [round(value / norm, 8) for value in vector]
        return vector

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]


def _post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    headers: Mapping[str, str],
    timeout: float,
) -> Mapping[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - explicit configured URL
        raw = response.read(8 * 1024 * 1024)
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, Mapping):
        raise ValueError("Provider response was not a JSON object.")
    return parsed


class HttpEmbeddingProvider:
    """OpenAI-compatible ``/embeddings`` HTTP adapter with bounded retries."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        dimensions: int,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        cleaned = base_url.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Embedding base URL must be an http(s) URL.")
        self._base_url = cleaned
        self._api_key = api_key
        self._model = model
        self._dimensions = dimensions
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    @property
    def provider_name(self) -> str:
        return "http"

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def available(self) -> bool:
        return True

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                payload: dict[str, Any] = {"model": self._model, "input": list(texts)}
                if self._dimensions:
                    payload["dimensions"] = self._dimensions
                response = _post_json(
                    f"{self._base_url}/embeddings",
                    payload,
                    headers=headers,
                    timeout=self._timeout,
                )
                data = response.get("data")
                if not isinstance(data, list) or len(data) != len(texts):
                    raise EmbeddingProviderError("Embedding provider returned an invalid batch.")
                ordered = sorted(
                    data,
                    key=lambda item: item.get("index", 0) if isinstance(item, Mapping) else 0,
                )
                vectors: list[list[float]] = []
                for item in ordered:
                    raw_vector = item.get("embedding") if isinstance(item, Mapping) else None
                    if not isinstance(raw_vector, list) or not raw_vector:
                        raise EmbeddingProviderError("Embedding provider returned an empty vector.")
                    vector = [float(value) for value in raw_vector]
                    if any(not math.isfinite(value) for value in vector):
                        raise EmbeddingProviderError(
                            "Embedding provider returned non-finite values."
                        )
                    vectors.append(vector)
                dimensions = len(vectors[0])
                if dimensions and dimensions != self._dimensions:
                    self._dimensions = dimensions
                return vectors
            except (
                HTTPError,
                URLError,
                TimeoutError,
                OSError,
                ValueError,
                EmbeddingProviderError,
            ) as exc:
                last_error = exc
                status = getattr(exc, "code", None)
                retryable = status is None or status == 429 or int(status) >= 500
                if attempt >= self._max_retries or not retryable:
                    break
                time.sleep(min(0.25 * (2**attempt), 2.0))
        raise EmbeddingProviderError(
            f"Embedding provider failed after {self._max_retries + 1} attempt(s)."
        ) from last_error


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embeddings_provider == "hash":
        return HashingEmbeddingProvider(
            model=settings.embeddings_model, dimensions=settings.embeddings_dimensions
        )
    if settings.embeddings_provider == "http":
        if not settings.embeddings_base_url:
            return DisabledEmbeddingProvider()
        return HttpEmbeddingProvider(
            base_url=settings.embeddings_base_url,
            api_key=settings.embeddings_api_key,
            model=settings.embeddings_model,
            dimensions=settings.embeddings_dimensions,
            timeout_seconds=settings.embeddings_timeout_seconds,
            max_retries=settings.embeddings_max_retries,
        )
    return DisabledEmbeddingProvider()


# --- Analysis ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AnalysisSuggestion:
    field_name: str
    value: str | None
    source_page: int | None
    source_passage_id: Any | None
    source_text: str | None
    method: str
    confidence: float | None


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    document_id: str
    filename: str
    passages: list[dict[str, Any]]


class AnalysisProvider(Protocol):
    @property
    def provider_name(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def available(self) -> bool: ...

    def analyze(self, context: AnalysisContext) -> list[AnalysisSuggestion]: ...


class DisabledAnalysisProvider:
    @property
    def provider_name(self) -> str:
        return "disabled"

    @property
    def model(self) -> str:
        return ""

    @property
    def available(self) -> bool:
        return False

    def analyze(self, context: AnalysisContext) -> list[AnalysisSuggestion]:
        del context
        raise AnalysisProviderError("No analysis provider is configured.")


_DIRECT_PATTERNS: dict[str, tuple[str, ...]] = {
    "problem": (
        r"\bproblem statement\b[:\s]+(.+)",
        r"\b(?:this|the) (?:paper|study|work) (?:addresses|investigates|examines|studies)\s+(.+)",
        r"\bwe (?:address|investigate|examine|study)\s+(.+)",
    ),
    "objectives": (
        r"\bobjectives?\b[:\s]+(.+)",
        r"\bthe (?:aim|goal) of (?:this|the) (?:paper|study|work) is (?:to\s+)?(.+)",
    ),
    "questions": (
        r"\bresearch questions?\b[:\s]+(.+)",
        r"\bwe ask\b[:\s]+(.+)",
    ),
    "methodology": (
        r"\bmethod(?:s|ology)?\b[:\s]+(.+)",
        r"\bwe (?:use|used|employ|employed|apply|applied|conduct|conducted)\s+(.+)",
    ),
    "dataset": (
        r"\b(?:dataset|data set|corpus)\b[:\s]+(.+)",
        r"\bwe (?:collected|used|assembled|curated)\s+(.+?)\s+(?:dataset|data set|corpus|data)\b",
    ),
    "tools": (
        r"\b(?:tools?|software|framework)\b[:\s]+(.+)",
        r"\busing\s+(Python|R|MATLAB|SPSS|Stata|SQL|PyTorch|TensorFlow)\b(.{0,160})",
    ),
    "experimental_setup": (
        r"\bexperimental (?:setup|design|procedure)\b[:\s]+(.+)",
        r"\bexperiments?\b[:\s]+(.+)",
    ),
    "findings": (
        r"\b(?:findings?|results?)\b[:\s]+(.+)",
        r"\bresults? (?:show|indicate|suggest|demonstrate|reveal)\s+(.+)",
    ),
    "contributions": (
        r"\bcontributions?\b[:\s]+(.+)",
        r"\b(?:this|our) (?:paper|work|study) "
        r"(?:contributes|makes the following contributions)\s+(.+)",
    ),
    "limitations": (
        r"\blimitations?\b[:\s]+(.+)",
        r"\b(?:a|one) limitation (?:is|of this) (.+)",
    ),
    "future_directions": (
        r"\bfuture (?:work|directions?|research)\b[:\s]+(.+)",
        r"\bfuture (?:work|studies|research) (?:should|could|may|will)\s+(.+)",
    ),
}


class DirectExtractionAnalysisProvider:
    """Deterministic non-AI extraction of explicitly stated sentences.

    Every value is a contiguous quote from an indexed passage with its page and
    passage id; it is labelled ``direct_extraction`` rather than represented as
    an AI interpretation.
    """

    @property
    def provider_name(self) -> str:
        return "direct_extraction"

    @property
    def model(self) -> str:
        return "rule-extractor-v1"

    @property
    def available(self) -> bool:
        return True

    def analyze(self, context: AnalysisContext) -> list[AnalysisSuggestion]:
        from app.intelligence.constants import ANALYSIS_FIELDS

        sentences: list[tuple[dict[str, Any], str]] = []
        for passage in context.passages:
            text = re.sub(r"\s+", " ", str(passage.get("text") or "")).strip()
            if not text:
                continue
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                cleaned = sentence.strip()
                if 12 <= len(cleaned) <= 600:
                    sentences.append((passage, cleaned))
        suggestions: list[AnalysisSuggestion] = []
        for field_name in ANALYSIS_FIELDS:
            patterns = _DIRECT_PATTERNS.get(field_name, ())
            found: AnalysisSuggestion | None = None
            for pattern in patterns:
                compiled = re.compile(pattern, re.IGNORECASE)
                for passage, sentence in sentences:
                    match = compiled.search(sentence)
                    if not match:
                        continue
                    value = match.group(0).strip() if match.groups() else sentence
                    if not value or len(value) < 8:
                        continue
                    found = AnalysisSuggestion(
                        field_name=field_name,
                        value=value[:1200],
                        source_page=int(passage["page_number"]),
                        source_passage_id=passage.get("id"),
                        source_text=sentence[:1200],
                        method="direct_extraction",
                        confidence=0.55,
                    )
                    break
                if found:
                    break
            if found:
                suggestions.append(found)
        return suggestions


class HttpAnalysisProvider:
    """OpenAI-compatible chat-completions adapter with explicit labeling."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 1,
    ) -> None:
        cleaned = base_url.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Analysis base URL must be an http(s) URL.")
        self._base_url = cleaned
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    @property
    def provider_name(self) -> str:
        return "http"

    @property
    def model(self) -> str:
        return self._model

    @property
    def available(self) -> bool:
        return True

    def analyze(self, context: AnalysisContext) -> list[AnalysisSuggestion]:
        from app.intelligence.constants import ANALYSIS_FIELDS

        {
            str(passage.get("id")): index
            for index, passage in enumerate(context.passages)
            if passage.get("id") is not None
        }
        prompt_passages = [
            {
                "index": index,
                "page": passage.get("page_number"),
                "text": str(passage.get("text") or "")[:4000],
            }
            for index, passage in enumerate(context.passages)
        ]
        system = (
            "Extract only what is stated in the supplied document passages. Return a JSON "
            "object mapping each requested field to {value, passageIndex, confidence}. "
            "Use null value when the document does not state the field. Fields: "
            + ", ".join(ANALYSIS_FIELDS)
        )
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"filename": context.filename, "passages": prompt_passages}
                    ),
                },
            ],
        }
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = _post_json(
                    f"{self._base_url}/chat/completions",
                    payload,
                    headers=headers,
                    timeout=self._timeout,
                )
                choices = response.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise AnalysisProviderError("Analysis provider returned no choices.")
                message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
                content = message.get("content") if isinstance(message, Mapping) else None
                if not isinstance(content, str):
                    raise AnalysisProviderError("Analysis provider returned no content.")
                cleaned = content.strip()
                if cleaned.startswith("```"):
                    cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned)
                parsed = json.loads(cleaned)
                if not isinstance(parsed, Mapping):
                    raise AnalysisProviderError("Analysis provider did not return an object.")
                suggestions: list[AnalysisSuggestion] = []
                for field_name in ANALYSIS_FIELDS:
                    item = parsed.get(field_name)
                    if not isinstance(item, Mapping):
                        continue
                    value = item.get("value")
                    if value is None:
                        continue
                    text = str(value).strip()[:2000]
                    if not text:
                        continue
                    raw_index = item.get("passageIndex")
                    source_index: int | None = None
                    if isinstance(raw_index, int) and 0 <= raw_index < len(context.passages):
                        source_index = raw_index
                    source = context.passages[source_index] if source_index is not None else None
                    try:
                        value = item.get("confidence")
                        confidence = float(value) if isinstance(value, (str, int, float)) else None
                    except (TypeError, ValueError):
                        confidence = None
                    if confidence is not None:
                        confidence = max(0.0, min(1.0, confidence))
                    suggestions.append(
                        AnalysisSuggestion(
                            field_name=field_name,
                            value=text,
                            source_page=int(source["page_number"]) if source else None,
                            source_passage_id=source.get("id") if source else None,
                            source_text=(str(source.get("text") or "")[:1200] if source else None),
                            method="machine_interpretation",
                            confidence=confidence,
                        )
                    )
                return suggestions
            except (
                HTTPError,
                URLError,
                TimeoutError,
                OSError,
                ValueError,
                AnalysisProviderError,
            ) as exc:
                last_error = exc
                status = getattr(exc, "code", None)
                retryable = status is None or status == 429 or int(status) >= 500
                if attempt >= self._max_retries or not retryable:
                    break
                time.sleep(min(0.25 * (2**attempt), 2.0))
        raise AnalysisProviderError(
            f"Analysis provider failed after {self._max_retries + 1} attempt(s)."
        ) from last_error


def build_analysis_provider(settings: Settings) -> AnalysisProvider:
    if settings.analysis_provider == "direct":
        return DirectExtractionAnalysisProvider()
    if settings.analysis_provider == "http":
        if not settings.analysis_base_url:
            return DisabledAnalysisProvider()
        return HttpAnalysisProvider(
            base_url=settings.analysis_base_url,
            api_key=settings.analysis_api_key,
            model=settings.analysis_model,
            timeout_seconds=settings.analysis_timeout_seconds,
            max_retries=settings.analysis_max_retries,
        )
    return DisabledAnalysisProvider()


# --- Crossref metadata enrichment -------------------------------------------


class MetadataEnricher(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def available(self) -> bool: ...

    def enrich_doi(self, doi: str) -> dict[str, Any]: ...


class CrossrefEnricher:
    def __init__(
        self,
        *,
        base_url: str = "https://api.crossref.org",
        timeout_seconds: float = 10.0,
        mailto: str | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._mailto = mailto

    @property
    def name(self) -> str:
        return "crossref"

    @property
    def available(self) -> bool:
        return True

    def enrich_doi(self, doi: str) -> dict[str, Any]:
        query = urlencode({"mailto": self._mailto}) if self._mailto else ""
        url = f"{self._base_url}/works/{quote(doi, safe='')}"
        if query:
            url = f"{url}?{query}"
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "ResearchOS/0.1 (metadata enrichment)",
            },
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                raw = response.read(4 * 1024 * 1024)
            parsed = json.loads(raw.decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            raise EnrichmentError("Crossref enrichment request failed.") from exc
        message = parsed.get("message") if isinstance(parsed, Mapping) else None
        if not isinstance(message, Mapping):
            raise EnrichmentError("Crossref returned an unexpected response.")
        fields: dict[str, Any] = {}
        titles = message.get("title")
        if isinstance(titles, list) and titles and str(titles[0]).strip():
            fields["title"] = re.sub(r"\s+", " ", str(titles[0])).strip()
        authors = message.get("author")
        if isinstance(authors, list):
            names: list[str] = []
            for author in authors:
                if not isinstance(author, Mapping):
                    continue
                given = str(author.get("given") or "").strip()
                family = str(author.get("family") or "").strip()
                name = " ".join(part for part in (given, family) if part)
                if name:
                    names.append(name)
            if names:
                fields["authors"] = names
        if isinstance(message.get("abstract"), str) and message["abstract"].strip():
            fields["abstract"] = re.sub(r"\s+", " ", _TAG_RE.sub(" ", message["abstract"])).strip()
        for date_key in ("published-print", "published-online", "issued", "created"):
            value = message.get(date_key)
            date_part = value.get("date-parts") if isinstance(value, Mapping) else None
            if (
                isinstance(date_part, list)
                and date_part
                and isinstance(date_part[0], list)
                and date_part[0]
                and isinstance(date_part[0][0], int)
            ):
                fields["year"] = date_part[0][0]
                break
        container = message.get("container-title")
        if isinstance(container, list) and container and str(container[0]).strip():
            fields["venue"] = str(container[0]).strip()
        if isinstance(message.get("publisher"), str) and message["publisher"].strip():
            fields["publisher"] = message["publisher"].strip()
        if isinstance(message.get("subject"), list) and message["subject"]:
            fields["keywords"] = [
                str(item).strip() for item in message["subject"] if str(item).strip()
            ]
        if isinstance(message.get("type"), str) and message["type"].strip():
            type_map = {
                "journal-article": "article",
                "proceedings-article": "conference_paper",
                "book-chapter": "book_chapter",
                "book": "book",
                "posted-content": "preprint",
                "dataset": "dataset",
                "report": "report",
            }
            fields["document_type"] = type_map.get(message["type"], message["type"])
        if isinstance(message.get("ISBN"), list) and message["ISBN"]:
            fields["isbn"] = str(message["ISBN"][0]).strip()
        if isinstance(message.get("DOI"), str) and message["DOI"].strip():
            fields["doi"] = message["DOI"].strip().lower()
        fields["_source_url"] = f"https://doi.org/{doi}"
        return fields


def build_enricher(settings: Settings) -> MetadataEnricher | None:
    if not settings.enrichment_enabled:
        return None
    return CrossrefEnricher(
        base_url=settings.crossref_base_url,
        timeout_seconds=settings.crossref_timeout_seconds,
        mailto=settings.crossref_mailto,
    )


__all__ = [
    "AnalysisContext",
    "AnalysisProvider",
    "AnalysisProviderError",
    "AnalysisSuggestion",
    "CrossrefEnricher",
    "DirectExtractionAnalysisProvider",
    "DisabledAnalysisProvider",
    "DisabledEmbeddingProvider",
    "DisabledOcrProvider",
    "EmbeddingBatch",
    "EmbeddingProvider",
    "EmbeddingProviderError",
    "EnrichmentError",
    "HashingEmbeddingProvider",
    "HttpAnalysisProvider",
    "HttpEmbeddingProvider",
    "MetadataEnricher",
    "OcrPageResult",
    "OcrProvider",
    "OcrUnavailableError",
    "ProviderError",
    "TesseractOcrProvider",
    "build_analysis_provider",
    "build_embedding_provider",
    "build_enricher",
    "build_ocr_provider",
]
