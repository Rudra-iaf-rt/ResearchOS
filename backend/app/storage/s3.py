"""S3-compatible object storage provider (AWS S3 and MinIO) using AWS SigV4."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import ssl
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from app.storage.base import (
    StorageIntegrityError,
    StorageObjectNotFoundError,
    StorageUnavailableError,
    StoredObject,
)
from app.storage.paths import validate_storage_key

_UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


class S3StorageProvider:
    """Streaming S3 / MinIO client signed with AWS Signature Version 4."""

    def __init__(
        self,
        *,
        provider_name: str,
        bucket: str,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        endpoint_url: str | None = None,
        session_token: str | None = None,
        use_path_style: bool = True,
        prefix: str = "",
        timeout_seconds: float = 30.0,
        verify_tls: bool = True,
        chunk_size: int = 65536,
    ) -> None:
        self._provider_name = provider_name
        self._bucket = bucket
        self._region = region
        self._access_key_id = access_key_id
        self._secret_access_key = secret_access_key
        self._session_token = session_token
        self._use_path_style = use_path_style
        self._prefix = prefix.strip("/")
        self._timeout = timeout_seconds
        self._verify_tls = verify_tls
        self._chunk_size = chunk_size

        resolved_endpoint = endpoint_url or f"https://s3.{region}.amazonaws.com"
        parts = urlsplit(resolved_endpoint)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("Invalid S3 endpoint URL")
        self._scheme = parts.scheme
        self._netloc = parts.netloc
        self._base_path = parts.path.rstrip("/")

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def _object_key(self, storage_key: str) -> str:
        validated = validate_storage_key(storage_key)
        return f"{self._prefix}/{validated}" if self._prefix else validated

    def _request_target(self, object_key: str) -> tuple[str, str]:
        encoded_key = quote(object_key, safe="/-_.~")
        encoded_bucket = quote(self._bucket, safe="-_.~")
        if self._use_path_style:
            host = self._netloc
            path = f"{self._base_path}/{encoded_bucket}/{encoded_key}"
        else:
            host = f"{encoded_bucket}.{self._netloc}"
            path = f"{self._base_path}/{encoded_key}"
        if not path.startswith("/"):
            path = "/" + path
        return host, path

    def _connect(self, host: str) -> http.client.HTTPConnection:
        hostname, _, port_raw = host.partition(":")
        port = int(port_raw) if port_raw else (443 if self._scheme == "https" else 80)
        if self._scheme == "https":
            context = (
                ssl.create_default_context()
                if self._verify_tls
                else ssl._create_unverified_context()  # noqa: S501 - explicit opt-out for dev MinIO
            )
            return http.client.HTTPSConnection(
                hostname,
                port=port,
                timeout=self._timeout,
                context=context,
            )
        return http.client.HTTPConnection(hostname, port=port, timeout=self._timeout)

    def _signed_headers(
        self,
        *,
        method: str,
        host: str,
        canonical_uri: str,
        payload_hash: str,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, str]:
        now = datetime.now(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")

        headers: dict[str, str] = {
            "host": host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if self._session_token:
            headers["x-amz-security-token"] = self._session_token
        if extra_headers:
            for key, value in extra_headers.items():
                headers[key.lower()] = value.strip()

        sorted_keys = sorted(headers)
        canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted_keys)
        signed_headers = ";".join(sorted_keys)

        canonical_request = "\n".join(
            [
                method.upper(),
                canonical_uri,
                "",
                canonical_headers,
                signed_headers,
                payload_hash,
            ]
        )
        credential_scope = f"{date_stamp}/{self._region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        signature = hmac.new(
            _signing_key(self._secret_access_key, date_stamp, self._region),
            string_to_sign.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        headers["authorization"] = (
            "AWS4-HMAC-SHA256 "
            f"Credential={self._access_key_id}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, "
            f"Signature={signature}"
        )
        return headers

    def put_file(
        self,
        *,
        storage_key: str,
        file_path: Path,
        size: int,
        checksum_sha256: str,
        content_type: str,
    ) -> StoredObject:
        object_key = self._object_key(storage_key)
        host, path = self._request_target(object_key)
        digest = checksum_sha256.lower()
        headers = self._signed_headers(
            method="PUT",
            host=host,
            canonical_uri=path,
            payload_hash=digest,
            extra_headers={
                "content-length": str(size),
                "content-type": content_type,
                "x-amz-meta-sha256": digest,
            },
        )

        conn = self._connect(host)
        try:
            conn.putrequest("PUT", path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.endheaders()

            written = 0
            hasher = hashlib.sha256()
            with file_path.open("rb") as handle:
                while True:
                    chunk = handle.read(self._chunk_size)
                    if not chunk:
                        break
                    conn.send(chunk)
                    hasher.update(chunk)
                    written += len(chunk)

            if written != size or hasher.hexdigest() != digest:
                raise StorageIntegrityError("Uploaded stream size or SHA-256 mismatch.")

            response = conn.getresponse()
            response.read()
            if response.status not in (200, 201):
                raise StorageUnavailableError(
                    f"Object storage rejected upload with status {response.status}."
                )
            etag = (response.getheader("ETag") or "").strip('"') or None
            return StoredObject(
                storage_key=storage_key,
                size=written,
                checksum_sha256=digest,
                provider=self.provider_name,
                etag=etag,
            )
        except StorageIntegrityError:
            raise
        except StorageUnavailableError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            raise StorageUnavailableError("Object storage service is unavailable.") from exc
        finally:
            conn.close()

    def open_stream(self, storage_key: str, *, chunk_size: int = 65536) -> Iterator[bytes]:
        object_key = self._object_key(storage_key)
        host, path = self._request_target(object_key)
        headers = self._signed_headers(
            method="GET",
            host=host,
            canonical_uri=path,
            payload_hash=_UNSIGNED_PAYLOAD,
        )
        conn = self._connect(host)
        try:
            conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            raise StorageUnavailableError("Object storage service is unavailable.") from exc

        if response.status == 404:
            response.read()
            conn.close()
            raise StorageObjectNotFoundError("Stored document binary was not found.")
        if response.status != 200:
            response.read()
            conn.close()
            raise StorageUnavailableError(
                f"Object storage failed to read document (status {response.status})."
            )

        def _stream() -> Iterator[bytes]:
            try:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk
            except (OSError, http.client.HTTPException) as exc:
                raise StorageUnavailableError(
                    "Object storage stream interrupted while reading document."
                ) from exc
            finally:
                conn.close()

        return _stream()

    def head(self, storage_key: str) -> StoredObject | None:
        object_key = self._object_key(storage_key)
        host, path = self._request_target(object_key)
        headers = self._signed_headers(
            method="HEAD",
            host=host,
            canonical_uri=path,
            payload_hash=_UNSIGNED_PAYLOAD,
        )
        conn = self._connect(host)
        try:
            conn.putrequest("HEAD", path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            response.read()
            if response.status == 404:
                return None
            if response.status != 200:
                raise StorageUnavailableError(
                    f"Object storage metadata check failed (status {response.status})."
                )
            content_length = int(response.getheader("Content-Length") or "0")
            meta_sha = response.getheader("x-amz-meta-sha256") or ""
            etag = (response.getheader("ETag") or "").strip('"') or None
            return StoredObject(
                storage_key=storage_key,
                size=content_length,
                checksum_sha256=meta_sha,
                provider=self.provider_name,
                etag=etag,
            )
        except StorageUnavailableError:
            raise
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise StorageUnavailableError("Object storage service is unavailable.") from exc
        finally:
            conn.close()

    def verify_checksum(self, storage_key: str, expected_sha256: str) -> bool:
        hasher = hashlib.sha256()
        for chunk in self.open_stream(storage_key, chunk_size=self._chunk_size):
            hasher.update(chunk)
        return hasher.hexdigest() == expected_sha256.lower()

    def delete(self, storage_key: str) -> None:
        object_key = self._object_key(storage_key)
        host, path = self._request_target(object_key)
        headers = self._signed_headers(
            method="DELETE",
            host=host,
            canonical_uri=path,
            payload_hash=_UNSIGNED_PAYLOAD,
        )
        conn = self._connect(host)
        try:
            conn.putrequest("DELETE", path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            response.read()
            if response.status not in (200, 204, 404):
                raise StorageUnavailableError(
                    f"Object storage failed to delete document (status {response.status})."
                )
        except StorageUnavailableError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            raise StorageUnavailableError("Object storage service is unavailable.") from exc
        finally:
            conn.close()


__all__ = ["S3StorageProvider"]
