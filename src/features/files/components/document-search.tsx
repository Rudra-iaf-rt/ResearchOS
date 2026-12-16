import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { API_V1_PREFIX } from "@/services/contracts";
import type { DocumentServerTarget } from "../document-api";

interface Match {
  documentId: string;
  runId: string;
  passageId: string;
  page: number;
  title: string;
  section: string | null;
  snippet: string;
  matchedTerms?: string[];
}

async function read<T>(target: DocumentServerTarget, path: string, signal: AbortSignal) {
  const response = await fetch(
    `${target.baseUrl}${API_V1_PREFIX}/workspaces/${encodeURIComponent(target.workspaceId)}/document-intelligence/${path}`,
    { signal, credentials: "include", headers: { "X-Workspace-Id": target.workspaceId } },
  );
  if (!response.ok) throw new Error("Document intelligence request failed.");
  return response.json() as Promise<T>;
}

export function DocumentSearch({ target }: { target: DocumentServerTarget }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [source, setSource] = useState<Match>();
  const search = useQuery({
    queryKey: ["document-search", target.workspaceId, query, offset],
    queryFn: ({ signal }) => read<{ items: Match[]; nextOffset: number | null }>(
      target, `search?q=${encodeURIComponent(query)}&offset=${offset}&limit=10`, signal,
    ),
    enabled: Boolean(query),
  });
  const page = useQuery({
    queryKey: ["document-search-source", target.workspaceId, source?.runId, source?.page],
    queryFn: ({ signal }) => {
      if (!source) throw new Error("Select a source page.");
      const path = `files/${encodeURIComponent(source.documentId)}/runs/${encodeURIComponent(source.runId)}`;
      return read<{ text: string }>(target, `${path}/pages/${source.page}`, signal);
    },
    enabled: Boolean(source),
  });
  return (
    <section aria-label="Search extracted documents" className="space-y-3 rounded-lg border p-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
        event.preventDefault();
        setSource(undefined);
        setOffset(0);
        setQuery(input.trim());
      }}>
        <label className="min-w-0 flex-1 text-sm font-medium">
          Search extracted documents
          <Input className="mt-1" maxLength={300} value={input}
            onChange={(event) => setInput(event.target.value)} />
        </label>
        <Button type="submit" disabled={!input.trim()}>Search documents</Button>
      </form>
      {search.isFetching && <p role="status">Searching documents…</p>}
      {search.isError && <p role="alert">Document search failed. Submit the search to retry.</p>}
      {search.data?.items.length === 0 && <p role="status">No matching passages.</p>}
      {search.data?.items.map((item) => (
        <article key={item.passageId} className="space-y-1 border-t pt-2 text-sm">
          <h3 className="font-medium">{item.title}</h3>
          <p>{item.snippet.split(/(\p{L}[\p{L}\p{N}_]*)/u).map((part, index) =>
            item.matchedTerms?.includes(part.toLocaleLowerCase())
              ? <mark key={index} className="rounded bg-yellow-200 text-slate-950">{part}</mark>
              : part,
          )}</p>
          <Button type="button" size="sm" variant="outline" onClick={() => setSource(item)}>
            Extracted page {item.page}
          </Button>
        </article>
      ))}
      {source && (
        <div className="space-y-1 rounded border p-2">
          <h3 className="font-medium">{source.title} · page {source.page}</h3>
          {page.isFetching && <p role="status">Loading page…</p>}
          {page.isError && <p role="alert">Source page could not be loaded.</p>}
          {page.data && <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words text-sm">
            {page.data.text}
          </pre>}
          <Button type="button" size="sm" variant="ghost" onClick={() => setSource(undefined)}>
            Close source page
          </Button>
        </div>
      )}
      {(offset > 0 || search.data?.nextOffset != null) && (
        <nav aria-label="Document search results" className="flex gap-2">
          <Button type="button" size="sm" disabled={offset === 0}
            onClick={() => setOffset((value) => Math.max(0, value - 10))}>Previous</Button>
          <Button type="button" size="sm" disabled={search.data?.nextOffset == null}
            onClick={() => setOffset(search.data?.nextOffset ?? 0)}>Next</Button>
        </nav>
      )}
    </section>
  );
}
