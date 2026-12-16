import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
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
interface Source {
  id: string;
  documentId: string;
  title: string;
  page: number;
  section: string;
  quote: string;
}
interface Message {
  id: string;
  role: string;
  content: string;
  status: string;
  citations: Source[];
}
interface Saved {
  id: string;
  answerId: string;
  title: string;
  notes: string;
  tags: string[];
}

interface SavedDetail extends Saved {
  answer: Message;
  conversationId: string;
  question: string | null;
}

function client(target: DocumentServerTarget) {
  const base = `${target.baseUrl}${API_V1_PREFIX}/workspaces/${target.workspaceId}/assistant`;
  async function send(path: string, init: RequestInit = {}) {
    const headers = new Headers(init.headers);
    headers.set("X-Workspace-Id", target.workspaceId);
    if (init.body) headers.set("Content-Type", "application/json");
    const response = await fetch(`${base}${path}`, {
      credentials: "include", ...init, headers,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({})) as { detail?: string };
      throw new Error(error.detail ?? `Request failed (${response.status}).`);
    }
    return response;
  }
  return {
    async json<T>(path: string, init?: RequestInit): Promise<T> {
      return (await send(path, init)).json() as Promise<T>;
    },
    send,
    async ask(id: string, question: string, key: string, signal: AbortSignal) {
      const response = await send(`/conversations/${id}/messages/stream`, {
        method: "POST", body: JSON.stringify({ question }), signal,
        headers: { "Idempotency-Key": key },
      });
      if (!response.body) throw new Error("The answer connection is unavailable.");
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffered = "";
      try {
        for (;;) {
          const next = await reader.read();
          if (next.done) break;
          buffered += next.value;
          if (buffered.length > 100_000) throw new Error("The assistant response exceeded its limit.");
          let boundary: number;
          while ((boundary = buffered.indexOf("\n\n")) >= 0) {
            const event = buffered.slice(0, boundary);
            buffered = buffered.slice(boundary + 2);
            if (event.startsWith("event: completed\n")) return;
            if (event.startsWith("event: error\n")) {
              const body = JSON.parse(event.split("\ndata: ")[1]) as { detail: string };
              throw new Error(body.detail);
            }
          }
        }
        throw new Error("The connection ended before the answer was confirmed. Retry to recover it.");
      } finally {
        await reader.cancel().catch(() => undefined);
        reader.releaseLock();
      }
    },
  };
}

export function AssistantPage() {
  const target = documentServerTarget();
  if (!target) {
    return <section className="space-y-2"><h1 className="text-2xl font-semibold">Ask ResearchOS</h1>
      <p>Connect to a server workspace to ask questions about processed documents.</p></section>;
  }
  return <WorkspaceAssistant key={target.workspaceId} target={target} />;
}

function WorkspaceAssistant({ target }: { target: DocumentServerTarget }) {
  const api = client(target);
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
  const [retry, setRetry] = useState<{ id: string; question: string; key: string }>();
  const controller = useRef<AbortController>();
  useEffect(() => () => controller.current?.abort(), []);

  const conversations = useQuery({
    queryKey: [...key, "conversations", archived],
    queryFn: ({ signal }) => api.json<Conversation[]>(`/conversations?archived=${archived}`, { signal }),
  });
  const documents = useQuery({
    queryKey: [...key, "documents", filter],
    queryFn: ({ signal }) => api.json<{ id: string; title: string }[]>(
      `/documents?q=${encodeURIComponent(filter)}`, { signal },
    ),
  });
  const history = useQuery({
    queryKey: [...key, "history", activeId],
    queryFn: ({ signal }) => api.json<Message[]>(`/conversations/${activeId}/messages`, { signal }),
    enabled: Boolean(activeId),
  });
  const saves = useQuery({
    queryKey: [...key, "saved"],
    queryFn: ({ signal }) => api.json<Saved[]>("/saved-answers", { signal }),
  });
  const active = conversations.data?.find((item) => item.id === activeId);
  const create = useMutation({
    mutationFn: () => api.json<Conversation>("/conversations", {
      method: "POST",
      body: JSON.stringify({
        title: title.trim(), scope: !selected.length ? "workspace" : selected.length === 1 ? "document" : "selected",
        documents: selected.map((document) => document.id),
      }),
    }),
    onSuccess: (item) => {
      setArchived(false);
      setActiveId(item.id);
      setTitle("");
      setSelected([]);
      void cache.invalidateQueries({ queryKey: [...key, "conversations"] });
    },
  });
  const ask = useMutation({
    mutationFn: async (input: { id: string; question: string; key: string }) => {
      const pending = new AbortController();
      controller.current = pending;
      try {
        await api.ask(input.id, input.question, input.key, pending.signal);
      } finally {
        if (controller.current === pending) controller.current = undefined;
      }
    },
    onSuccess: () => { setQuestion(""); setRetry(undefined); },
    onSettled: async (_, __, input) => {
      await cache.invalidateQueries({ queryKey: [...key, "history", input.id] });
    },
  });
  const renameOrArchive = useMutation({
    mutationFn: (updates: { title?: string; archived?: boolean }) =>
      api.json<Conversation>(`/conversations/${activeId}`, { method: "PATCH", body: JSON.stringify(updates) }),
    onSuccess: () => { void cache.invalidateQueries({ queryKey: [...key, "conversations"] }); },
  });
  const save = useMutation({
    mutationFn: (id: string) => api.json<Saved>("/saved-answers", {
      method: "POST", body: JSON.stringify({ answer_id: id, title: active?.title ?? "Research answer" }),
    }),
    onSuccess: () => { void saves.refetch(); },
  });
  const openSaved = useMutation({
    mutationFn: (id: string) => api.json<SavedDetail>(`/saved-answers/${id}`),
    onSuccess: setSavedDetail,
  });

  return (
    <div className="space-y-5">
      <header><h1 className="text-2xl font-semibold">Ask ResearchOS</h1>
        <p className="text-sm text-muted-foreground">Find and inspect evidence from your processed research documents.</p>
      </header>
      <div className="grid gap-5 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside aria-label="Research conversations" className="space-y-4 rounded-lg border bg-card p-4">
          <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); create.mutate(); }}>
            <label className="block text-sm">Conversation title
              <Input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} />
            </label>
            <label className="block text-sm">Find processed documents
              <Input value={filter} maxLength={100} onChange={(event) => setFilter(event.target.value)} />
            </label>
            <div className="max-h-36 space-y-1 overflow-auto">
              {documents.data?.map((item) => (
                <label key={item.id} className="flex items-start gap-2 text-sm">
                  <input type="checkbox" checked={selected.some((row) => row.id === item.id)}
                    disabled={selected.length >= 25 && !selected.some((row) => row.id === item.id)}
                    onChange={(event) => setSelected(event.target.checked
                      ? [...selected, item] : selected.filter((row) => row.id !== item.id))} />
                  <span className="break-all">{item.title}</span>
                </label>
              ))}
              {documents.isError && <p role="alert">Processed documents could not be loaded.</p>}
            </div>
            {selected.length ? (
              <div className="flex flex-wrap items-center gap-2">
                {selected.map((item) => <button key={item.id} type="button" className="rounded border px-2 text-xs"
                  aria-label={`Remove ${item.title}`}
                  onClick={() => setSelected((rows) => rows.filter((row) => row.id !== item.id))}>
                  {item.title} ×
                </button>)}
                <Button size="sm" type="button" variant="ghost" onClick={() => setSelected([])}>Clear</Button>
              </div>
            ) : <p className="text-sm text-muted-foreground">Scope is the entire workspace.</p>}
            <Button type="submit" size="sm" disabled={!title.trim() || create.isPending}>New conversation</Button>
            {create.isError && <p role="alert">{create.error.message}</p>}
          </form>
          <div className="space-y-1 border-t pt-3">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={archived} onChange={(event) => {
                setArchived(event.target.checked); setActiveId(undefined);
              }} /> Show archived
            </label>
            {conversations.isLoading && <p role="status">Loading conversations…</p>}
            {conversations.isError && <p role="alert">Conversations could not be loaded.</p>}
            {conversations.data?.map((item) =>
              <button key={item.id} type="button" aria-current={activeId === item.id ? "true" : undefined}
                className="block w-full break-words rounded px-2 py-1 text-left text-sm hover:bg-muted"
                onClick={() => { setActiveId(item.id); setSource(undefined); setSavedDetail(undefined); }}>
                {item.title}
              </button>
            )}
          </div>
          <div className="space-y-1 border-t pt-3">
            <h2 className="text-sm font-medium">Saved answers</h2>
            {saves.data?.map((item) => <Button key={item.id} type="button" size="sm" variant="ghost"
              onClick={() => openSaved.mutate(item.id)}>{item.title}</Button>)}
            {openSaved.isError && <p role="alert">{openSaved.error.message}</p>}
          </div>
        </aside>

        <section aria-label="Conversation workspace" className="min-w-0 space-y-4 rounded-lg border bg-card p-4">
          {savedDetail ? (
            <section className="space-y-3">
              <SavedEditor key={savedDetail.id} detail={savedDetail} target={target}
                onSaved={() => { void saves.refetch(); }} />
              <Answer message={savedDetail.answer} onSource={setSource} />
              <Button type="button" variant="outline" onClick={() => {
                setActiveId(savedDetail.conversationId); setArchived(false); setSavedDetail(undefined);
              }}>Open conversation</Button>
            </section>
          ) : activeId ? (
            <>
              <header className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                <div><h2 className="text-lg font-semibold">{active?.title ?? "Conversation"}</h2>
                  <p className="text-sm text-muted-foreground">
                    {active?.scope === "workspace" ? "Entire workspace" : active
                      ? `${active.documents.length} selected document(s)` : null}
                  </p></div>
                {active && <div className="flex gap-2">
                  <Button type="button" size="sm" variant="outline" onClick={() => {
                    const next = globalThis.prompt("Conversation title", active.title)?.trim();
                    if (next && next.length <= 200) renameOrArchive.mutate({ title: next });
                  }}>Rename</Button>
                  <Button type="button" size="sm" variant="outline" onClick={() => {
                    renameOrArchive.mutate({ archived: !active.archived });
                    setActiveId(undefined);
                  }}>{active.archived ? "Unarchive" : "Archive"}</Button>
                </div>}
              </header>
              {renameOrArchive.isError && <p role="alert">{renameOrArchive.error.message}</p>}
              {history.isLoading && <p role="status">Loading messages…</p>}
              {history.isError && <p role="alert">Messages could not be loaded.</p>}
              {history.data?.map((message) => <article key={message.id} className="space-y-2 border-b pb-3">
                <h3 className="text-sm font-semibold">{message.role === "user" ? "You" : "ResearchOS"}</h3>
                <Answer message={message} onSource={setSource} />
                {message.citations.length > 0 && (
                  <Button type="button" size="sm" variant="ghost" onClick={() => save.mutate(message.id)}
                    disabled={saves.data?.some((item) => item.answerId === message.id)}>
                    {saves.data?.some((item) => item.answerId === message.id) ? "Saved" : "Save answer"}
                  </Button>
                )}
              </article>)}
              {save.isError && <p role="alert">{save.error.message}</p>}
              {!active?.archived && (
                <form className="space-y-2" onSubmit={(event) => {
                  event.preventDefault();
                  if (!question.trim() || ask.isPending) return;
                  const input = retry?.id === activeId && retry.question === question.trim()
                    ? retry : { id: activeId, question: question.trim(), key: crypto.randomUUID() };
                  setRetry(input);
                  ask.mutate(input);
                }}>
                  <label className="block text-sm">Question
                    <textarea className="mt-1 block w-full rounded border bg-background p-2"
                      value={question} maxLength={1200} rows={3}
                      onChange={(event) => setQuestion(event.target.value)} />
                  </label>
                  <div className="flex items-center gap-2">
                    <Button type="submit" disabled={!question.trim() || ask.isPending}>Ask</Button>
                    {ask.isPending && <Button type="button" variant="outline"
                      onClick={() => controller.current?.abort()}>Stop waiting</Button>}
                    {ask.isPending && <p role="status">Looking up source evidence…</p>}
                  </div>
                  {ask.isError && <p role="alert">{ask.error.name === "AbortError" ? "Answer interrupted. Submit again to recover it." : ask.error.message}</p>}
                </form>
              )}
            </>
          ) : <p className="text-sm text-muted-foreground">Create a conversation or open one from the list.</p>}

          {source && <SourcePanel key={source.id} source={source} target={target}
            onClose={() => setSource(undefined)} />}
        </section>
      </div>
    </div>
  );
}

function Answer({ message, onSource }: { message: Message; onSource: (value: Source) => void }) {
  return (
    <div className="space-y-2 break-words text-sm">
      <p className="whitespace-pre-wrap">{message.content}</p>
      {message.citations.map((citation, index) => (
        <blockquote key={citation.id} className="border-l-2 pl-3">
          {citation.quote}{" "}
          <button type="button" className="underline" onClick={() => onSource(citation)}>
            [{index + 1}] {citation.title}, page {citation.page}
          </button>
        </blockquote>
      ))}
    </div>
  );
}


function SourcePanel({ source, target, onClose }: {
  source: Source; target: DocumentServerTarget; onClose: () => void;
}) {
  const [pdf, setPdf] = useState<string>();
  useEffect(() => () => { if (pdf) URL.revokeObjectURL(pdf); }, [pdf]);
  const load = useMutation({
    mutationFn: async () => {
      const file = await fetchDocumentDownload(
        { id: source.documentId, name: source.title }, { target, verifyChecksum: true },
      );
      if (file.contentType !== "application/pdf") throw new Error("The source is unavailable as a PDF.");
      return URL.createObjectURL(file.blob);
    },
    onSuccess: setPdf,
  });
  return (
    <section aria-label="Source evidence" className="space-y-2 rounded border p-4">
      <h2 className="font-medium">{source.title} · page {source.page}</h2>
      {source.section && <p className="text-sm">{source.section}</p>}
      <blockquote className="border-l-2 pl-3 text-sm">{source.quote}</blockquote>
      <div className="flex flex-wrap items-center gap-3">
        <Link className="text-sm underline" to={`/app/files?file=${source.documentId}`}>Open file</Link>
        {/\.pdf$/i.test(source.title) && (
          pdf ? <a className="text-sm underline" href={`${pdf}#page=${source.page}`}
            target="_blank" rel="noopener noreferrer">Open original PDF at page {source.page}</a>
            : <Button type="button" size="sm" variant="outline" disabled={load.isPending}
              onClick={() => load.mutate()}>Load original PDF</Button>
        )}
        <Button type="button" variant="ghost" size="sm" onClick={onClose}>Close evidence</Button>
      </div>
      {load.isError && <p role="alert">{load.error.message}</p>}
    </section>
  );
}


function SavedEditor({ detail, target, onSaved }: {
  detail: SavedDetail; target: DocumentServerTarget; onSaved: () => void;
}) {
  const [title, setTitle] = useState(detail.title);
  const [notes, setNotes] = useState(detail.notes);
  const [tags, setTags] = useState(detail.tags.join(", "));
  const api = client(target);
  const edit = useMutation({
    mutationFn: () => api.json<Saved>(`/saved-answers/${detail.id}`, {
      method: "PATCH", body: JSON.stringify({
        title: title.trim(), notes,
        tags: tags.split(",").map((tag) => tag.trim()).filter(Boolean),
      }),
    }),
    onSuccess: onSaved,
  });
  const exportAnswer = useMutation({
    mutationFn: async () => {
      const response = await api.send(`/saved-answers/${detail.id}/export`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "researchos-answer.json";
      link.click();
      globalThis.setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  return (
    <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); edit.mutate(); }}>
      <h2 className="text-lg font-semibold">Saved answer</h2>
      {detail.question && <p className="text-sm">{detail.question}</p>}
      <label className="block text-sm">Saved answer title
        <Input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} />
      </label>
      <label className="block text-sm">Personal notes
        <textarea className="block w-full rounded border bg-background p-2" maxLength={4000}
          value={notes} onChange={(event) => setNotes(event.target.value)} />
      </label>
      <label className="block text-sm">Tags separated by commas
        <Input value={tags} maxLength={1620} onChange={(event) => setTags(event.target.value)} />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" type="submit" disabled={!title.trim() || edit.isPending}>Save changes</Button>
        <Button size="sm" type="button" variant="outline" onClick={() => exportAnswer.mutate()}
          disabled={exportAnswer.isPending}>Export JSON</Button>
      </div>
      {edit.isSuccess && <p role="status" className="text-sm">Saved answer updated.</p>}
      {edit.isError && <p role="alert">{edit.error.message}</p>}
      {exportAnswer.isError && <p role="alert">{exportAnswer.error.message}</p>}
    </form>
  );
}
