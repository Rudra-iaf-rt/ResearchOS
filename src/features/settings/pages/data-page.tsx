import { useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  FileJson,
  FileSpreadsheet,
  FileText,
  History,
  Loader2,
  RotateCcw,
  ShieldCheck,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { SectionCard } from "@/components/shared/section-card";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { downloadBlob, formatDate } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { usePermissions } from "@/services/identity/use-identity";
import {
  createBackup,
  createExport,
  listBackupManifests,
  listExportJobs,
  previewRestore,
  restoreBackup,
  type ExportResult,
  type RestorePreview,
} from "../data-api";
import type { ExportFormat, ExportScope } from "@/types";

const scopeOptions: Array<{ value: ExportScope; label: string; description: string }> = [
  { value: "workspace", label: "Entire workspace", description: "All supported research collections." },
  { value: "project", label: "Individual project", description: "One project and its linked records." },
  { value: "library", label: "Research library", description: "Papers and reference metadata." },
  { value: "notebook", label: "Research notebooks", description: "Notebooks and entries." },
  { value: "experiments", label: "Experiments and runs", description: "Experiments with their runs." },
  { value: "hypotheses", label: "Hypotheses and evidence", description: "Hypotheses with linked evidence." },
  { value: "decisions", label: "Decisions", description: "Research decision records." },
  { value: "snapshots", label: "Snapshots", description: "Versioned snapshots." },
  { value: "comments", label: "Comments and reviews", description: "Comments and review requests." },
  { value: "files", label: "Files metadata", description: "File metadata only; binaries are never included." },
  { value: "activity", label: "Activity and research logs", description: "Activity events and research log entries." },
];

const formatOptions: Array<{ value: ExportFormat; label: string; icon: typeof FileJson }> = [
  { value: "json", label: "JSON workspace export", icon: FileJson },
  { value: "csv", label: "CSV research library", icon: FileSpreadsheet },
  { value: "bibtex", label: "BibTeX publications", icon: FileText },
  { value: "markdown", label: "Markdown notebooks", icon: FileText },
];

export function DataPage() {
  const queryClient = useQueryClient();
  const { can } = usePermissions();
  const canExport = can("data:export");
  const canRestore = can("data:restore");
  const [scope, setScope] = useState<ExportScope>("workspace");
  const [format, setFormat] = useState<ExportFormat>("json");
  const [projectId, setProjectId] = useState<string>("");
  const [searchParams] = useSearchParams();
  const initialTab = searchParams.get("tab");
  const [tab, setTab] = useState(
    initialTab === "backup" || initialTab === "restore" || initialTab === "history"
      ? initialTab
      : "export",
  );
  const [restorePreview, setRestorePreview] = useState<RestorePreview | null>(null);
  const [restoreText, setRestoreText] = useState<string>("");
  const [restoreStrategy, setRestoreStrategy] = useState<"merge" | "clean" | null>(null);
  const [confirmClean, setConfirmClean] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const projectsQuery = useQuery({
    queryKey: queryKeys.projects,
    queryFn: async () => {
      const module = await import("@/features/projects/api");
      return module.projectsApi.list();
    },
  });

  const exportsQuery = useQuery({
    queryKey: queryKeys.exportJobs,
    queryFn: listExportJobs,
  });

  const manifestsQuery = useQuery({
    queryKey: queryKeys.backupManifests,
    queryFn: listBackupManifests,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.exportJobs });
    void queryClient.invalidateQueries({ queryKey: queryKeys.backupManifests });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    void queryClient.invalidateQueries({ queryKey: queryKeys.papers });
    void queryClient.invalidateQueries({ queryKey: queryKeys.files });
  };

  const handleResult = (result: ExportResult) => {
    downloadBlob(result.content, result.fileName, result.mimeType);
    toast.success("Export ready", {
      description: `${result.fileName} contains ${Object.values(result.job.recordCounts).reduce<number>((sum, value) => sum + (value ?? 0), 0)} records.`,
    });
  };

  const exportMutation = useMutation({
    mutationFn: () =>
      createExport({
        scope,
        format,
        projectId: scope === "project" ? projectId : null,
      }),
    onSuccess: (result) => {
      handleResult(result);
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Export failed", { description: error.message }),
  });

  const backupMutation = useMutation({
    mutationFn: () => createBackup(),
    onSuccess: (result) => {
      handleResult(result);
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Backup failed", { description: error.message }),
  });

  const restoreMutation = useMutation({
    mutationFn: ({ text, strategy }: { text: string; strategy: "merge" | "clean" }) =>
      restoreBackup(text, strategy),
    onSuccess: (result) => {
      toast.success(
        result.strategy === "clean" ? "Clean restore completed" : "Backup merged",
        {
          description: `${result.imported} records restored. Existing records were not reset silently.`,
        },
      );
      setRestorePreview(null);
      setRestoreText("");
      setRestoreStrategy(null);
      setConfirmClean(false);
      void queryClient.invalidateQueries();
    },
    onError: (error: Error) =>
      toast.error("Restore failed", {
        description: `${error.message} Existing records were left unchanged.`,
      }),
  });

  const exportIsIncompatible =
    (format === "csv" || format === "bibtex") &&
    scope !== "library" &&
    scope !== "workspace" &&
    scope !== "project";
  const markdownUnsupported =
    format === "markdown" && scope !== "workspace" && scope !== "project";
  const requiresProject = scope === "project" && !projectId;

  const restoreSummary = useMemo(() => {
    if (!restorePreview) return null;
    return restorePreview.collections.filter((item) => item.incoming > 0);
  }, [restorePreview]);

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    if (!file.name.endsWith(".json")) {
      toast.error("Choose a ResearchOS JSON backup");
      return;
    }
    try {
      const text = await file.text();
      const preview = await previewRestore(text);
      setRestoreText(text);
      setRestorePreview(preview);
    } catch (error) {
      toast.error("Backup could not be read", {
        description: error instanceof Error ? error.message : "Unknown file error",
      });
      setRestorePreview(null);
      setRestoreText("");
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Settings"
        title="Data & exports"
        description="Export research data, create verified local backups, and restore a backup without silently resetting your workspace."
        actions={
          <Badge variant="teal" className="h-6">
            Local demo · no cloud upload
          </Badge>
        }
      />

      <div className="flex items-start gap-2 rounded-xl border border-indigo-200/70 bg-indigo-50/70 px-4 py-3 text-[12px] leading-relaxed text-indigo-900 dark:border-indigo-500/20 dark:bg-indigo-500/10 dark:text-indigo-200">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" />
        <p>
          Exports are generated in this browser. File exports contain{" "}
          <strong>metadata only</strong>; binary file contents are never included.
          Backup checksums check integrity, not authenticity.
        </p>
      </div>

      {!canExport ? (
        <SectionCard title="Export is restricted">
          <p className="text-[12.5px] text-muted-foreground">
            Your workspace role does not include the <code>data:export</code>{" "}
            permission. Ask an owner or admin to export or restore data.
          </p>
        </SectionCard>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <div className="-mx-4 overflow-x-auto px-4 pb-1 scrollbar-thin sm:mx-0 sm:px-0">
            <TabsList className="h-auto w-max min-w-full justify-start gap-1 bg-muted p-1">
              <TabsTrigger value="export" className="gap-1.5 px-3 py-1.5">
                <Download className="size-3.5" /> Export
              </TabsTrigger>
              <TabsTrigger value="backup" className="gap-1.5 px-3 py-1.5">
                <Database className="size-3.5" /> Backup
              </TabsTrigger>
              <TabsTrigger value="restore" className="gap-1.5 px-3 py-1.5">
                <Upload className="size-3.5" /> Restore
              </TabsTrigger>
              <TabsTrigger value="history" className="gap-1.5 px-3 py-1.5">
                <History className="size-3.5" /> History
              </TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="export" className="mt-4 space-y-4">
            <SectionCard
              title="Export research data"
              description="Choose a scope and format. Scopes without matching records are rejected rather than producing an empty file."
            >
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="export-scope">Scope</Label>
                  <Select
                    value={scope}
                    onValueChange={(value) => setScope(value as ExportScope)}
                  >
                    <SelectTrigger id="export-scope">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {scopeOptions.map((option) => (
                        <SelectItem key={option.value} value={option.value}>
                          {option.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <p className="text-[11px] text-muted-foreground">
                    {scopeOptions.find((option) => option.value === scope)?.description}
                  </p>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="export-format">Format</Label>
                  <Select
                    value={format}
                    onValueChange={(value) => setFormat(value as ExportFormat)}
                  >
                    <SelectTrigger id="export-format">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {formatOptions.map((option) => {
                        const Icon = option.icon;
                        return (
                          <SelectItem key={option.value} value={option.value}>
                            <span className="flex items-center gap-2">
                              <Icon className="size-3.5" /> {option.label}
                            </span>
                          </SelectItem>
                        );
                      })}
                    </SelectContent>
                  </Select>
                </div>
                {scope === "project" && (
                  <div className="space-y-1.5 lg:col-span-2">
                    <Label htmlFor="export-project">Project</Label>
                    <Select value={projectId} onValueChange={setProjectId}>
                      <SelectTrigger id="export-project">
                        <SelectValue placeholder="Choose a project" />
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
                )}
              </div>

              {(exportIsIncompatible || markdownUnsupported) && (
                <p className="mt-3 flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-[11.5px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                  <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                  {exportIsIncompatible
                    ? "CSV and BibTeX exports contain research library papers. Choose the library, project, or workspace scope."
                    : "Markdown exports contain notebooks. Choose the notebook, project, or workspace scope."}
                </p>
              )}

              <div className="mt-4 flex flex-wrap items-center gap-2">
                <Button
                  onClick={() => exportMutation.mutate()}
                  disabled={
                    exportMutation.isPending ||
                    requiresProject ||
                    exportIsIncompatible ||
                    markdownUnsupported
                  }
                >
                  {exportMutation.isPending ? (
                    <Loader2 className="animate-spin" />
                  ) : (
                    <Download />
                  )}
                  Export {format.toUpperCase()}
                </Button>
                <p className="text-[11px] text-muted-foreground">
                  Files are generated locally. Nothing is uploaded.
                </p>
              </div>
            </SectionCard>

            <SectionCard
              title="What each format contains"
              description="Exports never include credentials, tokens, or binary file content."
            >
              <dl className="grid gap-3 text-[12px] sm:grid-cols-2">
                <div className="rounded-lg border border-border px-3 py-2">
                  <dt className="font-medium">JSON</dt>
                  <dd className="text-muted-foreground">
                    Versioned envelope with a manifest, record counts, and a SHA-256
                    checksum over the payload.
                  </dd>
                </div>
                <div className="rounded-lg border border-border px-3 py-2">
                  <dt className="font-medium">CSV</dt>
                  <dd className="text-muted-foreground">
                    Research library rows: title, authors, year, journal, DOI, tags,
                    project, read status, and added date.
                  </dd>
                </div>
                <div className="rounded-lg border border-border px-3 py-2">
                  <dt className="font-medium">BibTeX</dt>
                  <dd className="text-muted-foreground">
                    Publication entries generated from library metadata.
                  </dd>
                </div>
                <div className="rounded-lg border border-border px-3 py-2">
                  <dt className="font-medium">Markdown</dt>
                  <dd className="text-muted-foreground">
                    Notebook titles, descriptions, and plain-text entry content.
                  </dd>
                </div>
              </dl>
            </SectionCard>
          </TabsContent>

          <TabsContent value="backup" className="mt-4 space-y-4">
            <SectionCard
              title="Create a workspace backup"
              description="A backup is a JSON export with a versioned manifest, record counts, and a SHA-256 checksum."
            >
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted/25 px-4 py-3">
                <div>
                  <p className="text-[12.5px] font-medium">Full workspace backup</p>
                  <p className="text-[11px] text-muted-foreground">
                    Includes projects, tasks, notebooks, library, files metadata,
                    reasoning records, comments, activity, and research logs.
                  </p>
                </div>
                <Button onClick={() => backupMutation.mutate()} disabled={backupMutation.isPending}>
                  {backupMutation.isPending ? (
                    <Loader2 className="animate-spin" />
                  ) : (
                    <Database />
                  )}
                  Create backup
                </Button>
              </div>
              <dl className="mt-3 grid gap-2 text-[11.5px] text-muted-foreground sm:grid-cols-3">
                <div className="rounded-md border border-border px-2.5 py-2">
                  <dt className="font-medium text-foreground/80">Schema version</dt>
                  <dd>v8, additive over earlier versions</dd>
                </div>
                <div className="rounded-md border border-border px-2.5 py-2">
                  <dt className="font-medium text-foreground/80">Checksum</dt>
                  <dd>SHA-256 over the payload</dd>
                </div>
                <div className="rounded-md border border-border px-2.5 py-2">
                  <dt className="font-medium text-foreground/80">Secrets</dt>
                  <dd>Never exported</dd>
                </div>
              </dl>
            </SectionCard>

            <SectionCard
              title="Recent backup manifests"
              description="Manifests are stored locally after each backup."
            >
              {manifestsQuery.isLoading ? (
                <Skeleton className="h-16 w-full" />
              ) : (manifestsQuery.data ?? []).length === 0 ? (
                <p className="text-[12px] text-muted-foreground">
                  No backups yet. Create one to store a manifest.
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {(manifestsQuery.data ?? []).slice(0, 8).map((manifest) => (
                    <li key={manifest.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-[12px]">
                      <div className="min-w-0">
                        <p className="truncate font-medium">{manifest.fileName}</p>
                        <p className="text-[11px] text-muted-foreground">
                          {formatDate(manifest.createdAt)} · v{manifest.schemaVersion} ·{" "}
                          {Object.values(manifest.recordCounts).reduce<number>(
                            (sum, value) => sum + (value ?? 0),
                            0,
                          )}{" "}
                          records · {manifest.checksum.slice(0, 12)}…
                        </p>
                      </div>
                      <Badge variant="outline">SHA-256</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </SectionCard>
          </TabsContent>

          <TabsContent value="restore" className="mt-4 space-y-4">
            {!canRestore ? (
              <SectionCard title="Restore is restricted">
                <p className="text-[12.5px] text-muted-foreground">
                  Your workspace role does not include the{" "}
                  <code>data:restore</code> permission. Ask an owner or admin to
                  restore a backup.
                </p>
              </SectionCard>
            ) : (
            <SectionCard
              title="Restore a backup"
              description="Validate the schema and checksum, preview counts and collisions, then choose merge or a clean restore."
            >
              <input
                ref={fileInput}
                type="file"
                accept="application/json,.json"
                className="sr-only"
                onChange={(event) => void handleFile(event.target.files?.[0])}
              />
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="outline" onClick={() => fileInput.current?.click()}>
                  <Upload /> Choose backup JSON
                </Button>
                <p className="text-[11px] text-muted-foreground">
                  The checksum is verified before any record is changed.
                </p>
              </div>

              {restorePreview && (
                <div className="mt-4 space-y-3">
                  <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[11.5px] text-emerald-800 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-300">
                    <CheckCircle2 className="mt-0.5 size-3.5 shrink-0" />
                    <p>
                      Checksum verified. Schema v{restorePreview.schemaVersion} ·
                      created by app v{restorePreview.appVersion} ·{" "}
                      {restorePreview.totalRecords} records.
                    </p>
                  </div>
                  <div className="grid gap-2 text-[11.5px] sm:grid-cols-3">
                    <div className="rounded-md border border-border px-2.5 py-2">
                      <p className="text-muted-foreground">Records</p>
                      <p className="text-[14px] font-semibold">{restorePreview.totalRecords}</p>
                    </div>
                    <div className="rounded-md border border-border px-2.5 py-2">
                      <p className="text-muted-foreground">ID collisions</p>
                      <p className="text-[14px] font-semibold">{restorePreview.collisionCount}</p>
                    </div>
                    <div className="rounded-md border border-border px-2.5 py-2">
                      <p className="text-muted-foreground">Possible paper duplicates</p>
                      <p className="text-[14px] font-semibold">{restorePreview.duplicatePapers}</p>
                    </div>
                  </div>
                  {restoreSummary && restoreSummary.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {restoreSummary.map((item) => (
                        <Badge key={item.name} variant="outline">
                          {item.name}: {item.incoming}
                          {item.collisions > 0 ? ` (${item.collisions} collide)` : ""}
                        </Badge>
                      ))}
                    </div>
                  )}
                  {restorePreview.warnings.length > 0 && (
                    <ul className="space-y-1 rounded-lg bg-amber-50 px-3 py-2 text-[11.5px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                      {restorePreview.warnings.map((warning) => (
                        <li key={warning} className="flex gap-1.5">
                          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                          {warning}
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <Button
                      onClick={() => {
                        setRestoreStrategy("merge");
                        restoreMutation.mutate({ text: restoreText, strategy: "merge" });
                      }}
                      disabled={restoreMutation.isPending}
                    >
                      {restoreMutation.isPending && restoreStrategy === "merge" ? (
                        <Loader2 className="animate-spin" />
                      ) : (
                        <RotateCcw />
                      )}
                      Merge into workspace
                    </Button>
                    <Button
                      variant="destructive"
                      onClick={() => setConfirmClean(true)}
                      disabled={restoreMutation.isPending}
                    >
                      Clean restore
                    </Button>
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Merge keeps existing records and assigns new IDs to colliding
                    incoming records. Clean restore replaces the exported collections
                    only after explicit confirmation, keeps the active workspace, and
                    remaps incoming records into it.
                  </p>
                </div>
              )}
            </SectionCard>
            )}
          </TabsContent>

          <TabsContent value="history" className="mt-4 space-y-4">
            <SectionCard title="Export history" description="Local export jobs created in this workspace.">
              {exportsQuery.isLoading ? (
                <Skeleton className="h-20 w-full" />
              ) : (exportsQuery.data ?? []).length === 0 ? (
                <p className="text-[12px] text-muted-foreground">
                  No exports yet.
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {(exportsQuery.data ?? []).map((job) => (
                    <li key={job.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-[12px]">
                      <div className="min-w-0">
                        <p className="truncate font-medium">{job.fileName}</p>
                        <p className="text-[11px] text-muted-foreground">
                          {formatDate(job.createdAt)} · {job.scope} · {job.format.toUpperCase()} ·{" "}
                          {job.bytes} bytes · {job.checksum.slice(0, 10)}…
                        </p>
                      </div>
                      <Badge variant="outline">{job.includedCollections.length} collections</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </SectionCard>
          </TabsContent>
        </Tabs>
      )}

      <ConfirmDialog
        open={confirmClean}
        onOpenChange={setConfirmClean}
        title="Replace exported collections with this backup?"
        description="Clean restore validates the backup, then replaces the backed-up collections with its contents, remapping incoming records into the active workspace. Workspace, profile, preferences, integrations, and API keys are kept. This cannot be undone."
        confirmLabel="Clean restore"
        onConfirm={async () => {
          setRestoreStrategy("clean");
          await restoreMutation.mutateAsync({ text: restoreText, strategy: "clean" });
        }}
      />
    </div>
  );
}
