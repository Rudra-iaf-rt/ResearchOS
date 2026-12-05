import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Database,
  Loader2,
  Link2,
  RefreshCw,
  Unplug,
  Unlink,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { queryKeys } from "@/lib/query-keys";
import { projectsApi } from "@/features/projects/api";
import { integrationsApi } from "../api";
import type { IntegrationDefinition, SyncPreview } from "../types";
import { IntegrationStatusBadge } from "./integration-status";
import type {
  IntegrationConnection,
  IntegrationExternalRecord,
  IntegrationSyncJob,
  ProviderStatus,
} from "@/types";

function metadataSummary(metadata: Record<string, unknown>): string {
  const preferred = [
    "authors",
    "year",
    "journal",
    "mimeType",
    "sizeBytes",
    "lastModified",
    "defaultBranch",
    "commitSha",
    "organisation",
    "role",
  ];
  return preferred
    .map((key) => {
      const value = metadata[key];
      if (value === undefined || value === null || value === "") return null;
      return `${key}: ${String(value)}`;
    })
    .filter(Boolean)
    .slice(0, 4)
    .join(" · ");
}

export function ProviderManageDialog({
  definition,
  connection,
  status,
  open,
  onOpenChange,
  onDisconnect,
}: {
  definition: IntegrationDefinition;
  connection: IntegrationConnection;
  status: ProviderStatus;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDisconnect: () => void;
}) {
  const queryClient = useQueryClient();
  const [folderId, setFolderId] = useState<string>("");
  const [projectId, setProjectId] = useState<string>("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [unlinking, setUnlinking] = useState<IntegrationExternalRecord | null>(null);

  const projectsQuery = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectsApi.list,
    enabled: open,
  });

  const previewQuery = useQuery({
    queryKey: queryKeys.integrationPreview(
      definition.id,
      `${folderId || "all"}-${projectId || "none"}`,
    ),
    queryFn: () =>
      integrationsApi.previewSync(definition.id, {
        folderId: folderId || null,
        projectId: projectId || null,
      }),
    enabled: open && definition.id !== "slack",
    retry: false,
  });

  const externalQuery = useQuery({
    queryKey: queryKeys.externalRecords(definition.id),
    queryFn: () => integrationsApi.listExternalRecords(definition.id),
    enabled: open && definition.id === "github",
  });

  const preview = previewQuery.data;
  useEffect(() => {
    if (!preview) return;
    setSelected(
      new Set(
        preview.items
          .filter((item) => item.kind !== "repository")
          .map((item) => item.externalId),
      ),
    );
  }, [preview]);

  useEffect(() => {
    if (!open) {
      setFolderId("");
      setProjectId("");
      setSelected(new Set());
    }
  }, [open]);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.integrations });
    void queryClient.invalidateQueries({ queryKey: queryKeys.integrationsOverview });
    void queryClient.invalidateQueries({ queryKey: queryKeys.syncJobs(definition.id) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.externalRecords(definition.id) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    void queryClient.invalidateQueries({ queryKey: queryKeys.papers });
    void queryClient.invalidateQueries({ queryKey: queryKeys.files });
  };

  const notifySync = (job: IntegrationSyncJob) => {
    toast.success("Simulated integration action completed", {
      description: `${job.summary.created} created · ${job.summary.skipped} skipped · ${job.summary.failed} failed. No provider was contacted.`,
    });
    invalidate();
  };

  const importZotero = useMutation({
    mutationFn: () =>
      integrationsApi.importZotero({
        selection: [...selected],
        projectId: projectId || null,
        folderId: folderId || null,
      }),
    onSuccess: (result) => notifySync(result.syncJob),
    onError: (error: Error) =>
      toast.error("Zotero import failed", { description: error.message }),
  });

  const importOrcid = useMutation({
    mutationFn: () =>
      integrationsApi.importOrcid({
        selection: [...selected],
        projectId: projectId || null,
      }),
    onSuccess: notifySync,
    onError: (error: Error) =>
      toast.error("ORCID import failed", { description: error.message }),
  });

  const importDrive = useMutation({
    mutationFn: () =>
      integrationsApi.importDriveMetadata({
        selection: [...selected],
        projectId: projectId || null,
      }),
    onSuccess: notifySync,
    onError: (error: Error) =>
      toast.error("Drive import failed", { description: error.message }),
  });

  const linkRepository = useMutation({
    mutationFn: async (externalId: string) => {
      if (!projectId) throw new Error("Choose a project before linking a repository");
      return integrationsApi.linkRepository({ projectId, externalId });
    },
    onSuccess: (record) => {
      toast.success("Repository linked (demo)", {
        description: `${record.title} is now shown on the project page. No repository was cloned.`,
      });
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not link repository", { description: error.message }),
  });

  const unlink = useMutation({
    mutationFn: (id: string) => integrationsApi.unlinkExternalRecord(id),
    onSuccess: () => {
      toast.success("Repository link removed");
      setUnlinking(null);
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not remove link", { description: error.message }),
  });

  const configEntries = useMemo(
    () =>
      Object.entries(connection.data?.config ?? {}).filter(
        ([key]) => key !== "__secretLastFour",
      ),
    [connection],
  );

  const selectedFileCount = preview
    ? preview.items.filter(
        (item) =>
          selected.has(item.externalId) &&
          (definition.id === "google-drive" ? item.kind === "file" : true),
      ).length
    : 0;

  const linkedRepositories = (externalQuery.data ?? []).filter(
    (record) =>
      record.kind === "repository" &&
      (!projectId || record.projectId === projectId),
  );

  const itemLabel = (previewData: SyncPreview) =>
    previewData.items.length === 1 ? "record" : "records";

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle className="flex flex-wrap items-center gap-2">
              {definition.name}
              <IntegrationStatusBadge status={status} />
            </DialogTitle>
            <DialogDescription>
              {definition.demoNote}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 text-[12px]">
            <div className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-lg border border-border px-3 py-2">
                <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Account
                </p>
                <p className="truncate font-medium">{connection.accountLabel}</p>
              </div>
              <div className="rounded-lg border border-border px-3 py-2">
                <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Configuration
                </p>
                {configEntries.length === 0 ? (
                  <p className="text-muted-foreground">No stored fields</p>
                ) : (
                  <ul className="space-y-0.5">
                    {configEntries.map(([key, value]) => (
                      <li key={key} className="truncate">
                        <span className="text-muted-foreground">{key}:</span>{" "}
                        {value}
                      </li>
                    ))}
                    {connection.data?.secretLastFour && (
                      <li>
                        <span className="text-muted-foreground">secret:</span> ••••{" "}
                        {connection.data.secretLastFour}
                      </li>
                    )}
                  </ul>
                )}
              </div>
            </div>

            {definition.id === "slack" ? (
              <p className="rounded-lg border border-border bg-muted/30 px-3 py-3 text-muted-foreground">
                Slack delivery is not implemented in this phase. No channel is
                contacted and no network request is made.
              </p>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="flex items-center gap-1.5 font-medium">
                    <Database className="size-3.5" /> Demo preview
                  </p>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void previewQuery.refetch()}
                    disabled={previewQuery.isFetching}
                  >
                    {previewQuery.isFetching ? (
                      <Loader2 className="animate-spin" />
                    ) : (
                      <RefreshCw />
                    )}
                    Refresh preview
                  </Button>
                </div>

                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="preview-project">ResearchOS project</Label>
                    <Select value={projectId} onValueChange={setProjectId}>
                      <SelectTrigger id="preview-project">
                        <SelectValue placeholder="No project (workspace level)" />
                      </SelectTrigger>
                      <SelectContent>
                        {(projectsQuery.data ?? []).map((project) => (
                          <SelectItem key={project.id} value={project.id}>
                            {project.title}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  {definition.id === "zotero" && (
                    <div className="space-y-1">
                      <Label htmlFor="preview-collection">Collection</Label>
                      <Select
                        value={folderId || "all"}
                        onValueChange={(value) =>
                          setFolderId(value === "all" ? "" : value)
                        }
                      >
                        <SelectTrigger id="preview-collection">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="all">All collections</SelectItem>
                          {(preview?.collections ?? []).map((collection) => (
                            <SelectItem key={collection} value={collection}>
                              {collection}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  )}
                </div>

                {previewQuery.isLoading ? (
                  <Skeleton className="h-24 w-full" />
                ) : previewQuery.isError ? (
                  <p className="flex items-start gap-1.5 rounded-lg bg-destructive/10 px-3 py-2 text-destructive">
                    <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                    {previewQuery.error instanceof Error
                      ? previewQuery.error.message
                      : "Preview failed"}
                  </p>
                ) : preview ? (
                  <>
                    {preview.library && (
                      <div className="rounded-lg border border-border bg-muted/20 px-3 py-2">
                        <p className="font-medium">{preview.library.name}</p>
                        <p className="text-[11px] text-muted-foreground">
                          {preview.library.itemCount} items ·{" "}
                          {preview.library.collectionCount} collections
                        </p>
                      </div>
                    )}
                    {preview.warnings.length > 0 && (
                      <ul className="space-y-1 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                        {preview.warnings.map((warning) => (
                          <li key={warning} className="flex gap-1.5">
                            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                            {warning}
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
                      <ul className="divide-y divide-border">
                        {preview.items.map((item) => (
                          <li
                            key={item.externalId}
                            className="flex items-start gap-2 px-3 py-2"
                          >
                            {item.kind !== "repository" && (
                              <Checkbox
                                className="mt-0.5"
                                checked={selected.has(item.externalId)}
                                onCheckedChange={(next) =>
                                  setSelected((current) => {
                                    const copy = new Set(current);
                                    if (next) copy.add(item.externalId);
                                    else copy.delete(item.externalId);
                                    return copy;
                                  })
                                }
                                aria-label={`Select ${item.title}`}
                              />
                            )}
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <p className="truncate font-medium">{item.title}</p>
                                <Badge variant="outline" className="text-[9.5px]">
                                  {item.kind}
                                </Badge>
                                {item.duplicate && (
                                  <Badge variant="warning" className="text-[9.5px]">
                                    Duplicate · skipped by default
                                  </Badge>
                                )}
                                {item.collection && (
                                  <Badge variant="neutral" className="text-[9.5px]">
                                    {item.collection}
                                  </Badge>
                                )}
                              </div>
                              <p className="truncate text-[10.5px] text-muted-foreground">
                                {metadataSummary(item.metadata)}
                              </p>
                            </div>
                            {definition.id === "github" ? (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => linkRepository.mutate(item.externalId)}
                                disabled={!projectId || linkRepository.isPending}
                              >
                                <Link2 /> Link
                              </Button>
                            ) : item.sourceUrl ? (
                              <a
                                href={item.sourceUrl}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 text-[11px] text-teal-700 hover:underline dark:text-teal-300"
                              >
                                Open <ArrowUpRight className="size-3" />
                              </a>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {definition.id === "zotero" && (
                        <Button
                          onClick={() => importZotero.mutate()}
                          disabled={importZotero.isPending || selected.size === 0}
                        >
                          {importZotero.isPending && <Loader2 className="animate-spin" />}
                          Import {selected.size} Zotero {selected.size === 1 ? "item" : "items"}
                        </Button>
                      )}
                      {definition.id === "orcid" && (
                        <Button
                          onClick={() => importOrcid.mutate()}
                          disabled={importOrcid.isPending || selected.size === 0}
                        >
                          {importOrcid.isPending && <Loader2 className="animate-spin" />}
                          Store {selected.size} ORCID {selected.size === 1 ? "record" : "records"}
                        </Button>
                      )}
                      {definition.id === "google-drive" && (
                        <Button
                          onClick={() => importDrive.mutate()}
                          disabled={importDrive.isPending || selectedFileCount === 0}
                        >
                          {importDrive.isPending && <Loader2 className="animate-spin" />}
                          Import {selectedFileCount} file metadata
                        </Button>
                      )}
                      {definition.id === "github" && (
                        <p className="text-[11px] text-muted-foreground">
                          Choose a project, then link a repository. Metadata and a
                          commit reference are stored; no clone is performed.
                        </p>
                      )}
                      <span className="text-[10.5px] text-muted-foreground">
                        {preview.items.length} {itemLabel(preview)} in preview
                      </span>
                    </div>

                    {definition.id === "github" && linkedRepositories.length > 0 && (
                      <div className="rounded-lg border border-border px-3 py-2">
                        <p className="mb-1 flex items-center gap-1.5 font-medium">
                          <CheckCircle2 className="size-3.5" /> Linked repositories
                        </p>
                        <ul className="divide-y divide-border">
                          {linkedRepositories.map((record) => (
                            <li
                              key={record.id}
                              className="flex items-center justify-between gap-2 py-1.5"
                            >
                              <span className="min-w-0 truncate">{record.title}</span>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => setUnlinking(record)}
                              >
                                <Unlink /> Unlink
                              </Button>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </>
                ) : null}
              </div>
            )}

            <p className="text-[10.5px] text-muted-foreground">
              Status is shown as <strong>Connected (demo)</strong> because no
              provider account is linked. All previews and imports use bundled demo
              data.
            </p>
          </div>

          <DialogFooter className="sm:justify-between">
            <Button variant="destructive" onClick={onDisconnect}>
              <Unplug /> Disconnect
            </Button>
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={Boolean(unlinking)}
        onOpenChange={(next) => {
          if (!next) setUnlinking(null);
        }}
        title="Remove repository link?"
        description="The linked demo repository metadata will be removed from this workspace. No external repository is affected."
        confirmLabel="Remove link"
        onConfirm={async () => {
          if (unlinking) await unlink.mutateAsync(unlinking.id);
        }}
      />
    </>
  );
}
