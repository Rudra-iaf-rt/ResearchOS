"""Opt-in OpenAI-compatible adapter for exact quotation selection."""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.assistant.service import Evidence
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


@dataclass(frozen=True)
class CompatibleProvider:
    endpoint: str
    model: str
    token: str | None
    timeout: float
    max_tokens: int
    retries: int
    name = "openai-compatible-excerpts"

    def select(
        self,
        instructions: str,
        question: str,
        evidence: tuple[Evidence, ...],
    ) -> object:
        context = {
            "question": question,
            "sources": [{"passage_id": str(row.passage_id), "text": row.text} for row in evidence],
        }
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [
                {
                    "role": "system",
                    "content": instructions
                    + (
                        ' Return JSON only in the shape {"selections": [{"passage_id": "UUID", '
                        '"quote": "exact substring"}]}. '
                        "Use an empty selections list if insufficient."
                    ),
                },
                {"role": "user", "content": json.dumps(context)},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = Request(
            f"{self.endpoint}/chat/completions",
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
        for attempt in range(self.retries + 1):
            try:
                with build_opener(_NoRedirect()).open(request, timeout=self.timeout) as result:
                    raw = result.read(65537)
                if len(raw) > 65536:
                    raise ValueError("Provider response exceeds the configured size limit.")
                message = json.loads(raw)["choices"][0]["message"]["content"]
                return json.loads(message)
            except HTTPError as exc:
                if exc.code not in {429, 502, 503, 504} or attempt >= self.retries:
                    break
            except (URLError, OSError):
                if attempt >= self.retries:
                    break
            except (ValueError, TypeError, KeyError, IndexError):
                break
        raise AppError(
            ErrorCode.UNAVAILABLE, "The assistant provider is unavailable or returned invalid data."
        )


def compatible_provider(settings: Settings) -> CompatibleProvider:
    if not settings.assistant_external_evidence_allowed:
        raise AppError(
            ErrorCode.UNAVAILABLE, "Sending evidence to an external provider is disabled."
        )
    endpoint = (settings.assistant_base_url or "").rstrip("/")
    try:
        url = urlsplit(endpoint)
        valid = url.hostname and (
            url.scheme == "https"
            or (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"})
        )
    except ValueError:
        valid = False
    if (
        not valid
        or url.username
        or url.password
        or url.query
        or url.fragment
        or not settings.assistant_model.strip()
    ):
        raise AppError(ErrorCode.UNAVAILABLE, "The assistant provider configuration is invalid.")
    return CompatibleProvider(
        endpoint,
        settings.assistant_model,
        settings.assistant_api_key.get_secret_value() if settings.assistant_api_key else None,
        settings.assistant_timeout_seconds,
        settings.assistant_max_output_tokens,
        settings.assistant_retries,
    )
