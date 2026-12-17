import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { API_V1_PREFIX } from "@/services/contracts";
import { documentServerTarget, fetchDocumentDownload } from "@/features/files/document-api";
import type { DocumentServerTarget } from "@/features/files/document-api";

interface Conversation {
  id: string;
  title: string;
  scope: "workspace" | "document" | "selected";
  documents: string[];
  archived: boolean;
}

interface ProviderStatus {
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

interface Source {
  id: string;
  documentId: string;
  title: string;
  page: number;
  section: string;
  quote: string;
  passageId?: string;
  runId?: string;
  extractionMethod?: string;
  provenance?: unknown;
}

interface ConflictSide {
  passageId?: string;
  documentId?: string;
  title?: string;
  page?: number;
  section?: string;
  excerpt?: string;
  quote?: string;
  ref?: string | null;
}

interface Conflict {
  classification: string;
  contradiction?: boolean;
  summary?: string;
  explanation?: string;
  resolved?: boolean;
  resolution?: unknown;
  sides: ConflictSide[];
}

interface UnsupportedClaim {
  text: string;
  kind?: string;
  reason?: string;
}

interface MessageDetails {
  verified?: boolean;
  mode?: string;
  insufficientEvidence?: boolean;
  clarification?: boolean;
  intent?: string;
  followup?: boolean;
  fallbackUsed?: boolean;
  fallbackReason?: string;
  model?: string | null;
  cancelled?: boolean;
  points?: Array<{ index: number; text: string; refs?: string[] }>;
  [key: string]: unknown;
}

interface Message {
  id: string;
  role: string;
  content: string;
  status: string;
  provider?: string | null;
  responseMode?: string | null;
  createdAt?: string;
  requestId?: string | null;
  citations?: Source[];
  conflicts?: Conflict[];
  unsupportedClaims?: UnsupportedClaim[];
  points?: Array<{ index: number; text: string; refs?: string[] }>;
  details?: MessageDetails;
}

interface Saved {
  id: string;
  answerId: string;
  title: string;
  notes: string;
  tags: string[];
  projectId: string | null;
  archived: boolean;
  createdAt?: string;
}

interface SavedDetail extends Saved {
  answer: Message;
  conversationId: string;
  question: string | null;
}

interface ProjectOption {
  id: string;
  title?: string;
  name?: string;
}

interface CancelResponse {
  state?: string;
  requestId?: string;
  messageId?: string;
  status?: string;
  message?: Message;
  detail?: string;
}

interface SSEEvent {
  event: string;
  data: Record<string, unknown>;
}

interface AskInput {
  id: string;
  question: string;
  key: string;
}

interface StreamState {
  id: string;
  question: string;
  key: string;
  requestId: string | null;
  phase: string;
  draft: string;
  provider: string | null;
  mode: string | null;
  streaming: boolean;
  fallback: boolean;
  verificationPending: boolean;
}

const CONFLICT_LABELS: Record<string, string> = {
  contradiction: "Direct contradiction",
  methodology_difference: "Methodology difference",
  population_difference: "Population difference",
  measurement_difference: "Measurement difference",
  condition_difference: "Condition difference",
  definition_difference: "Definition difference",
};

function classificationLabel(value: string): string {
  return (
    CONFLICT_LABELS[value] ??
    value
      .replaceAll("_", " ")
      .replace(/\b\w/g, (character) => character.toUpperCase())
  );
}

function providerModeLabel(mode: string): string {
  if (mode === "generative") return "Generative";
  if (mode === "extractive") return "Extractive";
  if (mode === "disabled") return "Disabled";
  return mode ? classificationLabel(mode) : "Unknown";
}

function responseModeLabel(mode: string | null | undefined): string | null {
  if (!mode) return null;
  if (mode === "extractive") return "Extractive quotes";
  if (mode === "generative") return "Generative AI";
  if (mode === "direct") return "Direct evidence";
  if (mode === "clarification") return "Clarification";
  return classificationLabel(mode);
}

function phaseLabel(phase: string): string {
  switch (phase) {
    case "connecting":
      return "Connecting to ResearchOS...";
    case "accepted":
      return "Request accepted by ResearchOS...";
    case "retrieving":
      return "Looking up source evidence...";
    case "generating":
      return "Generating an answer...";
    case "validating":
      return "Validating citations and claims...";
    case "fallback":
      return "Configured provider unavailable; using the local extractive fallback...";
    case "cancelling":
      return "Cancelling generation...";
    default:
      return classificationLabel(phase);
  }
}

function unsupportedReasonLabel(reason: string | undefined): string {
  if (!reason) return "Excluded from the verified answer.";
  if (reason === "not_supported_by_cited_sources") return "Not supported by the cited sources.";
  if (reason === "unknown_citation") return "Referenced an unknown citation.";
  return classificationLabel(reason);
}

function workspaceClient(target: DocumentServerTarget) {
  const root = `${target.baseUrl}${API_V1_PREFIX}/workspaces/${target.workspaceId}`;
  const base = `${root}/assistant`;

  async function sendAt(url: string, init: RequestInit = {}) {
    const headers = new Headers(init.headers);
    headers.set("X-Workspace-Id", target.workspaceId);
    if (init.body) headers.set("Content-Type", "application/json");
    return fetch(url, { credentials: "include", ...init, headers });
  }

  async function errorFrom(response: Response): Promise<Error> {
    const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
    return new Error(payload?.detail ?? `Request failed (${response.status}).`);
  }

  async function send(path: string, init: RequestInit = {}) {
    const response = await sendAt(`${base}${path}`, init);
    if (!response.ok) throw await errorFrom(response);
    return response;
  }

  return {
    send,
    async json<T>(path: string, init?: RequestInit): Promise<T> {
      return (await send(path, init)).json() as Promise<T>;
    },
    async workspaceJson<T>(path: string, init?: RequestInit): Promise<T> {
      const response = await sendAt(`${root}${path}`, init);
      if (!response.ok) throw await errorFrom(response);
      return response.json() as Promise<T>;
    },
    stream(id: string, question: string, key: string, signal: AbortSignal) {
      return sendAt(`${base}/conversations/${id}/messages/stream`, {
        method: "POST",
        body: JSON.stringify({ question }),
        signal,
        headers: { "Idempotency-Key": key },
      });
    },
    async cancel(conversationId: string, requestId: string): Promise<CancelResponse> {
      const response = await send(
        `/conversations/${conversationId}/messages/${requestId}/cancel`,
        { method: "POST" },
      );
      return response.json() as Promise<CancelResponse>;
    },
  };
}

function parseSseBlock(block: string): SSEEvent | null {
  let event: string | null = null;
  const dataLines: string[] = [];
  for (const rawLine of block.split(/\r?\n/)) {
    if (rawLine.startsWith("event:")) {
      event = rawLine.slice("event:".length).trim();
    } else if (rawLine.startsWith("data:")) {
      dataLines.push(rawLine.slice("data:".length).trimStart());
    }
  }
  if (!event) return null;
  const raw = dataLines.join("\n");
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    const data =
      parsed && typeof parsed === "object" && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>)
        : {};
    return { event, data };
  } catch {
    throw new Error("The assistant stream returned a malformed event.");
  }
}

function sideToSource(side: ConflictSide, index: number): Source {
  return {
    id: side.passageId ?? side.ref ?? `conflict-side-${index}`,
    passageId: side.passageId,
    documentId: side.documentId ?? "",
    title: side.title ?? "Source",
    page: side.page ?? 1,
    section: side.section ?? "",
    quote: side.excerpt ?? side.quote ?? "",
  };
}

function conflictKey(conflict: Conflict, index: number): string {
  return `${conflict.classification}-${conflict.summary ?? ""}-${index}`;
}

export function AssistantPage() {
  const target = documentServerTarget();
  if (!target) {
    return (
      <section className="space-y-2">
        <h1 className="text-2xl font-semibold">Ask ResearchOS</h1>
        <p>Connect to a server workspace to ask questions about processed documents.</p>
      </section>
    );
  }
  return <WorkspaceAssistant key={target.workspaceId} target={target} />;
}

function WorkspaceAssistant({ target }: { target: DocumentServerTarget }) {
  const api = workspaceClient(target);
  const cache = useQueryClient();
  const key = ["research-assistant", target.workspaceId];
  const [activeId, setActiveId] = useState<string>();
  const [archived, setArchived] = useState(false);
  const [title, setTitle] = useState("");
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<{ id: string; title: string }[]>([]);
  const [question, setQuestion] = useState("");
  const [source, setSource] = useState<Source>();
  const [savedDetail, setSavedDetail] = useState<SavedDetail>();
  const [savedArchived, setSavedArchived] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [retry, setRetry] = useState<AskInput>();
  const [stream, setStream] = useState<StreamState | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [cancelPending, setCancelPending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const localAbortRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      localAbortRef.current = true;
      controllerRef.current?.abort();
    };
  }, []);

  const provider = useQuery({
    queryKey: [...key, "provider"],
    queryFn: ({ signal }) => api.json<ProviderStatus>("/provider", { signal }),
  });
  const conversations = useQuery({
    queryKey: [...key, "conversations", archived],
    queryFn: ({ signal }) =>
      api.json<Conversation[]>(`/conversations?archived=${archived}`, { signal }),
  });
  const documents = useQuery({
    queryKey: [...key, "documents", filter],
    queryFn: ({ signal }) =>
      api.json<{ id: string; title: string }[]>(
        `/documents?q=${encodeURIComponent(filter)}`,
        { signal },
      ),
  });
  const history = useQuery({
    queryKey: [...key, "history", activeId],
    queryFn: ({ signal }) =>
      api.json<Message[]>(`/conversations/${activeId}/messages`, { signal }),
    enabled: Boolean(activeId),
  });
  const saves = useQuery({
    queryKey: [...key, "saved", savedArchived],
    queryFn: ({ signal }) =>
      api.json<Saved[]>(`/saved-answers?archived=${savedArchived}`, { signal }),
  });
  const projects = useQuery({
    queryKey: [...key, "projects"],
    queryFn: ({ signal }) =>
      api.workspaceJson<{ items: ProjectOption[] }>("/projects?pageSize=100", { signal }),
  });
  const active = conversations.data?.find((item) => item.id === activeId);
  const projectOptions = projects.data?.items ?? [];
  const projectTitle = (projectId: string | null) => {
    if (!projectId) return "No research topic";
    const match = projectOptions.find((project) => project.id === projectId);
    return match?.title ?? match?.name ?? "Linked research topic";
  };
  const stopLocalStream = () => {
    if (controllerRef.current) {
      localAbortRef.current = true;
      controllerRef.current.abort();
      controllerRef.current = null;
    }
    setStream(null);
    setStreamError(null);
    setRetry(undefined);
    setCancelError(null);
    setCancelPending(false);
  };
  const openConversation = (id: string) => {
    stopLocalStream();
    setActiveId(id);
    setArchived(false);
    setSource(undefined);
    setSavedDetail(undefined);
    setStreamError(null);
    setNotice(null);
  };

  const create = useMutation({
    mutationFn: () =>
      api.json<Conversation>("/conversations", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          scope: !selected.length
            ? "workspace"
            : selected.length === 1
              ? "document"
              : "selected",
          documents: selected.map((document) => document.id),
        }),
      }),
    onSuccess: (item) => {
      setArchived(false);
      stopLocalStream();
      setActiveId(item.id);
      setTitle("");
      setSelected([]);
      setSavedDetail(undefined);
      setStreamError(null);
      setNotice(null);
      void cache.invalidateQueries({ queryKey: [...key, "conversations"] });
    },
  });
  const renameOrArchive = useMutation({
    mutationFn: (updates: { title?: string; archived?: boolean }) =>
      api.json<Conversation>(`/conversations/${activeId}`, {
        method: "PATCH",
        body: JSON.stringify(updates),
      }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: [...key, "conversations"] });
    },
  });
  const save = useMutation({
    mutationFn: (id: string) =>
      api.json<Saved>("/saved-answers", {
        method: "POST",
        body: JSON.stringify({ answer_id: id, title: active?.title ?? "Research answer" }),
      }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: [...key, "saved"] });
    },
  });
  const openSaved = useMutation({
    mutationFn: (id: string) => api.json<SavedDetail>(`/saved-answers/${id}`),
    onSuccess: (detail) => {
      stopLocalStream();
      setSavedDetail(detail);
      setSavedNotice(null);
      setSource(undefined);
    },
  });

  const runAsk = async (input: AskInput) => {
    const controller = new AbortController();
    controllerRef.current = controller;
    localAbortRef.current = false;
    setStreamError(null);
    setCancelError(null);
    setCancelPending(false);
    setNotice(null);
    setStream({
      id: input.id,
      question: input.question,
      key: input.key,
      requestId: null,
      phase: "connecting",
      draft: "",
      provider: null,
      mode: null,
      streaming: true,
      fallback: false,
      verificationPending: true,
    });
    try {
      const response = await api.stream(
        input.id,
        input.question,
        input.key,
        controller.signal,
      );
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(payload?.detail ?? `Request failed (${response.status}).`);
      }
      if (!response.body) throw new Error("The answer connection is unavailable.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffered = "";
      const observed: { terminal: SSEEvent | null; error: string | null } = {
        terminal: null,
        error: null,
      };
      const handle = (parsed: SSEEvent) => {
        const data = parsed.data;
        if (parsed.event === "accepted") {
          const requestId = typeof data.requestId === "string" ? data.requestId : null;
          setStream((previous) =>
            previous
              ? {
                  ...previous,
                  requestId,
                  provider:
                    typeof data.provider === "string" ? data.provider : previous.provider,
                  mode: typeof data.mode === "string" ? data.mode : previous.mode,
                  streaming: data.streaming !== false,
                  verificationPending: data.verificationPending !== false,
                  phase: previous.phase === "connecting" ? "accepted" : previous.phase,
                }
              : previous,
          );
        } else if (parsed.event === "status") {
          const phase = typeof data.phase === "string" ? data.phase : "generating";
          setStream((previous) =>
            previous
              ? {
                  ...previous,
                  phase,
                  provider:
                    typeof data.provider === "string" ? data.provider : previous.provider,
                  fallback: previous.fallback || phase === "fallback",
                }
              : previous,
          );
        } else if (parsed.event === "delta") {
          const text = typeof data.text === "string" ? data.text : "";
          setStream((previous) =>
            previous
              ? {
                  ...previous,
                  draft: previous.draft + text,
                  phase: "generating",
                  verificationPending: true,
                }
              : previous,
          );
        } else if (
          parsed.event === "completed" ||
          parsed.event === "cancelled" ||
          parsed.event === "error"
        ) {
          observed.terminal = parsed;
          if (parsed.event === "error") {
            observed.error =
              typeof data.detail === "string" && data.detail
                ? data.detail
                : "The assistant could not complete the answer.";
          }
        }
      };
      try {
        for (;;) {
          const next = await reader.read();
          if (next.done) break;
          buffered += decoder.decode(next.value, { stream: true });
          if (buffered.length > 200_000) {
            throw new Error("The assistant response exceeded its limit.");
          }
          let boundary = /\r?\n\r?\n/.exec(buffered);
          while (boundary) {
            const block = buffered.slice(0, boundary.index);
            buffered = buffered.slice(boundary.index + boundary[0].length);
            const parsed = parseSseBlock(block);
            if (parsed) handle(parsed);
            if (observed.terminal) break;
            boundary = /\r?\n\r?\n/.exec(buffered);
          }
          if (observed.terminal) break;
        }
        if (!observed.terminal) {
          buffered += decoder.decode();
          if (buffered.trim()) {
            const parsed = parseSseBlock(buffered);
            if (parsed) handle(parsed);
          }
        }
      } finally {
        await reader.cancel().catch(() => undefined);
        reader.releaseLock();
      }
      if (!observed.terminal) {
        if (controller.signal.aborted) {
          throw new DOMException("Aborted", "AbortError");
        }
        throw new Error(
          "The connection ended before the answer was confirmed. Retry to recover it.",
        );
      }
      if (observed.terminal.event === "completed") {
        await cache.invalidateQueries({ queryKey: [...key, "history", input.id] });
        await cache.invalidateQueries({ queryKey: [...key, "saved"] });
        if (!mountedRef.current) return;
        setStream(null);
        setRetry(undefined);
        setQuestion("");
        setNotice("Answer verified and saved.");
      } else if (observed.terminal.event === "cancelled") {
        await cache.invalidateQueries({ queryKey: [...key, "history", input.id] });
        await cache.invalidateQueries({ queryKey: [...key, "saved"] });
        if (!mountedRef.current) return;
        setStream(null);
        setRetry(undefined);
        setNotice("Generation cancelled. No partial answer was saved.");
      } else {
        if (!mountedRef.current) return;
        setStream(null);
        setStreamError(observed.error ?? "The assistant could not complete the answer.");
        setRetry(input);
      }
    } catch (error) {
      if (!mountedRef.current) return;
      setStream(null);
      if (controller.signal.aborted) {
        if (localAbortRef.current) {
          setRetry(undefined);
          setNotice("Generation cancelled. No partial answer was saved.");
        } else {
          setStreamError("The answer stream was interrupted. Retry to recover it.");
          setRetry(input);
        }
      } else {
        setStreamError(
          error instanceof Error ? error.message : "The assistant could not complete the answer.",
        );
        setRetry(input);
      }
    } finally {
      if (controllerRef.current === controller) controllerRef.current = null;
    }
  };

  const cancelGeneration = async () => {
    if (!stream || !activeId) return;
    if (!stream.requestId) {
      localAbortRef.current = true;
      controllerRef.current?.abort();
      return;
    }
    const requestId = stream.requestId;
    setCancelPending(true);
    setCancelError(null);
    setStream((previous) =>
      previous ? { ...previous, phase: "cancelling" } : previous,
    );
    try {
      await api.cancel(activeId, requestId);
    } catch (error) {
      if (!mountedRef.current) return;
      setCancelError(error instanceof Error ? error.message : "Cancellation failed.");
      setStream((previous) =>
        previous && previous.phase === "cancelling"
          ? { ...previous, phase: "generating" }
          : previous,
      );
    } finally {
      if (mountedRef.current) setCancelPending(false);
    }
  };

  const submitQuestion = (inputOverride?: AskInput) => {
    if (!activeId || stream) return;
    const trimmed = question.trim();
    const base =
      inputOverride ??
      (retry && retry.id === activeId && retry.question === trimmed
        ? retry
        : { id: activeId, question: trimmed, key: crypto.randomUUID() });
    if (!base.question) return;
    setRetry(base);
    void runAsk(base);
  };

  return (
    <div className="space-y-5">
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold">Ask ResearchOS</h1>
        <p className="text-sm text-muted-foreground">
          Find and inspect evidence from your processed research documents.
        </p>
        <section
          aria-label="Assistant provider status"
          className="flex flex-wrap items-center gap-2 rounded-lg border bg-card px-3 py-2 text-xs"
        >
          <span className="font-medium">Provider</span>
          {provider.isLoading && <span role="status">Checking provider status...</span>}
          {provider.isError && (
            <span role="alert">Provider status could not be loaded.</span>
          )}
          {provider.data && (
            <>
              <Badge
                variant={
                  provider.data.mode === "generative"
                    ? "teal"
                    : provider.data.mode === "extractive"
                      ? "info"
                      : "neutral"
                }
              >
                {providerModeLabel(provider.data.mode)}
              </Badge>
              <span className="break-all">{provider.data.provider}</span>
              {provider.data.model && (
                <Badge variant="outline">Model: {provider.data.model}</Badge>
              )}
              {provider.data.streaming && <Badge variant="outline">Streaming</Badge>}
              {provider.data.cancellation && (
                <Badge variant="outline">Server cancellation</Badge>
              )}
              {provider.data.fallbackActive && (
                <Badge variant="warning" role="status">
                  Local fallback active
                </Badge>
              )}
              {!provider.data.configured && provider.data.error && (
                <span role="alert" className="text-destructive">
                  {provider.data.error}
                </span>
              )}
            </>
          )}
        </section>
      </header>
      <div className="grid gap-5 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <aside
          aria-label="Research conversations"
          className="min-w-0 space-y-4 rounded-lg border bg-card p-4"
        >
          <form
            className="space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              create.mutate();
            }}
          >
            <label className="block text-sm">
              Conversation title
              <Input
                className="mt-1"
                value={title}
                maxLength={200}
                onChange={(event) => setTitle(event.target.value)}
              />
            </label>
            <label className="block text-sm">
              Find processed documents
              <Input
                className="mt-1"
                value={filter}
                maxLength={100}
                onChange={(event) => setFilter(event.target.value)}
              />
            </label>
            <div className="max-h-36 space-y-1 overflow-auto">
              {documents.data?.map((item) => (
                <label key={item.id} className="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={selected.some((row) => row.id === item.id)}
                    disabled={
                      selected.length >= 25 &&
                      !selected.some((row) => row.id === item.id)
                    }
                    onChange={(event) =>
                      setSelected(
                        event.target.checked
                          ? [...selected, item]
                          : selected.filter((row) => row.id !== item.id),
                      )
                    }
                  />
                  <span className="break-all">{item.title}</span>
                </label>
              ))}
              {documents.isError && <p role="alert">Processed documents could not be loaded.</p>}
            </div>
            {selected.length ? (
              <div className="flex flex-wrap items-center gap-2">
                {selected.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="rounded border px-2 text-xs"
                    aria-label={`Remove ${item.title}`}
                    onClick={() =>
                      setSelected((rows) => rows.filter((row) => row.id !== item.id))
                    }
                  >
                    {item.title} x
                  </button>
                ))}
                <Button
                  size="sm"
                  type="button"
                  variant="ghost"
                  onClick={() => setSelected([])}
                >
                  Clear
                </Button>
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">
                Scope is the entire workspace.
              </p>
            )}
            <Button
              type="submit"
              size="sm"
              disabled={!title.trim() || create.isPending}
            >
              New conversation
            </Button>
            {create.isError && <p role="alert">{create.error.message}</p>}
          </form>
          <div className="space-y-1 border-t pt-3">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={archived}
                onChange={(event) => {
                  setArchived(event.target.checked);
                  setActiveId(undefined);
                  stopLocalStream();
                }}
              />{" "}
              Show archived
            </label>
            {conversations.isLoading && <p role="status">Loading conversations...</p>}
            {conversations.isError && (
              <p role="alert">Conversations could not be loaded.</p>
            )}
            {conversations.data?.map((item) => (
              <button
                key={item.id}
                type="button"
                aria-current={activeId === item.id ? "true" : undefined}
                className="block w-full break-words rounded px-2 py-1 text-left text-sm hover:bg-muted"
                onClick={() => openConversation(item.id)}
              >
                {item.title}
              </button>
            ))}
          </div>
          <div className="space-y-1 border-t pt-3">
            <h2 className="text-sm font-medium">Saved answers</h2>
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={savedArchived}
                onChange={(event) => setSavedArchived(event.target.checked)}
              />{" "}
              Show archived saved answers
            </label>
            {saves.isLoading && <p role="status">Loading saved answers...</p>}
            {saves.isError && <p role="alert">Saved answers could not be loaded.</p>}
            {saves.data?.map((item) => (
              <div key={item.id} className="flex flex-col gap-0.5">
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="justify-start whitespace-normal break-words text-left"
                  onClick={() => openSaved.mutate(item.id)}
                >
                  {item.title}
                </Button>
                <span className="px-3 text-xs text-muted-foreground">
                  {projectTitle(item.projectId)}
                  {item.archived ? " - Archived" : ""}
                </span>
              </div>
            ))}
            {openSaved.isError && <p role="alert">{openSaved.error.message}</p>}
          </div>
        </aside>

        <section
          aria-label="Conversation workspace"
          className="min-w-0 space-y-4 rounded-lg border bg-card p-4"
        >
          {savedNotice && (
            <p role="status" className="text-sm">
              {savedNotice}
            </p>
          )}
          {savedDetail ? (
            <section className="space-y-3">
              <SavedEditor
                key={savedDetail.id}
                detail={savedDetail}
                api={api}
                projects={projectOptions}
                onUpdated={(saved) => {
                  setSavedDetail((previous) =>
                    previous ? { ...previous, ...saved } : previous,
                  );
                }}
                onListChanged={() => {
                  void cache.invalidateQueries({ queryKey: [...key, "saved"] });
                }}
                onRemoved={(message) => {
                  setSavedDetail(undefined);
                  setSavedNotice(message);
                }}
              />
              <Answer message={savedDetail.answer} onSource={setSource} />
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setActiveId(savedDetail.conversationId);
                  setArchived(false);
                  setSavedDetail(undefined);
                  setSource(undefined);
                }}
              >
                Open conversation
              </Button>
            </section>
          ) : activeId ? (
            <>
              <header className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                <div className="min-w-0">
                  <h2 className="text-lg font-semibold">{active?.title ?? "Conversation"}</h2>
                  <p className="text-sm text-muted-foreground">
                    {active?.scope === "workspace"
                      ? "Entire workspace"
                      : active
                        ? `${active.documents.length} selected document(s)`
                        : null}
                  </p>
                </div>
                {active && (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        const next = globalThis.prompt("Conversation title", active.title)?.trim();
                        if (next && next.length <= 200) renameOrArchive.mutate({ title: next });
                      }}
                    >
                      Rename
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        renameOrArchive.mutate({ archived: !active.archived });
                        setActiveId(undefined);
                        stopLocalStream();
                      }}
                    >
                      {active.archived ? "Unarchive" : "Archive"}
                    </Button>
                  </div>
                )}
              </header>
              {renameOrArchive.isError && <p role="alert">{renameOrArchive.error.message}</p>}
              {history.isLoading && <p role="status">Loading messages...</p>}
              {history.isError && <p role="alert">Messages could not be loaded.</p>}
              {history.data?.map((message) => (
                <article key={message.id} className="space-y-2 border-b pb-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold">
                      {message.role === "user" ? "You" : "ResearchOS"}
                    </h3>
                    {message.role === "assistant" && (
                      <MessageBadges message={message} />
                    )}
                  </div>
                  <Answer message={message} onSource={setSource} />
                  {message.role === "assistant" &&
                    (message.citations?.length ?? 0) > 0 && (
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => save.mutate(message.id)}
                        disabled={
                          save.isPending ||
                          saves.data?.some((item) => item.answerId === message.id) === true
                        }
                      >
                        {saves.data?.some((item) => item.answerId === message.id)
                          ? "Saved"
                          : "Save answer"}
                      </Button>
                    )}
                </article>
              ))}
              {save.isError && <p role="alert">{save.error.message}</p>}
              {stream && (
                <article
                  aria-label="Unverified assistant draft"
                  aria-busy="true"
                  className="space-y-2 rounded-lg border border-dashed bg-muted/30 p-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold">ResearchOS</h3>
                    <Badge variant="warning">Unverified draft</Badge>
                    {stream.fallback && <Badge variant="warning">Local fallback</Badge>}
                    {stream.provider && (
                      <Badge variant="outline">{stream.provider}</Badge>
                    )}
                  </div>
                  <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
                    {phaseLabel(stream.phase)}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Streaming output is provisional and is not saved until citations and claims
                    are verified.
                  </p>
                  <p className="whitespace-pre-wrap break-words text-sm">{stream.draft}</p>
                </article>
              )}
              {notice && (
                <p role="status" className="text-sm text-muted-foreground">
                  {notice}
                </p>
              )}
              {streamError && <p role="alert">{streamError}</p>}
              {cancelError && <p role="alert">{cancelError}</p>}
              {retry && !stream && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => submitQuestion(retry)}
                >
                  Retry question
                </Button>
              )}
              {!active?.archived && (
                <form
                  className="space-y-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    submitQuestion();
                  }}
                >
                  <label className="block text-sm">
                    Question
                    <Textarea
                      className="mt-1"
                      value={question}
                      maxLength={1200}
                      rows={3}
                      onChange={(event) => setQuestion(event.target.value)}
                    />
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      type="submit"
                      disabled={!question.trim() || Boolean(stream)}
                    >
                      Ask
                    </Button>
                    {stream && (
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => void cancelGeneration()}
                        disabled={cancelPending}
                      >
                        Cancel generation
                      </Button>
                    )}
                  </div>
                </form>
              )}
            </>
          ) : (
            <p className="text-sm text-muted-foreground">
              Create a conversation or open one from the list.
            </p>
          )}

          {source && (
            <SourcePanel
              key={`${source.id}-${source.title}-${source.page}`}
              source={source}
              target={target}
              onClose={() => setSource(undefined)}
            />
          )}
        </section>
      </div>
    </div>
  );
}

function MessageBadges({ message }: { message: Message }) {
  const details = message.details ?? {};
  const mode = responseModeLabel(message.responseMode);
  return (
    <>
      {mode && (
        <Badge variant={message.responseMode === "generative" ? "teal" : "info"}>
          {mode}
        </Badge>
      )}
      {message.provider && <Badge variant="outline">{message.provider}</Badge>}
      {details.model && <Badge variant="outline">Model: {details.model}</Badge>}
      {details.fallbackUsed && <Badge variant="warning">Local fallback</Badge>}
      {details.cancelled || message.status === "cancelled" ? (
        <Badge variant="neutral">Cancelled</Badge>
      ) : null}
    </>
  );
}

function Answer({
  message,
  onSource,
}: {
  message: Message;
  onSource: (value: Source) => void;
}) {
  const details = message.details ?? {};
  const clarification =
    message.status === "clarification_required" || details.clarification === true;
  const insufficient =
    !clarification &&
    (message.status === "insufficient_evidence" ||
      details.insufficientEvidence === true);
  const unavailable = message.status === "source_unavailable";
  const cancelled = message.status === "cancelled" || details.cancelled === true;
  const citations = message.citations ?? [];
  const conflicts = message.conflicts ?? [];
  const unsupported = message.unsupportedClaims ?? [];
  return (
    <div className="min-w-0 space-y-3 break-words text-sm">
      {clarification && (
        <p role="note" className="rounded border border-amber-300/70 bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
          Clarification needed before ResearchOS can answer.
        </p>
      )}
      {insufficient && (
        <p role="note" className="rounded border border-amber-300/70 bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
          Insufficient evidence in the selected sources.
        </p>
      )}
      {unavailable && (
        <p role="alert" className="rounded border border-rose-300/70 bg-rose-50 px-2 py-1 text-xs text-rose-800 dark:bg-rose-500/10 dark:text-rose-200">
          Source unavailable - the original evidence is no longer accessible. No citations
          are shown.
        </p>
      )}
      {cancelled && (
        <p role="status" className="rounded border bg-muted px-2 py-1 text-xs">
          Generation cancelled. No partial answer was saved as verified.
        </p>
      )}
      <p className="whitespace-pre-wrap">{message.content}</p>
      {citations.map((citation, index) => (
        <blockquote key={citation.id} className="border-l-2 pl-3">
          {citation.quote}{" "}
          <button
            type="button"
            className="underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => onSource(citation)}
          >
            [{index + 1}] {citation.title}, page {citation.page}
          </button>
        </blockquote>
      ))}
      <ConflictPanel conflicts={conflicts} onSource={onSource} />
      {unsupported.length > 0 && (
        <section
          aria-label="Excluded unsupported claims"
          className="space-y-1 rounded border border-amber-300/70 p-2 text-xs"
        >
          <h4 className="font-medium">Claims excluded from the verified answer</h4>
          <p className="text-muted-foreground">
            These statements were not supported by the cited sources and are not part of the
            saved answer.
          </p>
          <ul className="list-disc space-y-1 pl-4">
            {unsupported.map((claim, index) => (
              <li key={`${claim.text}-${index}`}>
                <span className="break-words">{claim.text}</span>{" "}
                <span className="text-muted-foreground">
                  {unsupportedReasonLabel(claim.reason)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function ConflictPanel({
  conflicts,
  onSource,
}: {
  conflicts: Conflict[];
  onSource: (value: Source) => void;
}) {
  if (!conflicts.length) return null;
  return (
    <section
      aria-label="Conflicting evidence"
      className="space-y-3 rounded-lg border border-amber-300/70 bg-amber-50/40 p-3 text-xs dark:bg-amber-500/5"
    >
      <h3 className="text-sm font-semibold">Conflicting evidence</h3>
      <p className="text-muted-foreground">
        Both sides are shown. ResearchOS does not infer a resolution to conflicting findings.
      </p>
      {conflicts.map((conflict, index) => (
        <div key={conflictKey(conflict, index)} className="space-y-2">
          <h4 className="font-semibold">{classificationLabel(conflict.classification)}</h4>
          {conflict.summary && <p>{conflict.summary}</p>}
          {conflict.explanation && (
            <p className="text-muted-foreground">{conflict.explanation}</p>
          )}
          <div className="grid gap-2 md:grid-cols-2">
            {conflict.sides.map((side, sideIndex) => (
              <div key={`${side.passageId ?? side.ref ?? sideIndex}`} className="space-y-1 rounded border bg-card p-2">
                <p className="font-medium">
                  {side.title ?? "Source"}, page {side.page ?? "?"}
                </p>
                {side.section && <p className="text-muted-foreground">{side.section}</p>}
                <blockquote className="border-l-2 pl-2">
                  {side.excerpt ?? side.quote ?? ""}
                </blockquote>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => onSource(sideToSource(side, sideIndex))}
                >
                  Inspect side {sideIndex + 1} source evidence
                </Button>
              </div>
            ))}
          </div>
          {conflict.resolved !== true && conflict.resolution == null && (
            <p className="text-muted-foreground">
              No resolution was inferred; both sources remain visible for review.
            </p>
          )}
        </div>
      ))}
    </section>
  );
}

function SourcePanel({
  source,
  target,
  onClose,
}: {
  source: Source;
  target: DocumentServerTarget;
  onClose: () => void;
}) {
  const [pdf, setPdf] = useState<string>();
  const panelRef = useRef<HTMLElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeRef.current();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      if (previouslyFocused?.isConnected) previouslyFocused.focus();
    };
  }, []);
  useEffect(() => () => { if (pdf) URL.revokeObjectURL(pdf); }, [pdf]);
  const load = useMutation({
    mutationFn: async () => {
      const file = await fetchDocumentDownload(
        { id: source.documentId, name: source.title },
        { target, verifyChecksum: true },
      );
      if (file.contentType !== "application/pdf") {
        throw new Error("The source is unavailable as a PDF.");
      }
      return URL.createObjectURL(file.blob);
    },
    onSuccess: setPdf,
  });
  return (
    <section
      ref={panelRef}
      tabIndex={-1}
      aria-label="Source evidence"
      className="space-y-2 rounded border p-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <h2 className="font-medium">
        {source.title} - page {source.page}
      </h2>
      {source.section && <p className="text-sm">{source.section}</p>}
      <blockquote className="border-l-2 pl-3 text-sm">{source.quote}</blockquote>
      <div className="flex flex-wrap items-center gap-3">
        <Link className="text-sm underline" to={`/app/files?file=${source.documentId}`}>
          Open file
        </Link>
        {/\.pdf$/i.test(source.title) &&
          (pdf ? (
            <a
              className="text-sm underline"
              href={`${pdf}#page=${source.page}`}
              target="_blank"
              rel="noopener noreferrer"
            >
              Open original PDF at page {source.page}
            </a>
          ) : (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={load.isPending}
              onClick={() => load.mutate()}
            >
              Load original PDF
            </Button>
          ))}
        <Button type="button" variant="ghost" size="sm" onClick={onClose}>
          Close evidence
        </Button>
      </div>
      {load.isError && <p role="alert">{load.error.message}</p>}
    </section>
  );
}

function SavedEditor({
  detail,
  api,
  projects,
  onUpdated,
  onListChanged,
  onRemoved,
}: {
  detail: SavedDetail;
  api: ReturnType<typeof workspaceClient>;
  projects: ProjectOption[];
  onUpdated: (saved: Saved) => void;
  onListChanged: () => void;
  onRemoved: (message: string) => void;
}) {
  const [title, setTitle] = useState(detail.title);
  const [notes, setNotes] = useState(detail.notes);
  const [tags, setTags] = useState(detail.tags.join(", "));
  const [projectId, setProjectId] = useState(detail.projectId ?? "");
  const [deleted, setDeleted] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const edit = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        title: title.trim(),
        notes,
        tags: tags
          .split(",")
          .map((tag) => tag.trim())
          .filter(Boolean),
      };
      if ((projectId || null) !== (detail.projectId ?? null)) {
        body.projectId = projectId || null;
      }
      return api.json<Saved>(`/saved-answers/${detail.id}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
    },
    onSuccess: (saved) => {
      setError(null);
      setNotice("Saved answer updated.");
      onUpdated(saved);
      onListChanged();
    },
    onError: (mutationError) => setError(mutationError.message),
  });
  const archive = useMutation({
    mutationFn: () =>
      api.json<Saved>(`/saved-answers/${detail.id}`, {
        method: "PATCH",
        body: JSON.stringify({ archived: !detail.archived }),
      }),
    onSuccess: (saved) => {
      setError(null);
      setNotice(saved.archived ? "Saved answer archived." : "Saved answer unarchived.");
      onUpdated(saved);
      onListChanged();
    },
    onError: (mutationError) => setError(mutationError.message),
  });
  const softDelete = useMutation({
    mutationFn: () => api.send(`/saved-answers/${detail.id}`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      setDeleted(true);
      setNotice("Saved answer moved to Trash. It can be restored within 30 days.");
      onListChanged();
    },
    onError: (mutationError) => setError(mutationError.message),
  });
  const restore = useMutation({
    mutationFn: () =>
      api.json<Saved>(`/saved-answers/${detail.id}/restore`, { method: "POST" }),
    onSuccess: (saved) => {
      setError(null);
      setDeleted(false);
      setNotice("Saved answer restored.");
      onUpdated(saved);
      onListChanged();
    },
    onError: (mutationError) => setError(mutationError.message),
  });
  const permanentDelete = useMutation({
    mutationFn: () =>
      api.send(`/saved-answers/${detail.id}?permanent=true`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      onRemoved("Saved answer permanently deleted.");
    },
    onError: (mutationError) => setError(mutationError.message),
  });
  const exportAnswer = useMutation({
    mutationFn: async () => {
      const response = await api.send(`/saved-answers/${detail.id}/export`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "researchos-answer.json";
      link.click();
      globalThis.setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
    onSuccess: () => {
      setError(null);
      setNotice("Saved answer exported as JSON.");
    },
    onError: (mutationError) => setError(mutationError.message),
  });
  const projectInList = projects.some((project) => project.id === projectId);
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        setNotice(null);
        edit.mutate();
      }}
    >
      <h2 className="text-lg font-semibold">Saved answer</h2>
      {detail.question && <p className="text-sm">{detail.question}</p>}
      <label className="block text-sm">
        Saved answer title
        <Input
          className="mt-1"
          value={title}
          maxLength={200}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      <label className="block text-sm">
        Personal notes
        <Textarea
          className="mt-1"
          maxLength={4000}
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
        />
      </label>
      <label className="block text-sm">
        Tags separated by commas
        <Input
          className="mt-1"
          value={tags}
          maxLength={1620}
          onChange={(event) => setTags(event.target.value)}
        />
      </label>
      <label className="block text-sm">
        Research topic (project)
        <select
          className="mt-1 block h-9 w-full rounded-lg border border-input bg-card px-3 py-1 text-sm text-foreground shadow-subtle focus-visible:border-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          value={projectId}
          onChange={(event) => setProjectId(event.target.value)}
        >
          <option value="">No research topic</option>
          {projectId && !projectInList && (
            <option value={projectId}>Linked research topic</option>
          )}
          {projects.map((project) => (
            <option key={project.id} value={project.id}>
              {project.title ?? project.name ?? "Untitled topic"}
            </option>
          ))}
        </select>
      </label>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" type="submit" disabled={!title.trim() || edit.isPending}>
          Save changes
        </Button>
        <Button
          size="sm"
          type="button"
          variant="outline"
          onClick={() => {
            setNotice(null);
            archive.mutate();
          }}
          disabled={archive.isPending}
        >
          {detail.archived ? "Unarchive" : "Archive"}
        </Button>
        <Button
          size="sm"
          type="button"
          variant="outline"
          onClick={() => {
            setNotice(null);
            exportAnswer.mutate();
          }}
          disabled={exportAnswer.isPending}
        >
          Export JSON
        </Button>
        {!deleted ? (
          <Button
            size="sm"
            type="button"
            variant="destructive"
            onClick={() => {
              setNotice(null);
              softDelete.mutate();
            }}
            disabled={softDelete.isPending}
          >
            Delete answer
          </Button>
        ) : (
          <>
            <Button
              size="sm"
              type="button"
              variant="outline"
              onClick={() => {
                setNotice(null);
                restore.mutate();
              }}
              disabled={restore.isPending}
            >
              Restore answer
            </Button>
            <Button
              size="sm"
              type="button"
              variant="destructive"
              onClick={() => {
                setNotice(null);
                permanentDelete.mutate();
              }}
              disabled={permanentDelete.isPending}
            >
              Delete permanently
            </Button>
          </>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        Permanent deletion is only permitted after the 30-day retention period, or once a Trash
        item expires.
      </p>
      {edit.isSuccess && notice === "Saved answer updated." && (
        <p role="status" className="text-sm">
          Saved answer updated.
        </p>
      )}
      {notice && notice !== "Saved answer updated." && (
        <p role="status" className="text-sm">
          {notice}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
