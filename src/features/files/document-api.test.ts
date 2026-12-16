import { afterEach, describe, expect, it, vi } from "vitest";
import { sha256 } from "@/lib/checksum";
import {
  DocumentClientError,
  deleteServerDocument,
  documentServerTarget,
  downloadDocumentFromServer,
  fetchDocumentDownload,
  mapServerDocument,
  uploadDocumentToServer,
  type DocumentServerTarget,
  type UploadDocumentFields,
} from "./document-api";

const target: DocumentServerTarget = {
  baseUrl: "http://127.0.0.1:8000",
  workspaceId: "ws_test",
};

const SERVER_FILE_ID = "11111111-1111-4111-8111-111111111111";

class FakeXhr {
  method = "";
  url = "";
  headers: Record<string, string> = {};
  body: unknown = null;
  aborted = false;
  status = 0;
  responseText = "";
  upload: { onprogress: ((event: ProgressEvent) => void) | null } = {
    onprogress: null,
  };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ontimeout: (() => void) | null = null;
  onabort: (() => void) | null = null;

  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }

  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }

  send(body?: unknown) {
    this.body = body ?? null;
  }

  abort() {
    this.aborted = true;
    this.onabort?.();
  }

  emitProgress(loaded: number, total: number) {
    this.upload.onprogress?.({
      lengthComputable: true,
      loaded,
      total,
    } as ProgressEvent);
  }

  respond(status: number, body: unknown) {
    this.status = status;
    this.responseText =
      typeof body === "string" ? body : JSON.stringify(body);
    this.onload?.();
  }

  failNetwork() {
    this.onerror?.();
  }

  timeOut() {
    this.ontimeout?.();
  }
}

function pdfFile(name = "paper.pdf"): File {
  return new File(["%PDF-1.4\nhello"], name, { type: "application/pdf" });
}

function serverRow(overrides: Record<string, unknown> = {}) {
  return {
    id: SERVER_FILE_ID,
    workspaceId: "ws_test",
    name: "paper.pdf",
    kind: "pdf",
    size: 1024,
    folderId: null,
    projectId: null,
    uploadedAt: "2026-12-16T10:00:00.000Z",
    uploadedBy: {
      id: "user_1",
      name: "Ada Lovelace",
      initials: "AL",
      color: "#0f766e",
    },
    starred: false,
    version: 1,
    uploadStatus: "completed",
    contentType: "application/pdf",
    checksumSha256: "a".repeat(64),
    storageProvider: "local",
    hasContent: true,
    ...overrides,
  };
}

interface StartUploadOptions {
  fields?: UploadDocumentFields;
  idempotencyKey?: string;
  signal?: AbortSignal;
  target?: DocumentServerTarget | null;
  file?: File;
}

function startUpload(options: StartUploadOptions = {}) {
  const created: FakeXhr[] = [];
  const progress: number[] = [];
  const promise = uploadDocumentToServer(
    options.file ?? pdfFile(),
    options.fields ?? {},
    {
      target: options.target === undefined ? target : options.target,
      idempotencyKey: options.idempotencyKey ?? "idem-key-1",
      signal: options.signal,
      onProgress: (percent) => progress.push(percent),
      xhrFactory: () => {
        const xhr = new FakeXhr();
        created.push(xhr);
        return xhr as unknown as XMLHttpRequest;
      },
    },
  );
  return {
    promise,
    progress,
    created,
    get xhr(): FakeXhr {
      const last = created[created.length - 1];
      if (!last) throw new Error("Expected an XMLHttpRequest to be created.");
      return last;
    },
  };
}

async function rejection(promise: Promise<unknown>): Promise<DocumentClientError> {
  try {
    await promise;
  } catch (error) {
    return error as DocumentClientError;
  }
  throw new Error("Expected the promise to reject.");
}

function stubSubtle(hexDigest: string) {
  const bytes = new Uint8Array(hexDigest.length / 2);
  for (let index = 0; index < bytes.length; index += 1) {
    bytes[index] = parseInt(hexDigest.slice(index * 2, index * 2 + 2), 16);
  }
  const digest = vi.fn(async () => bytes.buffer.slice(0) as ArrayBuffer);
  vi.stubGlobal("crypto", { subtle: { digest } });
  return digest;
}

function fakeResponse(init: {
  ok?: boolean;
  status?: number;
  body?: string;
  headers?: Record<string, string>;
} = {}): Response {
  const headerMap = new Map(
    Object.entries(init.headers ?? {}).map(([key, value]) => [
      key.toLowerCase(),
      value,
    ]),
  );
  const bodyText = init.body ?? "";
  const bytes = new TextEncoder().encode(bodyText);
  const blobLike = {
    size: bytes.byteLength,
    type: headerMap.get("content-type") ?? "",
    arrayBuffer: async () =>
      bytes.buffer.slice(
        bytes.byteOffset,
        bytes.byteOffset + bytes.byteLength,
      ) as ArrayBuffer,
  };
  return {
    ok: init.ok ?? true,
    status: init.status ?? 200,
    headers: {
      get: (name: string) => headerMap.get(name.toLowerCase()) ?? null,
    },
    text: async () => bodyText,
    blob: async () => blobLike as unknown as Blob,
  } as unknown as Response;
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("document server target", () => {
  it("resolves only when the flag, base URL, and workspace are all configured", () => {
    expect(documentServerTarget({})).toBeNull();
    expect(
      documentServerTarget({
        VITE_SERVER_AUTHORITATIVE: "true",
        VITE_CUTOVER_BASE_URL: "http://127.0.0.1:8000",
      }),
    ).toBeNull();
    expect(
      documentServerTarget({
        VITE_SERVER_AUTHORITATIVE: "true",
        VITE_CUTOVER_WORKSPACE_ID: "ws_test",
      }),
    ).toBeNull();
    expect(
      documentServerTarget({
        VITE_SERVER_AUTHORITATIVE: "false",
        VITE_CUTOVER_BASE_URL: "http://127.0.0.1:8000",
        VITE_CUTOVER_WORKSPACE_ID: "ws_test",
      }),
    ).toBeNull();

    expect(
      documentServerTarget({
        VITE_SERVER_AUTHORITATIVE: "true",
        VITE_CUTOVER_BASE_URL: "http://127.0.0.1:8000/",
        VITE_CUTOVER_WORKSPACE_ID: " ws_test ",
      }),
    ).toEqual({ baseUrl: "http://127.0.0.1:8000", workspaceId: "ws_test" });
  });
});

describe("mapServerDocument", () => {
  it("maps wire fields and never exposes internal storage keys", () => {
    const mapped = mapServerDocument(
      serverRow({
        storageKey: "workspaces/ws_test/secret-object-key",
        storageId: "internal-storage-id",
      }),
    );

    expect(mapped).toMatchObject({
      id: SERVER_FILE_ID,
      workspaceId: "ws_test",
      name: "paper.pdf",
      kind: "pdf",
      size: 1024,
      uploadStatus: "completed",
      contentType: "application/pdf",
      checksumSha256: "a".repeat(64),
      storageProvider: "local",
      hasContent: true,
      version: 1,
    });
    expect(mapped).not.toHaveProperty("storageKey");
    expect(mapped).not.toHaveProperty("storageId");
    expect(JSON.stringify(mapped)).not.toContain("secret-object-key");
  });

  it("maps metadata-only rows without treating them as stored content", () => {
    const mapped = mapServerDocument(
      serverRow({
        uploadStatus: "metadata_only",
        hasContent: false,
        contentType: null,
        checksumSha256: null,
        storageProvider: null,
      }),
    );

    expect(mapped.uploadStatus).toBe("metadata_only");
    expect(mapped.hasContent).toBe(false);
    expect(mapped.contentType).toBeNull();
    expect(mapped.checksumSha256).toBeNull();
  });

  it("rejects a response without an id", () => {
    expect(() => mapServerDocument({ name: "broken.pdf" })).toThrow(
      DocumentClientError,
    );
  });
});

describe("uploadDocumentToServer", () => {
  it("uploads with the workspace, idempotency key, form fields, and progress events", async () => {
    const upload = startUpload({
      file: pdfFile("protocol.pdf"),
      idempotencyKey: "idem-key-abc",
      fields: {
        folderId: "folder_1",
        projectId: "project_1",
        description: "  Study protocol  ",
      },
    });

    const xhr = upload.xhr;
    expect(xhr.method).toBe("POST");
    expect(xhr.url).toBe(
      "http://127.0.0.1:8000/api/v1/workspaces/ws_test/files/upload",
    );
    expect(xhr.headers).toMatchObject({
      Accept: "application/json",
      "X-Workspace-Id": "ws_test",
      "Idempotency-Key": "idem-key-abc",
    });

    const form = xhr.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    const sentFile = form.get("file");
    expect(sentFile).toBeInstanceOf(File);
    expect((sentFile as File).name).toBe("protocol.pdf");
    expect(form.get("folderId")).toBe("folder_1");
    expect(form.get("projectId")).toBe("project_1");
    expect(form.get("description")).toBe("Study protocol");

    xhr.emitProgress(250, 1000);
    expect(upload.progress).toEqual([25]);

    xhr.respond(
      201,
      serverRow({
        name: "protocol.pdf",
        folderId: "folder_1",
        projectId: "project_1",
        storageKey: "workspaces/ws_test/never-exposed",
      }),
    );

    const mapped = await upload.promise;
    expect(upload.progress).toEqual([25, 100]);
    expect(mapped.id).toBe(SERVER_FILE_ID);
    expect(mapped.uploadStatus).toBe("completed");
    expect(mapped.hasContent).toBe(true);
    expect(mapped).not.toHaveProperty("storageKey");
  });

  it.each([
    [
      "invalid type",
      415,
      {
        title: "Unsupported Media Type",
        status: 415,
        detail: "Unsupported file type or content type.",
        errors: [
          {
            field: "file",
            code: "UNSUPPORTED_MEDIA_TYPE",
            message: "Unsupported file type or content type.",
          },
        ],
      },
      "UNSUPPORTED_MEDIA_TYPE",
    ],
    [
      "empty file",
      400,
      {
        title: "Bad Request",
        status: 400,
        detail: "The uploaded file is empty.",
      },
      null,
    ],
    [
      "oversized",
      413,
      {
        title: "Payload Too Large",
        status: 413,
        detail: "File exceeds the 50 MB upload limit.",
      },
      null,
    ],
  ])(
    "reports %s as a non-retryable upload failure",
    async (_label, status, body, fieldCode) => {
      const upload = startUpload();
      upload.xhr.respond(status, body);

      const error = await rejection(upload.promise);
      expect(error).toBeInstanceOf(DocumentClientError);
      expect(error.status).toBe(status);
      expect(error.retryable).toBe(false);
      expect(error.fieldCode).toBe(fieldCode);
      expect(error.message).toBe(body.detail);
      expect(error.isDuplicateChecksum).toBe(false);
    },
  );

  it("surfaces duplicate checksum conflicts with the existing file id", async () => {
    const upload = startUpload();
    upload.xhr.respond(409, {
      title: "Conflict",
      status: 409,
      code: "CONFLICT",
      detail: "A file with identical content already exists in this workspace.",
      existingFileId: "file_existing_123",
      errors: [
        {
          field: "file",
          code: "DUPLICATE_CHECKSUM",
          message: "This file's content already exists in this workspace.",
        },
      ],
    });

    const error = await rejection(upload.promise);
    expect(error.status).toBe(409);
    expect(error.retryable).toBe(false);
    expect(error.fieldCode).toBe("DUPLICATE_CHECKSUM");
    expect(error.existingFileId).toBe("file_existing_123");
    expect(error.isDuplicateChecksum).toBe(true);
    expect(error.message).toBe(
      "This file's content already exists in this workspace.",
    );
  });

  it("treats network and timeout failures as retryable", async () => {
    const network = startUpload();
    network.xhr.failNetwork();
    const networkError = await rejection(network.promise);
    expect(networkError).toMatchObject({
      status: 0,
      code: "NETWORK_ERROR",
      retryable: true,
      aborted: false,
    });

    const timeout = startUpload();
    timeout.xhr.timeOut();
    const timeoutError = await rejection(timeout.promise);
    expect(timeoutError).toMatchObject({
      status: 0,
      code: "TIMEOUT",
      retryable: true,
    });
  });

  it("aborts through the signal and marks the upload retryable", async () => {
    const controller = new AbortController();
    const upload = startUpload({ signal: controller.signal });
    const xhr = upload.xhr;

    controller.abort();

    expect(xhr.aborted).toBe(true);
    const error = await rejection(upload.promise);
    expect(error).toMatchObject({
      code: "ABORTED",
      aborted: true,
      retryable: true,
    });
  });

  it("rejects immediately when the signal is already aborted", async () => {
    const controller = new AbortController();
    controller.abort();
    const upload = startUpload({ signal: controller.signal });

    expect(upload.created).toHaveLength(0);
    const error = await rejection(upload.promise);
    expect(error).toMatchObject({ code: "ABORTED", aborted: true });
  });

  it("rejects an unreadable success body without claiming success", async () => {
    const upload = startUpload();
    upload.xhr.respond(200, "<html>not json</html>");

    const error = await rejection(upload.promise);
    expect(error).toMatchObject({
      status: 200,
      code: "INVALID_RESPONSE",
      retryable: false,
    });
  });

  it("requires an idempotency key and a configured target", async () => {
    const missingKey = startUpload({ idempotencyKey: "   " });
    expect(missingKey.created).toHaveLength(0);
    await expect(missingKey.promise).rejects.toMatchObject({
      code: "MISSING_IDEMPOTENCY_KEY",
    });

    const unconfigured = startUpload({ target: null });
    expect(unconfigured.created).toHaveLength(0);
    await expect(unconfigured.promise).rejects.toMatchObject({
      code: "NOT_CONFIGURED",
    });
  });
});

describe("fetchDocumentDownload", () => {
  it("requests the stored bytes with the workspace header and reads integrity headers", async () => {
    const digestHex = sha256("hello");
    const digest = stubSubtle(digestHex);
    const response = fakeResponse({
      body: "hello",
      headers: {
        "Content-Type": "application/pdf",
        "Content-Disposition": 'attachment; filename="server-name.pdf"',
        "X-Checksum-Sha256": digestHex,
      },
    });
    const fetchImpl = vi.fn(async () => response);

    const result = await fetchDocumentDownload(
      { id: "file/with space", name: "fallback.pdf" },
      { target, fetchImpl: fetchImpl as unknown as typeof fetch },
    );

    expect(fetchImpl).toHaveBeenCalledTimes(1);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe(
      "http://127.0.0.1:8000/api/v1/workspaces/ws_test/files/file%2Fwith%20space/download",
    );
    expect(init.method).toBe("GET");
    expect(init.headers).toMatchObject({
      "X-Workspace-Id": "ws_test",
      Accept: "*/*",
    });
    expect(result.filename).toBe("server-name.pdf");
    expect(result.checksumSha256).toBe(digestHex);
    expect(result.contentType).toBe("application/pdf");
    expect(digest).toHaveBeenCalledWith("SHA-256", expect.anything());
  });

  it("parses encoded and plain Content-Disposition filenames", async () => {
    const fetchWithHeader = (header?: string) =>
      vi.fn(async () =>
        fakeResponse({
          body: "data",
          headers: header ? { "Content-Disposition": header } : {},
        }),
      );

    const encoded = await fetchDocumentDownload(
      { id: "f1", name: "fallback.pdf" },
      {
        target,
        verifyChecksum: false,
        fetchImpl: fetchWithHeader(
          "attachment; filename*=UTF-8''na%C3%AFve%20report.pdf",
        ) as unknown as typeof fetch,
      },
    );
    expect(encoded.filename).toBe("naïve report.pdf");

    const plain = await fetchDocumentDownload(
      { id: "f1", name: "fallback.pdf" },
      {
        target,
        verifyChecksum: false,
        fetchImpl: fetchWithHeader(
          "attachment; filename=plain.txt",
        ) as unknown as typeof fetch,
      },
    );
    expect(plain.filename).toBe("plain.txt");

    const fallback = await fetchDocumentDownload(
      { id: "f1", name: "fallback.pdf" },
      {
        target,
        verifyChecksum: false,
        fetchImpl: fetchWithHeader() as unknown as typeof fetch,
      },
    );
    expect(fallback.filename).toBe("fallback.pdf");
  });

  it("rejects when the downloaded bytes fail checksum verification", async () => {
    const expected = sha256("hello");
    const digest = stubSubtle("0".repeat(64));
    const fetchImpl = vi.fn(async () =>
      fakeResponse({
        body: "hello",
        headers: { "X-Checksum-Sha256": expected },
      }),
    );

    const error = await rejection(
      fetchDocumentDownload(
        { id: "f1", name: "paper.pdf" },
        { target, fetchImpl: fetchImpl as unknown as typeof fetch },
      ),
    );
    expect(digest).toHaveBeenCalled();
    expect(error).toMatchObject({ code: "CHECKSUM_MISMATCH", status: 0 });
  });

  it("can skip browser-side checksum verification when requested", async () => {
    const digest = stubSubtle("0".repeat(64));
    const expected = sha256("hello");
    const fetchImpl = vi.fn(async () =>
      fakeResponse({
        body: "hello",
        headers: { "X-Checksum-Sha256": expected },
      }),
    );

    const result = await fetchDocumentDownload(
      { id: "f1", name: "paper.pdf" },
      {
        target,
        verifyChecksum: false,
        fetchImpl: fetchImpl as unknown as typeof fetch,
      },
    );

    expect(digest).not.toHaveBeenCalled();
    expect(result.checksumSha256).toBe(expected);
  });

  it("rejects server error responses with the parsed problem details", async () => {
    const fetchImpl = vi.fn(async () =>
      fakeResponse({
        ok: false,
        status: 409,
        body: JSON.stringify({
          title: "Conflict",
          status: 409,
          code: "CONFLICT",
          detail: "This file has no stored content.",
        }),
      }),
    );

    const error = await rejection(
      fetchDocumentDownload(
        { id: "f1", name: "paper.pdf" },
        { target, fetchImpl: fetchImpl as unknown as typeof fetch },
      ),
    );
    expect(error.status).toBe(409);
    expect(error.retryable).toBe(false);
    expect(error.message).toBe("This file has no stored content.");
  });

  it("maps network failures and aborts to typed client errors", async () => {
    const failing = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(
      fetchDocumentDownload(
        { id: "f1", name: "paper.pdf" },
        { target, fetchImpl: failing as unknown as typeof fetch },
      ),
    ).rejects.toMatchObject({ code: "NETWORK_ERROR", retryable: true });

    const aborting = vi.fn(async () => {
      throw new DOMException("Aborted", "AbortError");
    });
    await expect(
      fetchDocumentDownload(
        { id: "f1", name: "paper.pdf" },
        { target, fetchImpl: aborting as unknown as typeof fetch },
      ),
    ).rejects.toMatchObject({ code: "ABORTED", aborted: true });
  });

  it("rejects when document storage is not configured", async () => {
    await expect(
      fetchDocumentDownload(
        { id: "f1", name: "paper.pdf" },
        { target: null, fetchImpl: vi.fn() as unknown as typeof fetch },
      ),
    ).rejects.toMatchObject({ code: "NOT_CONFIGURED" });
  });
});

describe("downloadDocumentFromServer", () => {
  it("saves the fetched blob through a temporary anchor", async () => {
    const createObjectURL = vi.fn(() => "blob:test-download");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      writable: true,
      value: createObjectURL,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      writable: true,
      value: revokeObjectURL,
    });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    const fetchImpl = vi.fn(async () =>
      fakeResponse({
        body: "data",
        headers: {
          "Content-Disposition": 'attachment; filename="saved.pdf"',
        },
      }),
    );

    const result = await downloadDocumentFromServer(
      { id: "file_1", name: "fallback.pdf" },
      {
        target,
        verifyChecksum: false,
        fetchImpl: fetchImpl as unknown as typeof fetch,
      },
    );

    expect(result.filename).toBe("saved.pdf");
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(click).toHaveBeenCalledTimes(1);
    await new Promise((resolve) => window.setTimeout(resolve, 5));
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:test-download");
  });
});

describe("deleteServerDocument", () => {
  it("soft-deletes through the files route with the version as If-Match", async () => {
    const fetchImpl = vi.fn(async () => fakeResponse({ status: 204, body: "" }));

    await deleteServerDocument(
      { id: "file_1", version: 3 },
      { target, fetchImpl: fetchImpl as unknown as typeof fetch },
    );

    expect(fetchImpl).toHaveBeenCalledTimes(1);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe(
      "http://127.0.0.1:8000/api/v1/workspaces/ws_test/files/file_1",
    );
    expect(init.method).toBe("DELETE");
    expect(init.headers).toMatchObject({
      "X-Workspace-Id": "ws_test",
      Accept: "application/json",
      "If-Match": '"3"',
    });
  });

  it("defaults If-Match to version 1 when the row has no version", async () => {
    const fetchImpl = vi.fn(async () => fakeResponse({ status: 204, body: "" }));

    await deleteServerDocument(
      { id: "file_1" },
      { target, fetchImpl: fetchImpl as unknown as typeof fetch },
    );

    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.headers).toMatchObject({ "If-Match": '"1"' });
  });

  it("surfaces conflict and network failures as typed errors", async () => {
    const conflict = vi.fn(async () =>
      fakeResponse({
        ok: false,
        status: 412,
        body: JSON.stringify({
          title: "Precondition Failed",
          status: 412,
          detail: "The file was modified by another session.",
        }),
      }),
    );

    const conflictError = await rejection(
      deleteServerDocument(
        { id: "file_1", version: 1 },
        { target, fetchImpl: conflict as unknown as typeof fetch },
      ),
    );
    expect(conflictError.status).toBe(412);
    expect(conflictError.retryable).toBe(false);
    expect(conflictError.message).toBe(
      "The file was modified by another session.",
    );

    const failing = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(
      deleteServerDocument(
        { id: "file_1", version: 1 },
        { target, fetchImpl: failing as unknown as typeof fetch },
      ),
    ).rejects.toMatchObject({ code: "NETWORK_ERROR", retryable: true });
  });

  it("rejects when document storage is not configured", async () => {
    await expect(
      deleteServerDocument(
        { id: "file_1", version: 1 },
        { target: null, fetchImpl: vi.fn() as unknown as typeof fetch },
      ),
    ).rejects.toMatchObject({ code: "NOT_CONFIGURED" });
  });
});
