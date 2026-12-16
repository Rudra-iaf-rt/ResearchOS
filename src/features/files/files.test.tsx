import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { toast } from "sonner";
import { WorkspaceScopeError } from "@/lib/errors";
import { sha256 } from "@/lib/checksum";
import { loadDatabase } from "@/services/mock/storage";
import type { ResearchFile } from "@/types";
import { UploadDialog } from "./components/upload-dialog";
import { FilePreviewSheet } from "./components/file-preview-sheet";
import { filesApi } from "./api";
import { mapServerDocument } from "./document-api";

const BASE_URL = "http://127.0.0.1:8000";
const SERVER_FILE_ID = "11111111-1111-4111-8111-111111111111";
const SERVER_RETRY_ID = "22222222-2222-4222-8222-222222222222";

class FakeUploadXHR {
  static instances: FakeUploadXHR[] = [];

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

  constructor() {
    FakeUploadXHR.instances.push(this);
  }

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
}

function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 0, gcTime: 0 },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={client}>{ui}</QueryClientProvider>,
  );
}

function enableServerMode(workspaceId: string) {
  vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "true");
  vi.stubEnv("VITE_CUTOVER_BASE_URL", BASE_URL);
  vi.stubEnv("VITE_CUTOVER_WORKSPACE_ID", workspaceId);
}

function selectFile(file: File) {
  // Radix dialogs render through a portal on document.body.
  const input = document.querySelector<HTMLInputElement>(
    'input[type="file"]',
  );
  if (!input) throw new Error("Expected the upload dialog file input.");
  Object.defineProperty(input, "files", {
    configurable: true,
    value: [file],
  });
  fireEvent.change(input);
}

function serverRow(overrides: Record<string, unknown> = {}) {
  return {
    id: SERVER_FILE_ID,
    workspaceId: loadDatabase().workspace.id,
    name: "protocol.pdf",
    kind: "pdf",
    size: 17,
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

function pdfFile(name = "protocol.pdf", content = "%PDF-1.4\nhello") {
  return new File([content], name, { type: "application/pdf" });
}

function fakeDownloadResponse(init: {
  ok?: boolean;
  status?: number;
  body?: string;
  headers?: Record<string, string>;
}): Response {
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

function stubBrowserDownload() {
  const createObjectURL = vi.fn(() => "blob:mock-download");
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
  return { createObjectURL, revokeObjectURL, click };
}

const storedFile: ResearchFile = {
  id: "file_stored_1",
  workspaceId: "ws_local_test",
  name: "protocol.pdf",
  kind: "pdf",
  size: 2048,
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
  version: 2,
  uploadStatus: "completed",
  contentType: "application/pdf",
  checksumSha256: "b".repeat(64),
  storageProvider: "local",
  hasContent: true,
};

const metadataOnlyFile: ResearchFile = {
  ...storedFile,
  id: "file_meta_1",
  uploadStatus: "metadata_only",
  contentType: null,
  checksumSha256: null,
  storageProvider: null,
  hasContent: false,
  version: undefined,
};

beforeEach(() => {
  FakeUploadXHR.instances = [];
  vi.stubGlobal("XMLHttpRequest", FakeUploadXHR);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("UploadDialog server-backed uploads", () => {
  it("shows progress, stores a valid PDF, and mirrors it with the server id", async () => {
    const workspaceId = loadDatabase().workspace.id;
    enableServerMode(workspaceId);
    const successToast = vi.spyOn(toast, "success");
    const onOpenChange = vi.fn();
    const file = pdfFile();

    renderWithClient(<UploadDialog open onOpenChange={onOpenChange} />);
    selectFile(file);

    expect(await screen.findByText("protocol.pdf")).toBeInTheDocument();
    expect(screen.getByText("Queued")).toBeInTheDocument();
    expect(screen.getByText(/application\/pdf · PDF/)).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /Upload 1 file/ }),
    );

    await waitFor(() => expect(FakeUploadXHR.instances).toHaveLength(1));
    const xhr = FakeUploadXHR.instances[0];
    expect(xhr.method).toBe("POST");
    expect(xhr.url).toBe(
      `${BASE_URL}/api/v1/workspaces/${workspaceId}/files/upload`,
    );
    expect(xhr.headers).toMatchObject({
      Accept: "application/json",
      "X-Workspace-Id": workspaceId,
    });
    expect(xhr.headers["Idempotency-Key"]).toBeTruthy();
    expect(xhr.body).toBeInstanceOf(FormData);

    expect(await screen.findByText("Uploading")).toBeInTheDocument();
    act(() => xhr.emitProgress(256, 1024));
    expect(await screen.findByText("Uploading 25%")).toBeInTheDocument();
    expect(
      screen.getByRole("progressbar", {
        name: "Upload progress for protocol.pdf",
      }),
    ).toBeInTheDocument();

    act(() => xhr.respond(201, serverRow({ size: file.size })));

    expect(await screen.findByText("Stored")).toBeInTheDocument();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(successToast).toHaveBeenCalledWith(
      "File stored securely",
      expect.any(Object),
    );

    const mirrored = loadDatabase().files.find(
      (item) => item.id === SERVER_FILE_ID,
    );
    expect(mirrored).toMatchObject({
      id: SERVER_FILE_ID,
      name: "protocol.pdf",
      uploadStatus: "completed",
      hasContent: true,
      contentType: "application/pdf",
      checksumSha256: "a".repeat(64),
      storageProvider: "local",
      version: 1,
    });
  });

  it("retries a failed upload with the same Idempotency-Key and mirrors only once", async () => {
    const workspaceId = loadDatabase().workspace.id;
    enableServerMode(workspaceId);
    const errorToast = vi.spyOn(toast, "error");
    const onOpenChange = vi.fn();

    renderWithClient(<UploadDialog open onOpenChange={onOpenChange} />);
    selectFile(pdfFile("retry-paper.pdf"));

    fireEvent.click(
      screen.getByRole("button", { name: /Upload 1 file/ }),
    );
    await waitFor(() => expect(FakeUploadXHR.instances).toHaveLength(1));
    const first = FakeUploadXHR.instances[0];
    const key = first.headers["Idempotency-Key"];
    expect(key).toBeTruthy();

    act(() => first.failNetwork());

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent(
      "Could not reach the document server. Check your connection and retry.",
    );
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(errorToast).toHaveBeenCalledWith(
      "1 file failed to upload",
      expect.any(Object),
    );
    expect(screen.getByRole("button", { name: /^Retry$/i })).toBeInTheDocument();

    // A failed upload must never leave a metadata row behind.
    expect(
      loadDatabase().files.some((item) => item.name === "retry-paper.pdf"),
    ).toBe(false);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);

    fireEvent.click(
      screen.getByRole("button", { name: /Retry failed \(1\)/ }),
    );
    await waitFor(() => expect(FakeUploadXHR.instances).toHaveLength(2));
    const second = FakeUploadXHR.instances[1];
    expect(second.headers["Idempotency-Key"]).toBe(key);

    act(() =>
      second.respond(
        201,
        serverRow({ id: SERVER_RETRY_ID, name: "retry-paper.pdf" }),
      ),
    );

    expect(await screen.findByText("Stored")).toBeInTheDocument();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));

    const db = loadDatabase();
    expect(
      db.files.filter((item) => item.id === SERVER_RETRY_ID),
    ).toHaveLength(1);
    expect(
      db.activity.filter((event) => event.target === "retry-paper.pdf"),
    ).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: /Retry failed/ }),
    ).not.toBeInTheDocument();
  });

  it("shows a duplicate checksum conflict with a link to the existing file and no retry", async () => {
    const workspaceId = loadDatabase().workspace.id;
    enableServerMode(workspaceId);

    renderWithClient(<UploadDialog open onOpenChange={vi.fn()} />);
    selectFile(pdfFile("duplicate-paper.pdf"));

    fireEvent.click(
      screen.getByRole("button", { name: /Upload 1 file/ }),
    );
    await waitFor(() => expect(FakeUploadXHR.instances).toHaveLength(1));
    const xhr = FakeUploadXHR.instances[0];

    act(() =>
      xhr.respond(409, {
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
      }),
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This file's content already exists in this workspace.",
    );
    const link = screen.getByRole("link", { name: "View existing file" });
    expect(link).toHaveAttribute(
      "href",
      "/app/files?file=file_existing_123",
    );
    expect(
      screen.queryByRole("button", { name: /^Retry$/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Retry failed/ }),
    ).not.toBeInTheDocument();
    expect(
      loadDatabase().files.some(
        (item) => item.name === "duplicate-paper.pdf",
      ),
    ).toBe(false);
  });

  it.each([
    [
      "invalid type",
      415,
      {
        title: "Unsupported Media Type",
        status: 415,
        detail: "Only PDF, DOCX, TXT, CSV, and JSON files are supported.",
        errors: [
          {
            field: "file",
            code: "UNSUPPORTED_MEDIA_TYPE",
            message: "Only PDF, DOCX, TXT, CSV, and JSON files are supported.",
          },
        ],
      },
      "Only PDF, DOCX, TXT, CSV, and JSON files are supported.",
    ],
    [
      "oversized upload",
      413,
      {
        title: "Payload Too Large",
        status: 413,
        detail: "File exceeds the 50 MB upload limit.",
      },
      "File exceeds the 50 MB upload limit.",
    ],
    [
      "empty upload",
      400,
      {
        title: "Bad Request",
        status: 400,
        detail: "The uploaded file is empty.",
      },
      "The uploaded file is empty.",
    ],
  ])(
    "shows the %s error without offering a retry",
    async (_label, status, body, message) => {
      const workspaceId = loadDatabase().workspace.id;
      enableServerMode(workspaceId);

      renderWithClient(<UploadDialog open onOpenChange={vi.fn()} />);
      selectFile(pdfFile());
      fireEvent.click(
        screen.getByRole("button", { name: /Upload 1 file/ }),
      );
      await waitFor(() =>
        expect(FakeUploadXHR.instances).toHaveLength(1),
      );

      act(() => FakeUploadXHR.instances[0].respond(status, body));

      expect(await screen.findByRole("alert")).toHaveTextContent(message);
      expect(screen.getByText("Failed")).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /^Retry$/i }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /Retry failed/ }),
      ).not.toBeInTheDocument();
      expect(
        loadDatabase().files.some((item) => item.name === "protocol.pdf"),
      ).toBe(false);
    },
  );

  it("cancels an in-flight upload and retries it safely with the same key", async () => {
    const workspaceId = loadDatabase().workspace.id;
    enableServerMode(workspaceId);

    renderWithClient(<UploadDialog open onOpenChange={vi.fn()} />);
    selectFile(pdfFile("cancel-paper.pdf"));
    fireEvent.click(
      screen.getByRole("button", { name: /Upload 1 file/ }),
    );
    await waitFor(() => expect(FakeUploadXHR.instances).toHaveLength(1));
    const first = FakeUploadXHR.instances[0];
    const key = first.headers["Idempotency-Key"];

    fireEvent.click(
      screen.getByRole("button", { name: "Cancel upload" }),
    );

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent("Upload cancelled.");
    expect(first.aborted).toBe(true);
    expect(
      loadDatabase().files.some((item) => item.name === "cancel-paper.pdf"),
    ).toBe(false);

    fireEvent.click(
      screen.getByRole("button", { name: /Retry failed \(1\)/ }),
    );
    await waitFor(() => expect(FakeUploadXHR.instances).toHaveLength(2));
    const second = FakeUploadXHR.instances[1];
    expect(second.headers["Idempotency-Key"]).toBe(key);

    act(() =>
      second.respond(201, serverRow({ id: SERVER_RETRY_ID, name: "cancel-paper.pdf" })),
    );
    expect(await screen.findByText("Stored")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        loadDatabase().files.filter((item) => item.id === SERVER_RETRY_ID),
      ).toHaveLength(1),
    );
  });
});

describe("UploadDialog local demo mode", () => {
  it("creates metadata-only records without any network request", async () => {
    vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "");
    const onOpenChange = vi.fn();

    renderWithClient(<UploadDialog open onOpenChange={onOpenChange} />);
    selectFile(
      new File(["field,value\n1,2"], "notes.csv", { type: "text/csv" }),
    );

    fireEvent.click(
      screen.getByRole("button", { name: /Add 1 file/ }),
    );

    expect(await screen.findByText("Metadata only")).toBeInTheDocument();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(FakeUploadXHR.instances).toHaveLength(0);

    const db = loadDatabase();
    const created = db.files.find((item) => item.name === "notes.csv");
    expect(created).toMatchObject({
      name: "notes.csv",
      workspaceId: db.workspace.id,
      uploadStatus: "metadata_only",
      hasContent: false,
      contentType: null,
      checksumSha256: null,
      storageProvider: null,
      folderId: null,
      projectId: null,
    });
  });
});

describe("filesApi server mirroring", () => {
  it("is idempotent when the same server response is mirrored twice", async () => {
    const workspaceId = loadDatabase().workspace.id;
    const serverFile = mapServerDocument(
      serverRow({
        id: "srv-mirror-1",
        workspaceId,
        name: "mirror-me.pdf",
      }),
    );

    const first = await filesApi.mirrorServerFile(serverFile);
    const second = await filesApi.mirrorServerFile(serverFile);

    expect(second.id).toBe(first.id);
    const db = loadDatabase();
    expect(
      db.files.filter((item) => item.id === "srv-mirror-1"),
    ).toHaveLength(1);
    expect(
      db.activity.filter((event) => event.target === "mirror-me.pdf"),
    ).toHaveLength(1);
  });

  it("rejects a server row from another workspace without writing it", async () => {
    const serverFile = mapServerDocument(
      serverRow({
        id: "srv-other-workspace",
        workspaceId: "ws_someone_else",
        name: "foreign.pdf",
      }),
    );

    await expect(
      filesApi.mirrorServerFile(serverFile),
    ).rejects.toBeInstanceOf(WorkspaceScopeError);
    expect(
      loadDatabase().files.some(
        (item) => item.id === "srv-other-workspace",
      ),
    ).toBe(false);
  });
});

describe("FilePreviewSheet", () => {
  it("shows stored document details and downloads the original binary", async () => {
    const workspaceId = loadDatabase().workspace.id;
    enableServerMode(workspaceId);
    const { createObjectURL, click } = stubBrowserDownload();
    vi.spyOn(toast, "success");
    const digest = sha256("hello");
    const fetchMock = vi.fn(async () =>
      fakeDownloadResponse({
        body: "hello",
        headers: {
          "Content-Type": "application/pdf",
          "Content-Disposition": 'attachment; filename="protocol-original.pdf"',
          "X-Checksum-Sha256": digest,
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderWithClient(
      <FilePreviewSheet
        file={storedFile}
        open
        onOpenChange={vi.fn()}
        projectTitle="Cardio study"
        folderName="Protocols"
        onRename={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Stored")).toBeInTheDocument();
    expect(within(dialog).getByText("Stored (completed)")).toBeInTheDocument();
    expect(within(dialog).getByText("application/pdf")).toBeInTheDocument();
    expect(within(dialog).getByText("b".repeat(64))).toBeInTheDocument();
    expect(within(dialog).getAllByText("local").length).toBeGreaterThan(0);
    expect(within(dialog).getByText(/Not started/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(/text extraction and indexing/),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Cardio study")).toBeInTheDocument();
    expect(within(dialog).getByText("Protocols")).toBeInTheDocument();

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^Download$/ }),
    );

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe(
      `${BASE_URL}/api/v1/workspaces/${workspaceId}/files/file_stored_1/download`,
    );
    expect(init.method).toBe("GET");
    expect(init.headers).toMatchObject({ "X-Workspace-Id": workspaceId });
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Download started",
        expect.objectContaining({
          description: expect.stringContaining("protocol-original.pdf"),
        }),
      ),
    );
  });

  it("reports a download failure without saving a partial file", async () => {
    const workspaceId = loadDatabase().workspace.id;
    enableServerMode(workspaceId);
    stubBrowserDownload();
    const errorToast = vi.spyOn(toast, "error");
    const fetchMock = vi.fn(async () =>
      fakeDownloadResponse({
        ok: false,
        status: 409,
        body: JSON.stringify({
          title: "Conflict",
          status: 409,
          detail: "This file has no stored content.",
        }),
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderWithClient(
      <FilePreviewSheet
        file={storedFile}
        open
        onOpenChange={vi.fn()}
        onRename={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: /^Download$/ }),
    );

    await waitFor(() =>
      expect(errorToast).toHaveBeenCalledWith(
        "Could not download the file",
        expect.objectContaining({
          description: "This file has no stored content.",
        }),
      ),
    );
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });

  it("shows metadata-only state and never fetches a binary", async () => {
    vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "");
    stubBrowserDownload();
    const infoToast = vi.spyOn(toast, "info");
    const fetchMock = vi.fn(async () =>
      fakeDownloadResponse({ body: "should not be requested" }),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderWithClient(
      <FilePreviewSheet
        file={metadataOnlyFile}
        open
        onOpenChange={vi.fn()}
        onRename={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText("Metadata only (not stored)"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Not recorded")).toBeInTheDocument();
    expect(within(dialog).getByText("Not available")).toBeInTheDocument();
    expect(within(dialog).getByText("Local metadata only")).toBeInTheDocument();
    expect(
      within(dialog).getByText(/No document binary is attached/),
    ).toBeInTheDocument();

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^Download$/ }),
    );

    expect(infoToast).toHaveBeenCalledWith(
      "Metadata only",
      expect.any(Object),
    );
    expect(fetchMock).not.toHaveBeenCalled();
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });
});
