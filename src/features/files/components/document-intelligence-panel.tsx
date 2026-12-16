import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { API_V1_PREFIX } from "@/services/contracts";
import type { ResearchFile } from "@/types";
import { documentServerTarget, fetchDocumentDownload } from "../document-api";

interface ProcessingRun {
  id: string;
  version: number;
  current: boolean;
  status: string;
  pageCount: number;
  errorMessage: string | null;
}

interface ExtractedPage {
  text: string;
  extractionMethod: string;
  ocrError: string | null;
}

interface Metadata {
  title: string | null;
  authors: string[];
  doi: string | null;
}

async function request<T>(file: ResearchFile, suffix: string, init: RequestInit = {}): Promise<T> {
  const target = documentServerTarget();
  if (!target) throw new Error("Document intelligence requires a server connection.");
  const route = `/workspaces/${encodeURIComponent(target.workspaceId)}/document-intelligence`;
  const result = await fetch(
    `${target.baseUrl}${API_V1_PREFIX}${route}/files/${encodeURIComponent(file.id)}/${suffix}`,
    {
      credentials: "include",
      ...init,
      headers: {
        "X-Workspace-Id": target.workspaceId,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
      },
    },
  );
  if (!result.ok) throw new Error(`Document request failed (${result.status}).`);
  return result.json() as Promise<T>;
}

export function DocumentIntelligencePanel({ file }: { file: ResearchFile }) {
  const [opened, setOpened] = useState(false);
  return (
    <details onToggle={(event) => setOpened(event.currentTarget.open)}>
      <summary className="cursor-pointer text-sm font-medium">Document intelligence</summary>
      {opened && <DocumentIntelligenceContent file={file} />}
    </details>
  );
}

function DocumentIntelligenceContent({ file }: { file: ResearchFile }) {
  const [page, setPage] = useState(1);
  const [metadataDraft, setMetadataDraft] = useState<{ title: string; doi: string }>();
  const [runId, setRunId] = useState<string>();
  const [originalUrl, setOriginalUrl] = useState<string>();
  useEffect(() => () => {
    if (originalUrl) URL.revokeObjectURL(originalUrl);
  }, [originalUrl]);
  const previewOriginal = useMutation({
    mutationFn: async () => {
      const original = await fetchDocumentDownload(file, { verifyChecksum: true });
      if (original.contentType !== "application/pdf") {
        throw new Error("The original file could not be verified as a PDF.");
      }
      return URL.createObjectURL(original.blob);
    },
    onSuccess: setOriginalUrl,
  });
  const workspace = documentServerTarget()?.workspaceId;
  const key = ["document-intelligence", workspace, file.id];
  const runs = useQuery({
    queryKey: [...key, "runs"],
    queryFn: ({ signal }) => request<ProcessingRun[]>(file, "runs", { signal }),
  });
  const active = runs.data?.find((run) => run.id === runId)
    ?? runs.data?.find((run) => run.current);
  const metadata = useQuery({
    queryKey: [...key, "metadata", runs.data?.[0]?.id],
    queryFn: ({ signal }) => request<Metadata>(file, "metadata", { signal }),
    enabled: Boolean(runs.data?.some((run) => run.current)),
  });
  const saveMetadata = useMutation({
    mutationFn: (draft: { title: string; doi: string }) => request<Metadata>(file, "metadata", {
      method: "PATCH",
      body: JSON.stringify(draft),
    }),
    onSuccess: () => {
      setMetadataDraft(undefined);
      void metadata.refetch();
    },
  });
  const extracted = useQuery({
    queryKey: [...key, "page", active?.id, page],
    queryFn: ({ signal }) =>
      request<ExtractedPage>(file, `runs/${active?.id}/pages/${page}`, { signal }),
    enabled: Boolean(active?.pageCount),
  });
  const process = useMutation({
    mutationFn: () => request<ProcessingRun>(file, "runs", { method: "POST" }),
    onSuccess: () => {
      setPage(1);
      setRunId(undefined);
      void runs.refetch();
    },
  });

  return (
    <section aria-label="Document intelligence" className="space-y-3 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-medium">Extracted content</h3>
        <Button type="button" size="sm" onClick={() => process.mutate()} disabled={process.isPending}>
          {process.isPending ? "Processing…" : runs.data?.length ? "Process again" : "Process document"}
        </Button>
      </div>
      {runs.isError && <p role="alert">Processing history could not be loaded.</p>}
      {process.isError && <p role="alert">{process.error.message}</p>}
      {runs.data?.[0]?.errorMessage && <p role="alert">{runs.data[0].errorMessage}</p>}
      {metadata.data && (
        <dl className="text-sm">
          <dt className="font-medium">Title</dt>
          <dd>{metadata.data.title ?? "Unavailable"}</dd>
          {metadata.data.authors.length > 0 && <><dt>Authors</dt><dd>{metadata.data.authors.join(", ")}</dd></>}
          {metadata.data.doi && <><dt>DOI</dt><dd>{metadata.data.doi}</dd></>}
        </dl>
      )}
      {metadata.data && !metadataDraft && (
        <Button type="button" size="sm" variant="outline" onClick={() => setMetadataDraft({
          title: metadata.data?.title ?? "",
          doi: metadata.data?.doi ?? "",
        })}>Edit metadata</Button>
      )}
      {metadataDraft && (
        <form className="space-y-2" onSubmit={(event) => {
          event.preventDefault();
          saveMetadata.mutate(metadataDraft);
        }}>
          <label className="block text-sm">Title
            <Input value={metadataDraft.title} maxLength={1000}
              onChange={(event) => setMetadataDraft({ ...metadataDraft, title: event.target.value })} />
          </label>
          <label className="block text-sm">DOI
            <Input value={metadataDraft.doi} maxLength={300}
              onChange={(event) => setMetadataDraft({ ...metadataDraft, doi: event.target.value })} />
          </label>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={saveMetadata.isPending}>Save metadata</Button>
            <Button type="button" size="sm" variant="ghost"
              onClick={() => setMetadataDraft(undefined)}>Cancel</Button>
          </div>
          {saveMetadata.isError && <p role="alert">{saveMetadata.error.message}</p>}
        </form>
      )}
      {Boolean(runs.data?.length) && (
        <label className="block text-sm">
          Processing version
          <select
            className="ml-2 max-w-full rounded border bg-background p-1"
            value={active?.id ?? ""}
            onChange={(event) => { setRunId(event.target.value); setPage(1); }}
          >
            {!active && <option value="">Select a version</option>}
            {runs.data?.map((run) => (
              <option key={run.id} value={run.id}>
                {run.version} · {run.status.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </label>
      )}
      {active && active.pageCount > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Button type="button" size="sm" variant="outline" disabled={page <= 1}
            onClick={() => setPage((value) => value - 1)}>Previous page</Button>
          <span aria-live="polite">Page {page} of {active.pageCount}</span>
          <Button type="button" size="sm" variant="outline" disabled={page >= active.pageCount}
            onClick={() => setPage((value) => value + 1)}>Next page</Button>
        </div>
      )}
      {active && active.pageCount > 0 && file.kind === "pdf" && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {originalUrl ? (
            <a className="underline" href={`${originalUrl}#page=${page}`}
              target="_blank" rel="noopener noreferrer">Open original PDF at page {page}</a>
          ) : (
            <Button type="button" size="sm" variant="outline"
              disabled={previewOriginal.isPending} onClick={() => previewOriginal.mutate()}>
              {previewOriginal.isPending ? "Loading original PDF…" : "Load original PDF"}
            </Button>
          )}
          {previewOriginal.isError && <p role="alert">{previewOriginal.error.message}</p>}
        </div>
      )}
      {extracted.isError && <p role="alert">Extracted page could not be loaded.</p>}
      {extracted.data && (
        <>
          <p className="text-sm text-muted-foreground">{extracted.data.extractionMethod}</p>
          {extracted.data.ocrError && <p className="text-sm">{extracted.data.ocrError}</p>}
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words text-sm">
            {extracted.data.text || "No text extracted from this page."}
          </pre>
        </>
      )}
    </section>
  );
}
