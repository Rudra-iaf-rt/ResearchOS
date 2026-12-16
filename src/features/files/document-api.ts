import type { ResearchFile, UploadStatus } from "@/types";
import { API_V1_PREFIX } from "@/services/contracts";
import {
  readCutoverConfig,
  type CutoverEnv,
} from "@/services/cutover/config";
import { inferFileKind } from "./lib";

/**
 * WP-9.1 document client.
 *
 * Binary uploads and downloads use the same cutover configuration and `/api/v1`
 * namespace as the server-authoritative transport. The default local demo mode
 * has no target configured, so nothing here is called unless the deployment
 * opts in by setting the server flag, base URL, and workspace id.
 */
export interface DocumentServerTarget {
  baseUrl: string;
  workspaceId: string;
}

export function documentServerTarget(
  env: CutoverEnv | undefined = undefined,
): DocumentServerTarget | null {
  const config = readCutoverConfig(env ?? (import.meta.env as CutoverEnv));
  if (!config.enabled || !config.baseUrl || !config.workspaceId) return null;
  return { baseUrl: config.baseUrl, workspaceId: config.workspaceId };
}

export function isDocumentServerConfigured(): boolean {
  return documentServerTarget() !== null;
}

export interface DocumentClientErrorInit {
  status?: number;
  code?: string | null;
  fieldCode?: string | null;
  existingFileId?: string | null;
  retryable?: boolean;
  aborted?: boolean;
  body?: unknown;
}

export class DocumentClientError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly fieldCode: string | null;
  readonly existingFileId: string | null;
  readonly retryable: boolean;
  readonly aborted: boolean;
  readonly body: unknown;

  constructor(message: string, init: DocumentClientErrorInit = {}) {
    super(message);
    this.name = "DocumentClientError";
    this.status = init.status ?? 0;
    this.code = init.code ?? null;
    this.fieldCode = init.fieldCode ?? null;
    this.existingFileId = init.existingFileId ?? null;
    this.retryable = init.retryable ?? false;
    this.aborted = init.aborted ?? false;
    this.body = init.body ?? null;
  }

  get isDuplicateChecksum(): boolean {
    return (
      this.fieldCode === "DUPLICATE_CHECKSUM" ||
      (this.status === 409 && this.existingFileId !== null)
    );
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function asString(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function asNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function isRetryableStatus(status: number): boolean {
  return [
    0, 408, 425, 429, 500, 502, 503, 504,
  ].includes(status);
}

function parseProblem(status: number, raw: string): DocumentClientError {
  let body: unknown = null;
  if (raw.trim() !== "") {
    try {
      body = JSON.parse(raw) as unknown;
    } catch {
      body = null;
    }
  }
  const record = isRecord(body) ? body : null;
  const errors =
    record && Array.isArray(record.errors)
      ? record.errors.filter(isRecord)
      : [];
  const duplicateError =
    errors.find((item) => item.code === "DUPLICATE_CHECKSUM") ?? null;
  const firstFieldError = duplicateError ?? errors[0] ?? null;
  const fieldCode = asString(firstFieldError?.code);
  const detail =
    asString(duplicateError?.message) ??
    asString(record?.detail) ??
    asString(record?.message) ??
    asString(record?.title);
  const code = asString(record?.code);
  const existingFileId = asString(record?.existingFileId);
  const fallback =
    status === 413
      ? "The file exceeds the server's upload size limit."
      : status === 415
        ? "This file type or content type is not supported."
        : status === 409 && fieldCode === "DUPLICATE_CHECKSUM"
          ? "A file with identical content already exists in this workspace."
          : status >= 500
            ? "The document storage service is temporarily unavailable."
            : `The server rejected the request (${status}).`;
  return new DocumentClientError(detail ?? fallback, {
    status,
    code,
    fieldCode,
    existingFileId,
    retryable: isRetryableStatus(status),
    body,
  });
}

function isFileKind(value: unknown): value is ResearchFile["kind"] {
  return (
    value === "pdf" ||
    value === "dataset" ||
    value === "image" ||
    value === "document" ||
    value === "code" ||
    value === "spreadsheet" ||
    value === "archive"
  );
}

function asUploadStatus(value: unknown): UploadStatus {
  return value === "completed" ? "completed" : "metadata_only";
}

function mapUploadedBy(value: unknown, fallbackName: string): ResearchFile["uploadedBy"] {
  const record = isRecord(value) ? value : {};
  const name = asString(record.name) ?? fallbackName;
  const initials =
    asString(record.initials) ??
    name
      .split(" ")
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("");
  return {
    id: asString(record.id) ?? "server",
    name,
    initials,
    color: asString(record.color) ?? "#0f766e",
    ...(asString(record.role) ? { role: asString(record.role) as string } : {}),
  };
}

/** Map a camelCase v1 file row to the local `ResearchFile` model. */
export function mapServerDocument(row: Record<string, unknown>): ResearchFile {
  const id = asString(row.id);
  if (!id) {
    throw new DocumentClientError(
      "The document server returned a file record without an id.",
      { status: 0, code: "INVALID_RESPONSE", body: row },
    );
  }
  const name = asString(row.name) ?? "Untitled file";
  const uploadStatus = asUploadStatus(row.uploadStatus);
  const size = asNumber(row.size) ?? 0;
  const uploadedAt =
    asString(row.uploadedAt) ?? asString(row.createdAt) ?? new Date().toISOString();
  const description = asString(row.description);
  const contentType = asString(row.contentType);
  const checksumSha256 = asString(row.checksumSha256);
  const storageProvider = asString(row.storageProvider);
  return {
    id,
    workspaceId: asString(row.workspaceId) ?? undefined,
    createdBy: asString(row.createdBy) ?? undefined,
    updatedBy: asString(row.updatedBy) ?? undefined,
    version: asNumber(row.version) ?? undefined,
    name,
    kind: isFileKind(row.kind) ? row.kind : inferFileKind(name),
    size,
    folderId: asString(row.folderId),
    projectId: asString(row.projectId),
    uploadedAt,
    uploadedBy: mapUploadedBy(row.uploadedBy, "Research workspace"),
    starred: row.starred === true,
    ...(description ? { description } : {}),
    uploadStatus,
    contentType,
    checksumSha256,
    storageProvider,
    hasContent: row.hasContent === true || uploadStatus === "completed",
  };
}

function documentUrl(target: DocumentServerTarget, suffix: string): string {
  return (
    `${target.baseUrl.replace(/\/+$/, "")}${API_V1_PREFIX}` +
    `/workspaces/${encodeURIComponent(target.workspaceId)}/files${suffix}`
  );
}

export interface UploadDocumentFields {
  folderId?: string | null;
  projectId?: string | null;
  description?: string | null;
}

export interface UploadDocumentOptions {
  target?: DocumentServerTarget | null;
  idempotencyKey: string;
  onProgress?: (percent: number) => void;
  signal?: AbortSignal;
  /** Injectable for tests; defaults to `() => new XMLHttpRequest()`. */
  xhrFactory?: () => XMLHttpRequest;
}

/**
 * Stream one file to the server with an `Idempotency-Key`.
 *
 * The same key must be reused when retrying a failed or interrupted attempt;
 * the server replays the committed 201 response instead of creating a second
 * document. Progress is reported by the browser upload events.
 */
export function uploadDocumentToServer(
  file: File,
  fields: UploadDocumentFields,
  options: UploadDocumentOptions,
): Promise<ResearchFile> {
  const target = options.target ?? documentServerTarget();
  if (!target) {
    return Promise.reject(
      new DocumentClientError(
        "Document storage is not configured for this workspace.",
        { code: "NOT_CONFIGURED" },
      ),
    );
  }
  if (!options.idempotencyKey.trim()) {
    return Promise.reject(
      new DocumentClientError("An upload needs an idempotency key.", {
        code: "MISSING_IDEMPOTENCY_KEY",
      }),
    );
  }
  if (options.signal?.aborted) {
    return Promise.reject(
      new DocumentClientError("Upload cancelled.", {
        code: "ABORTED",
        aborted: true,
        retryable: true,
      }),
    );
  }

  return new Promise<ResearchFile>((resolve, reject) => {
    let settled = false;
    const finish = (fn: () => void) => {
      if (settled) return;
      settled = true;
      options.signal?.removeEventListener("abort", onSignalAbort);
      fn();
    };

    let xhr: XMLHttpRequest;
    try {
      xhr = options.xhrFactory ? options.xhrFactory() : new XMLHttpRequest();
    } catch (error) {
      reject(
        new DocumentClientError(
          error instanceof Error ? error.message : "Could not start the upload.",
          { code: "XHR_UNAVAILABLE" },
        ),
      );
      return;
    }

    function onSignalAbort() {
      try {
        xhr.abort();
      } catch {
        // Ignore: onabort/onerror below still settle the promise.
      }
      finish(() =>
        reject(
          new DocumentClientError("Upload cancelled.", {
            code: "ABORTED",
            aborted: true,
            retryable: true,
          }),
        ),
      );
    }

    const form = new FormData();
    form.append("file", file, file.name);
    if (fields.folderId) form.append("folderId", fields.folderId);
    if (fields.projectId) form.append("projectId", fields.projectId);
    if (fields.description && fields.description.trim() !== "") {
      form.append("description", fields.description.trim());
    }

    try {
      xhr.open("POST", documentUrl(target, "/upload"));
      xhr.setRequestHeader("Accept", "application/json");
      xhr.setRequestHeader("X-Workspace-Id", target.workspaceId);
      xhr.setRequestHeader("Idempotency-Key", options.idempotencyKey);
    } catch (error) {
      reject(
        new DocumentClientError(
          error instanceof Error ? error.message : "Could not prepare the upload.",
          { code: "XHR_SETUP_FAILED" },
        ),
      );
      return;
    }

    if (xhr.upload) {
      xhr.upload.onprogress = (event: ProgressEvent) => {
        if (!event.lengthComputable || event.total <= 0) return;
        const percent = Math.min(100, Math.max(0, Math.round((event.loaded / event.total) * 100)));
        options.onProgress?.(percent);
      };
    }

    xhr.onload = () => {
      let parsed: unknown = null;
      try {
        parsed = xhr.responseText ? (JSON.parse(xhr.responseText) as unknown) : null;
      } catch {
        parsed = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        if (!isRecord(parsed)) {
          finish(() =>
            reject(
              new DocumentClientError(
                "The document server returned an unreadable response.",
                { status: xhr.status, code: "INVALID_RESPONSE", retryable: false },
              ),
            ),
          );
          return;
        }
        try {
          const mapped = mapServerDocument(parsed);
          options.onProgress?.(100);
          finish(() => resolve(mapped));
        } catch (error) {
          finish(() =>
            reject(
              error instanceof Error
                ? error
                : new DocumentClientError("Could not read the uploaded file record.", {
                    status: xhr.status,
                    code: "INVALID_RESPONSE",
                  }),
            ),
          );
        }
        return;
      }
      finish(() => reject(parseProblem(xhr.status, xhr.responseText ?? "")));
    };

    xhr.onerror = () => {
      finish(() =>
        reject(
          new DocumentClientError(
            "Could not reach the document server. Check your connection and retry.",
            { status: 0, code: "NETWORK_ERROR", retryable: true },
          ),
        ),
      );
    };

    xhr.ontimeout = () => {
      finish(() =>
        reject(
          new DocumentClientError(
            "The upload timed out before the server responded. Retry to finish safely.",
            { status: 0, code: "TIMEOUT", retryable: true },
          ),
        ),
      );
    };

    xhr.onabort = () => {
      finish(() =>
        reject(
          new DocumentClientError("Upload cancelled.", {
            code: "ABORTED",
            aborted: true,
            retryable: true,
          }),
        ),
      );
    };

    if (options.signal) {
      options.signal.addEventListener("abort", onSignalAbort, { once: true });
    }

    try {
      xhr.send(form);
    } catch (error) {
      finish(() =>
        reject(
          new DocumentClientError(
            error instanceof Error ? error.message : "Could not send the upload.",
            { code: "NETWORK_ERROR", retryable: true },
          ),
        ),
      );
    }
  });
}

export interface DownloadDocumentOptions {
  target?: DocumentServerTarget | null;
  fetchImpl?: typeof fetch;
  signal?: AbortSignal;
  /** Verify the response bytes against `X-Checksum-Sha256` when Web Crypto exists. */
  verifyChecksum?: boolean;
}

export interface DownloadedDocument {
  blob: Blob;
  filename: string;
  checksumSha256: string | null;
  contentType: string | null;
}

function parseDownloadFilename(header: string | null): string | null {
  if (!header) return null;
  const encoded = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(header);
  if (encoded?.[1]) {
    try {
      return decodeURIComponent(encoded[1].trim().replace(/^"|"$/g, ""));
    } catch {
      // Fall through to the plain filename parameter.
    }
  }
  const plain = /filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;]+)/i.exec(header);
  const candidate = (plain?.[1] ?? plain?.[2] ?? "").trim();
  return candidate === "" ? null : candidate;
}

async function sha256Hex(buffer: ArrayBuffer): Promise<string | null> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle || typeof subtle.digest !== "function") return null;
  try {
    const digest = await subtle.digest("SHA-256", buffer);
    return Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
  } catch {
    return null;
  }
}

/** Fetch a stored document as a Blob, rejecting error responses instead of saving them. */
export async function fetchDocumentDownload(
  file: Pick<ResearchFile, "id" | "name">,
  options: DownloadDocumentOptions = {},
): Promise<DownloadedDocument> {
  const target = options.target ?? documentServerTarget();
  if (!target) {
    throw new DocumentClientError(
      "Document storage is not configured for this workspace.",
      { code: "NOT_CONFIGURED" },
    );
  }
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  if (typeof fetchImpl !== "function") {
    throw new DocumentClientError("This browser cannot download files.", {
      code: "FETCH_UNAVAILABLE",
    });
  }
  let response: Response;
  try {
    response = await fetchImpl(
      documentUrl(target, `/${encodeURIComponent(file.id)}/download`),
      {
        method: "GET",
        headers: {
          "X-Workspace-Id": target.workspaceId,
          Accept: "*/*",
        },
        signal: options.signal,
      },
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new DocumentClientError("Download cancelled.", {
        code: "ABORTED",
        aborted: true,
      });
    }
    throw new DocumentClientError(
      "Could not reach the document server to download this file.",
      { code: "NETWORK_ERROR", retryable: true },
    );
  }

  if (!response.ok) {
    let raw = "";
    try {
      raw = await response.text();
    } catch {
      raw = "";
    }
    throw parseProblem(response.status, raw);
  }

  const blob = await response.blob();
  const expected = response.headers.get("X-Checksum-Sha256");
  if (options.verifyChecksum !== false && expected && typeof blob.arrayBuffer === "function") {
    const digest = await sha256Hex(await blob.arrayBuffer());
    if (digest && digest.toLowerCase() !== expected.toLowerCase()) {
      throw new DocumentClientError(
        "The downloaded file failed its SHA-256 checksum verification.",
        { status: 0, code: "CHECKSUM_MISMATCH" },
      );
    }
  }
  return {
    blob,
    filename: parseDownloadFilename(response.headers.get("Content-Disposition")) ?? file.name,
    checksumSha256: expected,
    contentType: response.headers.get("Content-Type"),
  };
}

/** Save a fetched blob through a temporary anchor element. */
export function triggerBrowserDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

/** Fetch and save one stored document in the browser. */
export async function downloadDocumentFromServer(
  file: Pick<ResearchFile, "id" | "name">,
  options: DownloadDocumentOptions = {},
): Promise<DownloadedDocument> {
  const downloaded = await fetchDocumentDownload(file, options);
  triggerBrowserDownload(downloaded.blob, downloaded.filename);
  return downloaded;
}

export interface DeleteDocumentOptions {
  target?: DocumentServerTarget | null;
  fetchImpl?: typeof fetch;
  signal?: AbortSignal;
}

/**
 * Soft-delete one stored document on the server using the generic files route
 * and the row's version as `If-Match`. The server keeps the binary for Trash
 * restore semantics.
 */
export async function deleteServerDocument(
  file: Pick<ResearchFile, "id"> & { version?: number },
  options: DeleteDocumentOptions = {},
): Promise<void> {
  const target = options.target ?? documentServerTarget();
  if (!target) {
    throw new DocumentClientError(
      "Document storage is not configured for this workspace.",
      { code: "NOT_CONFIGURED" },
    );
  }
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  if (typeof fetchImpl !== "function") {
    throw new DocumentClientError("This browser cannot delete stored files.", {
      code: "FETCH_UNAVAILABLE",
    });
  }
  let response: Response;
  try {
    response = await fetchImpl(
      `${target.baseUrl.replace(/\/+$/, "")}${API_V1_PREFIX}/workspaces/${encodeURIComponent(
        target.workspaceId,
      )}/files/${encodeURIComponent(file.id)}`,
      {
        method: "DELETE",
        headers: {
          "X-Workspace-Id": target.workspaceId,
          Accept: "application/json",
          "If-Match": `"${file.version ?? 1}"`,
        },
        signal: options.signal,
      },
    );
  } catch {
    throw new DocumentClientError(
      "Could not reach the document server to delete this file.",
      { code: "NETWORK_ERROR", retryable: true },
    );
  }
  if (!response.ok) {
    let raw = "";
    try {
      raw = await response.text();
    } catch {
      raw = "";
    }
    throw parseProblem(response.status, raw);
  }
}
