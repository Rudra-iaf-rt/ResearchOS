import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CloudUpload, FileUp, Loader2, RotateCcw, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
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
import { Label } from "@/components/ui/label";
import { uid, formatBytes } from "@/lib/format";
import { fileKindMeta } from "@/lib/constants";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { projectsApi } from "@/features/projects/api";
import { filesApi } from "../api";
import {
  DocumentClientError,
  documentServerTarget,
  uploadDocumentToServer,
} from "../document-api";
import { inferFileKind } from "../lib";

interface UploadDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  defaultFolderId?: string | null;
  defaultProjectId?: string | null;
  /** Prefill the queue from a page-level drop. */
  initialFiles?: File[];
}

type QueueStatus = "queued" | "uploading" | "completed" | "failed";

interface UploadQueueItem {
  id: string;
  file: File;
  status: QueueStatus;
  progress: number;
  /** Reused on retry so the server replays instead of creating a duplicate. */
  idempotencyKey: string;
  error?: string;
  errorCode?: string | null;
  existingFileId?: string | null;
  retryable?: boolean;
  serverFileId?: string;
}

function createUploadId(): string {
  return uid("upload");
}

function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random()
    .toString(36)
    .slice(2)}`;
}

function queueItemFor(file: File): UploadQueueItem {
  return {
    id: createUploadId(),
    file,
    status: "queued",
    progress: 0,
    idempotencyKey: createIdempotencyKey(),
  };
}

export function UploadDialog({
  open,
  onOpenChange,
  defaultFolderId = null,
  defaultProjectId = null,
  initialFiles,
}: UploadDialogProps) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const queueRef = useRef<UploadQueueItem[]>([]);
  const uploadingRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const [queue, setQueueState] = useState<UploadQueueItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [folderId, setFolderId] = useState<string>(defaultFolderId ?? "root");
  const [projectId, setProjectId] = useState<string>(defaultProjectId ?? "none");

  const serverTarget = documentServerTarget();

  const { data: projects = [] } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectsApi.list,
    enabled: open,
  });
  const { data: folders = [] } = useQuery({
    queryKey: queryKeys.folders,
    queryFn: filesApi.folders,
    enabled: open,
  });

  const setQueue = (updater: UploadQueueItem[] | ((prev: UploadQueueItem[]) => UploadQueueItem[])) => {
    setQueueState((prev) => {
      const next = typeof updater === "function" ? updater(prev) : updater;
      queueRef.current = next;
      return next;
    });
  };

  useEffect(() => {
    if (!open) return;
    setFolderId(defaultFolderId ?? "root");
    setProjectId(defaultProjectId ?? "none");
    const seed = (initialFiles ?? []).filter(Boolean);
    const seen = new Set<string>();
    const seeded: UploadQueueItem[] = [];
    for (const file of seed) {
      const key = `${file.name}-${file.size}`;
      if (seen.has(key)) continue;
      seen.add(key);
      seeded.push(queueItemFor(file));
    }
    setQueueState(seeded);
    queueRef.current = seeded;
    uploadingRef.current = false;
    abortRef.current = null;
    setUploading(false);
    setDragging(false);
    // `initialFiles` is only consumed when the dialog opens.
  }, [open, defaultFolderId, defaultProjectId, initialFiles]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const updateItem = (id: string, patch: Partial<UploadQueueItem>) => {
    setQueue((prev) => prev.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  };

  const addFiles = (list: FileList | File[] | null) => {
    if (!list || uploadingRef.current) return;
    const next = Array.from(list);
    setQueue((current) => {
      const existing = new Set(current.map((item) => `${item.file.name}-${item.file.size}`));
      const added: UploadQueueItem[] = [];
      for (const file of next) {
        const key = `${file.name}-${file.size}`;
        if (existing.has(key)) continue;
        existing.add(key);
        added.push(queueItemFor(file));
      }
      return added.length === 0 ? current : [...current, ...added];
    });
  };

  const invalidateFiles = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.files });
    void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
  };

  const runUpload = async (ids: string[]) => {
    if (uploadingRef.current) return;
    const target = documentServerTarget();
    const wanted = new Set(ids);
    const pending = queueRef.current.filter((item) => wanted.has(item.id));
    if (pending.length === 0) return;

    uploadingRef.current = true;
    setUploading(true);
    const controller = new AbortController();
    abortRef.current = controller;
    const destinationFolder = folderId === "root" ? null : folderId;
    const destinationProject = projectId === "none" ? null : projectId;
    let completedCount = 0;
    let failedCount = 0;

    try {
      if (!target) {
        // Default local demo mode: metadata-only records, no binary upload.
        setQueue((prev) =>
          prev.map((item) =>
            wanted.has(item.id)
              ? {
                  ...item,
                  status: "uploading",
                  progress: 40,
                  error: undefined,
                  errorCode: null,
                  existingFileId: null,
                  retryable: undefined,
                }
              : item,
          ),
        );
        try {
          const created = await filesApi.upload(
            pending.map((item) => ({
              name: item.file.name,
              size: item.file.size,
              folderId: destinationFolder,
              projectId: destinationProject,
            })),
          );
          setQueue((prev) =>
            prev.map((item) =>
              wanted.has(item.id)
                ? { ...item, status: "completed", progress: 100, error: undefined }
                : item,
            ),
          );
          completedCount = created.length;
          invalidateFiles();
          toast.success(
            created.length === 1
              ? "File added to the demo workspace"
              : "Files added to the demo workspace",
            {
              description:
                "Metadata is saved in your browser. Binary contents are not uploaded to a server.",
            },
          );
          onOpenChange(false);
        } catch (error) {
          const message =
            error instanceof Error && error.message
              ? error.message
              : "Could not add the files.";
          setQueue((prev) =>
            prev.map((item) =>
              wanted.has(item.id)
                ? {
                    ...item,
                    status: "failed",
                    progress: 0,
                    error: message,
                    errorCode: "LOCAL_ERROR",
                    retryable: true,
                  }
                : item,
            ),
          );
          failedCount = pending.length;
          toast.error("Could not add the files", { description: message });
        }
        return;
      }

      // Server-backed mode: upload binaries one at a time with progress.
      for (const queued of pending) {
        if (!queueRef.current.some((item) => item.id === queued.id)) continue;
        if (controller.signal.aborted) {
          updateItem(queued.id, {
            status: "failed",
            progress: 0,
            error: "Upload cancelled. Retry to continue safely.",
            errorCode: "ABORTED",
            retryable: true,
            existingFileId: null,
          });
          failedCount += 1;
          continue;
        }
        updateItem(queued.id, {
          status: "uploading",
          progress: 0,
          error: undefined,
          errorCode: null,
          existingFileId: null,
          retryable: undefined,
        });
        try {
          const serverFile = await uploadDocumentToServer(
            queued.file,
            {
              folderId: destinationFolder,
              projectId: destinationProject,
            },
            {
              target,
              idempotencyKey: queued.idempotencyKey,
              signal: controller.signal,
              onProgress: (percent) => {
                const current = queueRef.current.find((item) => item.id === queued.id);
                if (current?.status === "uploading") {
                  updateItem(queued.id, { progress: percent });
                }
              },
            },
          );
          let mirrorWarning = false;
          try {
            await filesApi.mirrorServerFile(serverFile);
          } catch {
            mirrorWarning = true;
          }
          updateItem(queued.id, {
            status: "completed",
            progress: 100,
            error: undefined,
            errorCode: null,
            existingFileId: null,
            retryable: false,
            serverFileId: serverFile.id,
          });
          completedCount += 1;
          if (mirrorWarning) {
            toast.warning("Stored on the server, but the local file list could not be refreshed.");
          }
        } catch (error) {
          const failure =
            error instanceof DocumentClientError
              ? error
              : new DocumentClientError(
                  error instanceof Error && error.message
                    ? error.message
                    : "The upload failed.",
                  { code: "UNKNOWN_ERROR", retryable: true },
                );
          updateItem(queued.id, {
            status: "failed",
            progress: 0,
            error: failure.message,
            errorCode: failure.fieldCode ?? failure.code,
            existingFileId: failure.existingFileId,
            retryable: failure.retryable,
          });
          failedCount += 1;
        }
      }

      if (completedCount > 0) invalidateFiles();
      if (failedCount === 0 && completedCount > 0) {
        toast.success(
          completedCount === 1
            ? "File stored securely"
            : `${completedCount} files stored securely`,
          {
            description:
              "Validated and saved to workspace document storage. Contents are never executed.",
          },
        );
        onOpenChange(false);
      } else if (failedCount > 0) {
        toast.error(
          failedCount === 1 ? "1 file failed to upload" : `${failedCount} files failed to upload`,
          {
            description:
              "Failed uploads were not added to the workspace. Review the error and retry.",
          },
        );
      }
    } finally {
      uploadingRef.current = false;
      setUploading(false);
      if (abortRef.current === controller) abortRef.current = null;
    }
  };

  const handleOpenChange = (next: boolean) => {
    if (!next && uploadingRef.current) return;
    onOpenChange(next);
  };

  const queuedIds = useMemo(
    () => queue.filter((item) => item.status === "queued").map((item) => item.id),
    [queue],
  );
  const failedItems = useMemo(
    () => queue.filter((item) => item.status === "failed"),
    [queue],
  );
  const retryableFailedItems = useMemo(
    () => failedItems.filter((item) => item.retryable),
    [failedItems],
  );
  const queuedSize = useMemo(
    () =>
      queue
        .filter((item) => item.status === "queued")
        .reduce((sum, item) => sum + item.file.size, 0),
    [queue],
  );

  const statusLabel = (item: UploadQueueItem): { label: string; variant: "outline" | "info" | "success" | "warning" | "danger" } => {
    switch (item.status) {
      case "queued":
        return { label: "Queued", variant: "outline" };
      case "uploading":
        return {
          label: item.progress > 0 ? `Uploading ${item.progress}%` : "Uploading",
          variant: "info",
        };
      case "completed":
        return serverTarget
          ? { label: "Stored", variant: "success" }
          : { label: "Metadata only", variant: "warning" };
      default:
        return { label: "Failed", variant: "danger" };
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Upload research files</DialogTitle>
          <DialogDescription>
            Add datasets, manuscripts, figures, or protocols to this workspace.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div
            role="button"
            tabIndex={0}
            onClick={() => {
              if (!uploadingRef.current) inputRef.current?.click();
            }}
            onKeyDown={(event) => {
              if ((event.key === "Enter" || event.key === " ") && !uploadingRef.current) {
                event.preventDefault();
                inputRef.current?.click();
              }
            }}
            onDragOver={(event) => {
              event.preventDefault();
              if (!uploadingRef.current) setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              addFiles(event.dataTransfer.files);
            }}
            className={cn(
              "flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-9 text-center transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
              uploadingRef.current && "cursor-not-allowed opacity-60",
              dragging
                ? "border-teal-500 bg-teal-50/70 dark:bg-teal-500/10"
                : "border-border bg-muted/30 hover:border-teal-400 hover:bg-teal-50/40 dark:hover:bg-teal-500/5",
            )}
            aria-label="Choose files or drag and drop"
            aria-disabled={uploadingRef.current}
          >
            <div className="mb-3 flex size-11 items-center justify-center rounded-xl border border-border bg-card shadow-subtle">
              <CloudUpload className="size-5 text-teal-600 dark:text-teal-400" />
            </div>
            <p className="text-[13.5px] font-medium">
              Drop files here, or <span className="text-teal-700 dark:text-teal-300">browse</span>
            </p>
            <p className="mt-1 text-[11.5px] text-muted-foreground">
              {serverTarget
                ? "PDF, DOCX, TXT, CSV, JSON · up to 50 MB each · contents are validated, never executed"
                : "Any file type · metadata only · multiple files supported"}
            </p>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept={serverTarget ? ".pdf,.docx,.txt,.csv,.json" : undefined}
              className="sr-only"
              onChange={(event) => {
                addFiles(event.target.files);
                event.target.value = "";
              }}
            />
          </div>

          {queue.length > 0 && (
            <ul
              aria-label="Upload queue"
              className="max-h-64 space-y-2 overflow-y-auto pr-1 scrollbar-thin"
            >
              {queue.map((item) => {
                const badge = statusLabel(item);
                const kind = inferFileKind(item.file.name);
                return (
                  <li
                    key={item.id}
                    className={cn(
                      "rounded-lg border px-3 py-2",
                      item.status === "failed"
                        ? "border-rose-200 bg-rose-50/50 dark:border-rose-500/25 dark:bg-rose-500/5"
                        : "border-border bg-muted/30",
                    )}
                  >
                    <div className="flex items-start gap-3">
                      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md bg-card text-muted-foreground shadow-subtle">
                        {item.status === "completed" ? (
                          <CheckCircle2 className="size-4 text-emerald-600 dark:text-emerald-400" />
                        ) : (
                          <FileUp className="size-4" />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <p className="truncate text-[12.5px] font-medium">{item.file.name}</p>
                          <Badge variant={badge.variant} className="shrink-0">
                            {badge.label}
                          </Badge>
                        </div>
                        <p className="truncate text-[11px] text-muted-foreground">
                          {formatBytes(item.file.size)} · {item.file.type || "unknown type"} ·{" "}
                          {fileKindMeta[kind].label}
                        </p>
                        {item.status === "uploading" && (
                          <Progress
                            value={item.progress}
                            className="mt-1.5 h-1.5"
                            aria-label={`Upload progress for ${item.file.name}`}
                          />
                        )}
                        {item.status === "failed" && (
                          <div className="mt-1.5 text-[11px] leading-relaxed text-rose-700 dark:text-rose-300">
                            <p role="alert">{item.error ?? "Upload failed."}</p>
                            <div className="mt-1 flex flex-wrap items-center gap-2">
                              {item.retryable && (
                                <button
                                  type="button"
                                  onClick={() => void runUpload([item.id])}
                                  disabled={uploading}
                                  className="inline-flex items-center gap-1 font-medium underline underline-offset-2 disabled:opacity-50"
                                >
                                  <RotateCcw className="size-3" /> Retry
                                </button>
                              )}
                              {item.existingFileId && (
                                <a
                                  href={`/app/files?file=${encodeURIComponent(item.existingFileId)}`}
                                  onClick={() => onOpenChange(false)}
                                  className="font-medium underline underline-offset-2"
                                >
                                  View existing file
                                </a>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                      {(item.status === "queued" || item.status === "failed") && (
                        <button
                          type="button"
                          onClick={() =>
                            setQueue((current) => current.filter((row) => row.id !== item.id))
                          }
                          disabled={uploading}
                          className="rounded p-1 text-muted-foreground transition-colors hover:bg-card hover:text-foreground disabled:opacity-40"
                          aria-label={`Remove ${item.file.name}`}
                        >
                          <X className="size-3.5" />
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="upload-folder">Destination folder</Label>
              <Select value={folderId} onValueChange={setFolderId} disabled={uploading}>
                <SelectTrigger id="upload-folder">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="root">All files (root)</SelectItem>
                  {folders.map((folder) => (
                    <SelectItem key={folder.id} value={folder.id}>
                      {folder.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="upload-project">Associated project</Label>
              <Select value={projectId} onValueChange={setProjectId} disabled={uploading}>
                <SelectTrigger id="upload-project">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">No project</SelectItem>
                  {projects.map((project) => (
                    <SelectItem key={project.id} value={project.id}>
                      {project.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {serverTarget ? (
            <p className="rounded-lg bg-muted/60 px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
              <strong className="font-medium text-foreground">Document storage:</strong> files are
              uploaded as binaries, type- and size-checked, checksummed, and stored in
              workspace-scoped object storage. Contents are never executed. Failed uploads are not
              added to the workspace.
            </p>
          ) : (
            <p className="rounded-lg bg-muted/60 px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
              <strong className="font-medium text-foreground">Demo mode:</strong> uploads create
              metadata-only local file records for this prototype. Binary contents stay on your
              device and are never sent to a server.
            </p>
          )}
        </div>

        <DialogFooter className="gap-2 sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            {retryableFailedItems.length > 0 && !uploading && (
              <Button
                variant="outline"
                onClick={() =>
                  void runUpload(retryableFailedItems.map((item) => item.id))
                }
              >
                <RotateCcw className="size-4" />
                Retry failed ({retryableFailedItems.length})
              </Button>
            )}
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button
              variant="outline"
              onClick={() => {
                if (uploadingRef.current) abortRef.current?.abort();
                else onOpenChange(false);
              }}
            >
              {uploading ? "Cancel upload" : "Cancel"}
            </Button>
            <Button
              onClick={() => void runUpload(queuedIds)}
              disabled={queuedIds.length === 0 || uploading}
            >
              {uploading ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <CloudUpload className="size-4" />
              )}
              {uploading
                ? "Uploading…"
                : queuedIds.length > 0
                  ? serverTarget
                    ? `Upload ${queuedIds.length} file${queuedIds.length === 1 ? "" : "s"} · ${formatBytes(queuedSize)}`
                    : `Add ${queuedIds.length} file${queuedIds.length === 1 ? "" : "s"} · ${formatBytes(queuedSize)}`
                  : "Select files"}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
