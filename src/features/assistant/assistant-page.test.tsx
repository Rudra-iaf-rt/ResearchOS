import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { AssistantPage } from "./assistant-page";

const BASE_URL = "http://127.0.0.1:8000";
const WORKSPACE = "ws-test";
const ASSISTANT = `${BASE_URL}/api/v1/workspaces/${WORKSPACE}/assistant`;

interface ProviderRow {
  provider: string;
  mode: string;
  generative: boolean;
  model: string | null;
  configured: boolean;
  streaming: boolean;
  cancellation: boolean;
  externalDisclosureAllowed: boolean;
  fallbackToLocal: boolean;
  fallbackAvailable: boolean;
  fallbackActive: boolean;
  error: string | null;
}

interface ConversationRow {
  id: string;
  title: string;
  scope: "workspace" | "document" | "selected";
  documents: string[];
  archived: boolean;
}

interface DocumentRow {
  id: string;
  title: string;
}

interface MessageRow {
  id: string;
  role: string;
  content: string;
  status: string;
  provider?: string | null;
  responseMode?: string | null;
  citations?: Array<Record<string, unknown>>;
  conflicts?: Array<Record<string, unknown>>;
  unsupportedClaims?: Array<Record<string, unknown>>;
  details?: Record<string, unknown>;
}

interface SavedRow {
  id: string;
  answerId: string;
  title: string;
  notes: string;
  tags: string[];
  projectId: string | null;
  archived: boolean;
  createdAt?: string;
}

interface ProjectRow {
  id: string;
  title?: string;
  name?: string;
}

interface RequestRecord {
  method: string;
  url: string;
  headers: Headers;
  body: unknown;
}

interface State {
  conversations: ConversationRow[];
  documents: DocumentRow[];
  history: Record<string, MessageRow[]>;
  saved: SavedRow[];
  projects: ProjectRow[];
  provider: ProviderRow;
  requests: RequestRecord[];
  streamKeys: (string | null)[];
}

interface StateOptions {
  conversations?: ConversationRow[];
  documents?: DocumentRow[];
  history?: Record<string, MessageRow[]>;
  saved?: SavedRow[];
  projects?: ProjectRow[];
  provider?: Partial<ProviderRow>;
}

interface MockResponse {
  ok: boolean;
  status: number;
  json(): Promise<unknown>;
  blob(): Promise<Blob>;
  body?: unknown;
}

const DEFAULT_PROVIDER: ProviderRow = {
  provider: "local-extractive",
  mode: "extractive",
  generative: false,
  model: null,
  configured: true,
  streaming: true,
  cancellation: true,
  externalDisclosureAllowed: false,
  fallbackToLocal: false,
  fallbackAvailable: false,
  fallbackActive: false,
  error: null,
};

function createState(options: StateOptions = {}): State {
  return {
    conversations: options.conversations ?? [],
    documents: options.documents ?? [],
    history: options.history ?? {},
    saved: options.saved ?? [],
    projects: options.projects ?? [],
    provider: { ...DEFAULT_PROVIDER, ...options.provider },
    requests: [],
    streamKeys: [],
  };
}

function jsonResponse(body: unknown, status = 200): MockResponse {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    blob: async () => new Blob([JSON.stringify(body)], { type: "application/json" }),
  };
}

function emptyResponse(status = 204): MockResponse {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => ({}),
    blob: async () => new Blob([]),
  };
}

interface StreamSource {
  stream: {
    getReader(): {
      read: () => Promise<ReadableStreamReadResult<Uint8Array>>;
      cancel: () => Promise<void>;
      releaseLock: () => void;
    };
  };
  push(text: string): void;
  end(): void;
}

function createStream(): StreamSource {
  const encoder = new TextEncoder();
  const queue: Uint8Array[] = [];
  let closed = false;
  let waiting: {
    resolve: (value: ReadableStreamReadResult<Uint8Array>) => void;
  } | null = null;
  const flush = () => {
    if (!waiting) return;
    if (queue.length > 0) {
      const value = queue.shift()!;
      const pending = waiting;
      waiting = null;
      pending.resolve({ value, done: false });
    } else if (closed) {
      const pending = waiting;
      waiting = null;
      pending.resolve({ value: undefined, done: true });
    }
  };
  return {
    stream: {
      getReader: () => ({
        read: () =>
          new Promise<ReadableStreamReadResult<Uint8Array>>((resolve) => {
            waiting = { resolve };
            flush();
          }),
        cancel: async () => {
          closed = true;
          flush();
        },
        releaseLock: () => undefined,
      }),
    },
    push(text: string) {
      queue.push(encoder.encode(text));
      flush();
    },
    end() {
      closed = true;
      flush();
    },
  };
}

function sse(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function streamResponse(source: StreamSource): MockResponse {
  return {
    ok: true,
    status: 200,
    body: source.stream,
    json: async () => ({}),
    blob: async () => new Blob([]),
  };
}

type CustomHandler = (
  url: string,
  init: RequestInit | undefined,
  method: string,
  headers: Headers,
  body: unknown,
) => Promise<MockResponse | undefined> | MockResponse | undefined;

function createFetch(state: State, custom?: CustomHandler) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<MockResponse> => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const headers = new Headers(init?.headers);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    state.requests.push({ method, url, headers, body });
    if (custom) {
      const handled = await custom(url, init, method, headers, body);
      if (handled) return handled;
    }
    const path = new URL(url).pathname;
    if (method === "GET" && url === `${ASSISTANT}/provider`) {
      return jsonResponse(state.provider);
    }
    if (method === "GET" && url.startsWith(`${ASSISTANT}/conversations?`)) {
      const archived = new URL(url).searchParams.get("archived") === "true";
      return jsonResponse(
        state.conversations.filter((item) => (archived ? item.archived : !item.archived)),
      );
    }
    if (method === "GET" && url.startsWith(`${ASSISTANT}/documents?`)) {
      return jsonResponse(state.documents);
    }
    const historyMatch = new RegExp(
      `^${ASSISTANT.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/conversations/([^/]+)/messages$`,
    ).exec(url);
    if (method === "GET" && historyMatch) {
      return jsonResponse(state.history[historyMatch[1]] ?? []);
    }
    if (method === "GET" && url.startsWith(`${ASSISTANT}/saved-answers?`)) {
      const archived = new URL(url).searchParams.get("archived") === "true";
      return jsonResponse(state.saved.filter((item) => (archived ? item.archived : !item.archived)));
    }
    if (method === "GET" && path === `/api/v1/workspaces/${WORKSPACE}/projects`) {
      return jsonResponse({ items: state.projects });
    }
    throw new Error(`Unhandled mock request: ${method} ${url}`);
  });
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/app/assistant"]}>
        <AssistantPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const originalCreateObjectURL = URL.createObjectURL;
const originalRevokeObjectURL = URL.revokeObjectURL;

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  if (originalCreateObjectURL) {
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      writable: true,
      value: originalCreateObjectURL,
    });
  } else {
    delete (URL as unknown as Record<string, unknown>).createObjectURL;
  }
  if (originalRevokeObjectURL) {
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      writable: true,
      value: originalRevokeObjectURL,
    });
  } else {
    delete (URL as unknown as Record<string, unknown>).revokeObjectURL;
  }
});

function enableServerMode() {
  vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "true");
  vi.stubEnv("VITE_CUTOVER_BASE_URL", BASE_URL);
  vi.stubEnv("VITE_CUTOVER_WORKSPACE_ID", WORKSPACE);
}

describe("AssistantPage", () => {
  it("shows provider status, marks streamed output unverified, and cancels server-side", async () => {
    enableServerMode();
    const stream = createStream();
    const state = createState({
      conversations: [
        { id: "conv-1", title: "Cardio", scope: "workspace", documents: [], archived: false },
      ],
      provider: {
        provider: "openai-compatible",
        mode: "generative",
        generative: true,
        model: "gpt-test",
        streaming: true,
        cancellation: true,
        externalDisclosureAllowed: true,
        fallbackAvailable: true,
      },
    });
    const fetchMock = createFetch(state, (url, _init, method, headers) => {
      if (method === "POST" && url === `${ASSISTANT}/conversations/conv-1/messages/stream`) {
        state.streamKeys.push(headers.get("Idempotency-Key"));
        stream.push(
          sse("accepted", {
            requestId: "req-1",
            conversationId: "conv-1",
            provider: "openai-compatible",
            mode: "generative",
            streaming: true,
            verificationPending: true,
          }),
        );
        stream.push(sse("status", { requestId: "req-1", phase: "generating" }));
        stream.push(
          sse("delta", { requestId: "req-1", text: "Unverified partial claim", unverified: true }),
        );
        return streamResponse(stream);
      }
      if (
        method === "POST" &&
        url === `${ASSISTANT}/conversations/conv-1/messages/req-1/cancel`
      ) {
        state.history["conv-1"] = [
          { id: "m-1", role: "user", content: "What did the trial find?", status: "completed" },
          {
            id: "m-2",
            role: "assistant",
            content: "Generation cancelled.",
            status: "cancelled",
            citations: [],
            details: { cancelled: true },
          },
        ];
        stream.push(
          sse("cancelled", {
            requestId: "req-1",
            conversationId: "conv-1",
            status: "cancelled",
            messageId: "m-2",
            message: state.history["conv-1"][1],
          }),
        );
        stream.end();
        return jsonResponse({
          state: "cancelled",
          requestId: "req-1",
          messageId: "m-2",
          status: "cancelled",
          message: state.history["conv-1"][1],
        });
      }
      return undefined;
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    const providerRegion = await screen.findByRole("region", {
      name: "Assistant provider status",
    });
    expect(await within(providerRegion).findByText("Generative")).toBeInTheDocument();
    expect(within(providerRegion).getByText("openai-compatible")).toBeInTheDocument();
    expect(within(providerRegion).getByText("Model: gpt-test")).toBeInTheDocument();
    expect(within(providerRegion).getByText("Streaming")).toBeInTheDocument();
    expect(within(providerRegion).getByText("Server cancellation")).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Cardio" }));
    const question = await screen.findByLabelText("Question");
    fireEvent.change(question, { target: { value: "What did the trial find?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    const draft = await screen.findByLabelText("Unverified assistant draft");
    expect(within(draft).getByText("Unverified draft")).toBeInTheDocument();
    expect(within(draft).getByText("Unverified partial claim")).toBeInTheDocument();
    expect(within(draft).getByText("Generating an answer...")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Cancel generation" }));
    await screen.findByText("Generation cancelled. No partial answer was saved.");
    expect(state.streamKeys[0]).toBeTruthy();
    expect(
      state.requests.some(
        (request) =>
          request.method === "POST" &&
          request.url === `${ASSISTANT}/conversations/conv-1/messages/req-1/cancel`,
      ),
    ).toBe(true);
    expect(screen.queryByLabelText("Unverified assistant draft")).not.toBeInTheDocument();
    expect(await screen.findByText("Generation cancelled.")).toBeInTheDocument();
  });

  it("shows verified citations, both sides of a conflict, unsupported claims, source focus/Escape, and saves", async () => {
    enableServerMode();
    const assistantMessage: MessageRow = {
      id: "m-2",
      role: "assistant",
      content: "The quartz calibration ran at 7 megahertz [1].",
      status: "completed",
      provider: "openai-compatible",
      responseMode: "generative",
      details: { verified: true, model: "gpt-test" },
      citations: [
        {
          id: "c-1",
          documentId: "doc-1",
          title: "Quartz study.pdf",
          page: 3,
          section: "Results",
          quote: "ran at 7 megahertz",
        },
      ],
      conflicts: [
        {
          classification: "contradiction",
          summary: "Sources disagree on frequency.",
          explanation: "One source reports 7 megahertz; another reports 12 megahertz.",
          resolved: false,
          resolution: null,
          sides: [
            {
              passageId: "p-1",
              documentId: "doc-1",
              title: "Quartz study",
              page: 3,
              section: "Results",
              excerpt: "ran at 7 megahertz",
              ref: null,
            },
            {
              passageId: "p-2",
              documentId: "doc-2",
              title: "Quartz follow-up",
              page: 5,
              section: "Discussion",
              excerpt: "ran at 12 megahertz",
              ref: null,
            },
          ],
        },
      ],
      unsupportedClaims: [
        {
          text: "9000 celsius",
          kind: "numeric",
          reason: "not_supported_by_cited_sources",
        },
      ],
    };
    const stream = createStream();
    const state = createState({
      conversations: [
        { id: "conv-1", title: "Cardio", scope: "workspace", documents: [], archived: false },
      ],
    });
    const fetchMock = createFetch(state, (url, _init, method, headers, body) => {
      if (method === "POST" && url === `${ASSISTANT}/conversations/conv-1/messages/stream`) {
        state.streamKeys.push(headers.get("Idempotency-Key"));
        state.history["conv-1"] = [
          { id: "m-1", role: "user", content: "What did the trial find?", status: "completed" },
          assistantMessage,
        ];
        stream.push(
          sse("accepted", {
            requestId: "req-2",
            conversationId: "conv-1",
            provider: "openai-compatible",
            mode: "generative",
            streaming: true,
            verificationPending: true,
          }),
        );
        stream.push(sse("delta", { requestId: "req-2", text: "Draft answer", unverified: true }));
        stream.push(
          sse("completed", {
            requestId: "req-2",
            conversationId: "conv-1",
            messageId: "m-2",
            status: "completed",
            content: assistantMessage.content,
            provider: "openai-compatible",
            responseMode: "generative",
            citations: assistantMessage.citations,
            conflicts: assistantMessage.conflicts,
            unsupportedClaims: assistantMessage.unsupportedClaims,
            details: assistantMessage.details,
          }),
        );
        stream.end();
        return streamResponse(stream);
      }
      if (method === "POST" && url === `${ASSISTANT}/saved-answers`) {
        const payload = body as { answer_id: string; title: string };
        const saved: SavedRow = {
          id: "saved-1",
          answerId: payload.answer_id,
          title: payload.title,
          notes: "",
          tags: [],
          projectId: null,
          archived: false,
        };
        state.saved.push(saved);
        return jsonResponse(saved);
      }
      return undefined;
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cardio" }));
    fireEvent.change(await screen.findByLabelText("Question"), {
      target: { value: "What did the trial find?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(
      await screen.findByText("The quartz calibration ran at 7 megahertz [1]."),
    ).toBeInTheDocument();
    expect(screen.getByText("Model: gpt-test")).toBeInTheDocument();

    const conflictRegion = screen.getByRole("region", { name: "Conflicting evidence" });
    expect(within(conflictRegion).getByText("Direct contradiction")).toBeInTheDocument();
    expect(within(conflictRegion).getByText("Sources disagree on frequency.")).toBeInTheDocument();
    expect(within(conflictRegion).getByText("ran at 7 megahertz")).toBeInTheDocument();
    expect(within(conflictRegion).getByText("ran at 12 megahertz")).toBeInTheDocument();
    expect(within(conflictRegion).getByText(/No resolution was inferred/)).toBeInTheDocument();
    expect(
      within(conflictRegion).getByRole("button", { name: "Inspect side 1 source evidence" }),
    ).toBeInTheDocument();
    expect(
      within(conflictRegion).getByRole("button", { name: "Inspect side 2 source evidence" }),
    ).toBeInTheDocument();

    const excluded = screen.getByRole("region", { name: "Excluded unsupported claims" });
    expect(within(excluded).getByText("9000 celsius")).toBeInTheDocument();
    expect(within(excluded).getByText("Not supported by the cited sources.")).toBeInTheDocument();

    fireEvent.click(
      within(conflictRegion).getByRole("button", { name: "Inspect side 2 source evidence" }),
    );
    await screen.findByRole("heading", { name: "Quartz follow-up - page 5" });
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(
        screen.queryByRole("region", { name: "Source evidence" }),
      ).not.toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "[1] Quartz study.pdf, page 3" }));
    const sourceRegion = await screen.findByRole("region", { name: "Source evidence" });
    await waitFor(() => expect(sourceRegion).toHaveFocus());
    expect(
      within(sourceRegion).getByRole("heading", { name: "Quartz study.pdf - page 3" }),
    ).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(
        screen.queryByRole("region", { name: "Source evidence" }),
      ).not.toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Save answer" }));
    const savedButton = await screen.findByRole("button", { name: "Saved" });
    expect(savedButton).toBeDisabled();
    const saveRequest = state.requests.find(
      (request) => request.method === "POST" && request.url === `${ASSISTANT}/saved-answers`,
    );
    expect(saveRequest?.body).toMatchObject({ answer_id: "m-2", title: "Cardio" });
  });

  it("shows fallback status, reports an error, and retries with the same Idempotency-Key", async () => {
    enableServerMode();
    const state = createState({
      conversations: [
        { id: "conv-1", title: "Cardio", scope: "workspace", documents: [], archived: false },
      ],
    });
    let firstStream: StreamSource | null = null;
    let calls = 0;
    const fetchMock = createFetch(state, (url, _init, method, headers) => {
      if (method === "POST" && url === `${ASSISTANT}/conversations/conv-1/messages/stream`) {
        calls += 1;
        state.streamKeys.push(headers.get("Idempotency-Key"));
        if (calls === 1) {
          firstStream = createStream();
          firstStream.push(
            sse("accepted", {
              requestId: "req-fallback",
              conversationId: "conv-1",
              provider: "openai-compatible",
              mode: "generative",
              streaming: true,
              verificationPending: true,
            }),
          );
          firstStream.push(
            sse("status", {
              requestId: "req-fallback",
              phase: "fallback",
              provider: "local-extractive",
              fallbackUsed: true,
            }),
          );
          return streamResponse(firstStream);
        }
        const stream = createStream();
        state.history["conv-1"] = [
          { id: "m-1", role: "user", content: "What did the trial find?", status: "completed" },
          {
            id: "m-2",
            role: "assistant",
            content: "Recovered verified answer [1].",
            status: "completed",
            citations: [],
            details: { verified: true },
          },
        ];
        stream.push(
          sse("accepted", {
            requestId: "req-retry",
            conversationId: "conv-1",
            provider: "openai-compatible",
            streaming: true,
            verificationPending: true,
          }),
        );
        stream.push(
          sse("completed", {
            requestId: "req-retry",
            conversationId: "conv-1",
            messageId: "m-2",
            status: "completed",
            content: "Recovered verified answer [1].",
            citations: [],
            details: { verified: true },
          }),
        );
        stream.end();
        return streamResponse(stream);
      }
      return undefined;
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cardio" }));
    fireEvent.change(await screen.findByLabelText("Question"), {
      target: { value: "What did the trial find?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    const draft = await screen.findByLabelText("Unverified assistant draft");
    await waitFor(() =>
      expect(
        within(draft).getByText(
          "Configured provider unavailable; using the local extractive fallback...",
        ),
      ).toBeInTheDocument(),
    );
    expect(within(draft).getByText("Local fallback")).toBeInTheDocument();
    expect(within(draft).getByText("local-extractive")).toBeInTheDocument();

    act(() => {
      firstStream!.push(
        sse("error", {
          code: "PROVIDER_UNAVAILABLE",
          detail: "Provider unavailable",
          requestId: "req-fallback",
          retryable: true,
        }),
      );
      firstStream!.end();
    });

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Provider unavailable");
    expect(state.streamKeys).toHaveLength(1);
    const firstKey = state.streamKeys[0];
    expect(firstKey).toBeTruthy();

    fireEvent.click(await screen.findByRole("button", { name: "Retry question" }));
    await screen.findByText("Answer verified and saved.");
    await screen.findByText("Recovered verified answer [1].");
    expect(state.streamKeys).toHaveLength(2);
    expect(state.streamKeys[1]).toBe(firstKey);
    expect(screen.queryByRole("button", { name: "Retry question" })).not.toBeInTheDocument();
  });

  it("renders clarification, insufficient evidence, source-unavailable, and cancelled states", async () => {
    enableServerMode();
    const state = createState({
      conversations: [
        { id: "conv-1", title: "Cardio", scope: "workspace", documents: [], archived: false },
      ],
      history: {
        "conv-1": [
          { id: "m-1", role: "user", content: "Which cohort?", status: "completed" },
          {
            id: "m-2",
            role: "assistant",
            content: "Please clarify which cohort you mean.",
            status: "clarification_required",
            responseMode: "clarification",
            citations: [],
            details: { clarification: true },
          },
          {
            id: "m-3",
            role: "assistant",
            content: "The selected sources did not provide enough matching evidence.",
            status: "insufficient_evidence",
            citations: [],
            details: { insufficientEvidence: true },
          },
          {
            id: "m-4",
            role: "assistant",
            content: "The original evidence is no longer accessible.",
            status: "source_unavailable",
            citations: [],
            details: {},
          },
          {
            id: "m-5",
            role: "assistant",
            content: "Generation cancelled.",
            status: "cancelled",
            citations: [],
            details: { cancelled: true },
          },
        ],
      },
    });
    vi.stubGlobal("fetch", createFetch(state));
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cardio" }));

    expect(
      await screen.findByText("Clarification needed before ResearchOS can answer."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Insufficient evidence in the selected sources."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Source unavailable - the original evidence is no longer accessible. No citations are shown.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Generation cancelled. No partial answer was saved as verified."),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Cancelled").length).toBeGreaterThan(0);
  });

  it("edits, links a research topic, archives, soft-deletes, restores, retention-gates permanent delete, and exports a saved answer", async () => {
    enableServerMode();
    const createObjectURL = vi.fn((_blob: Blob) => "blob:mock-export");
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
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);

    const state = createState({
      saved: [
        {
          id: "saved-1",
          answerId: "m-2",
          title: "Findings summary",
          notes: "Initial notes",
          tags: ["cardio"],
          projectId: null,
          archived: false,
        },
      ],
      projects: [{ id: "proj-1", title: "Cardio trial" }],
    });
    const savedUpdates: Array<Record<string, unknown>> = [];
    const retentionError =
      "Saved answer cannot be permanently deleted until its 30-day retention period has elapsed.";
    const fetchMock = createFetch(state, (url, _init, method, _headers, body) => {
      if (method === "GET" && url === `${ASSISTANT}/saved-answers/saved-1`) {
        const saved = state.saved[0];
        return jsonResponse({
          ...saved,
          conversationId: "conv-1",
          question: "What did the trial find?",
          answer: {
            id: "m-2",
            role: "assistant",
            content: "Quartz ran at 7 megahertz [1].",
            status: "completed",
            citations: [
              {
                id: "c-1",
                documentId: "doc-1",
                title: "Quartz study.pdf",
                page: 3,
                section: "Results",
                quote: "ran at 7 megahertz",
              },
            ],
            details: { verified: true },
          },
        });
      }
      if (method === "PATCH" && url === `${ASSISTANT}/saved-answers/saved-1`) {
        const update = body as Record<string, unknown>;
        savedUpdates.push(update);
        Object.assign(state.saved[0], update);
        return jsonResponse({ ...state.saved[0] });
      }
      if (method === "DELETE" && url === `${ASSISTANT}/saved-answers/saved-1`) {
        return emptyResponse(204);
      }
      if (
        method === "DELETE" &&
        url === `${ASSISTANT}/saved-answers/saved-1?permanent=true`
      ) {
        return jsonResponse({ detail: retentionError }, 409);
      }
      if (method === "POST" && url === `${ASSISTANT}/saved-answers/saved-1/restore`) {
        state.saved[0].archived = false;
        return jsonResponse({ ...state.saved[0] });
      }
      if (method === "GET" && url === `${ASSISTANT}/saved-answers/saved-1/export`) {
        return {
          ok: true,
          status: 200,
          json: async () => ({}),
          blob: async () => new Blob(['{"title":"Updated findings"}'], { type: "application/json" }),
        };
      }
      return undefined;
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Findings summary" }));
    expect(
      await screen.findByRole("heading", { name: "Saved answer" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("What did the trial find?")).toBeInTheDocument();

    await screen.findByRole("option", { name: "Cardio trial" });
    fireEvent.change(screen.getByLabelText("Saved answer title"), {
      target: { value: "Updated findings" },
    });
    fireEvent.change(screen.getByLabelText("Personal notes"), {
      target: { value: "My notes" },
    });
    fireEvent.change(screen.getByLabelText("Tags separated by commas"), {
      target: { value: "cardio, trial" },
    });
    fireEvent.change(screen.getByLabelText("Research topic (project)"), {
      target: { value: "proj-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved answer updated.")).toBeInTheDocument();
    expect(savedUpdates[0]).toEqual({
      title: "Updated findings",
      notes: "My notes",
      tags: ["cardio", "trial"],
      projectId: "proj-1",
    });

    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    expect(await screen.findByText("Saved answer archived.")).toBeInTheDocument();
    expect(savedUpdates[1]).toEqual({ archived: true });
    expect(await screen.findByRole("button", { name: "Unarchive" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete answer" }));
    expect(
      await screen.findByText("Saved answer moved to Trash. It can be restored within 30 days."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restore answer" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete permanently" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    expect(await screen.findByText(retentionError)).toBeInTheDocument();
    expect(
      state.requests.some(
        (request) =>
          request.method === "DELETE" &&
          request.url === `${ASSISTANT}/saved-answers/saved-1?permanent=true`,
      ),
    ).toBe(true);
    expect(screen.getByRole("heading", { name: "Saved answer" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Restore answer" }));
    expect(await screen.findByText("Saved answer restored.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete answer" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
    expect(createObjectURL.mock.calls[0][0]).toBeInstanceOf(Blob);
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(
      state.requests.some(
        (request) =>
          request.method === "GET" &&
          request.url === `${ASSISTANT}/saved-answers/saved-1/export`,
      ),
    ).toBe(true);
    await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledWith("blob:mock-export"), {
      timeout: 2500,
    });
  });
});
