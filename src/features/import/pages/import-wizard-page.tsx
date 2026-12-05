import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Database,
  FileJson,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  History,
  Loader2,
  RefreshCw,
  Upload,
  X,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { SectionCard } from "@/components/shared/section-card";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { formatBytes, formatDate, fromNow } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { projectsApi } from "@/features/projects/api";
import {
  defaultMapping,
  demoZoteroRecords,
  importApi,
  importTargetFields,
  parseBibTeX,
  parseCSV,
  parseJSON,
  parseResearchOSExport,
  toImportRecords,
  type ParsedSourceRecord,
} from "../api";
import type { ValidationResult } from "../lib/mapping";
import type { ImportSource, ImportSummary } from "@/types";

const steps = [
  { id: 1, label: "Source" },
  { id: 2, label: "Upload" },
  { id: 3, label: "Map" },
  { id: 4, label: "Review" },
  { id: 5, label: "Import" },
] as const;

const sources: Array<{
  id: ImportSource;
  title: string;
  description: string;
  icon: typeof Database;
  badge: string;
  tone: "success" | "info" | "warning" | "neutral";
}> = [
  {
    id: "bibtex",
    title: "BibTeX file",
    description:
      "Parse a real .bib file locally, including braced fields and nested braces.",
    icon: FileText,
    badge: "Real local parsing",
    tone: "success",
  },
  {
    id: "csv",
    title: "CSV file",
    description:
      "Parse a real .csv export with quoted fields and CRLF line endings.",
    icon: FileSpreadsheet,
    badge: "Real local parsing",
    tone: "success",
  },
  {
    id: "json",
    title: "JSON file",
    description:
      "Parse an array of records or a common container such as papers, items, or records.",
    icon: FileJson,
    badge: "Real local parsing",
    tone: "success",
  },
  {
    id: "researchos",
    title: "ResearchOS export",
    description:
      "Re-import a ResearchOS JSON export, including a previously generated backup.",
    icon: Database,
    badge: "Round-trip",
    tone: "success",
  },
  {
    id: "zotero",
    title: "Zotero",
    description:
      "Explore the import flow with a clearly labeled demo dataset. No connector or OAuth.",
    icon: Database,
    badge: "Demo connector",
    tone: "warning",
  },
  {
    id: "folder",
    title: "Folder upload",
    description:
      "Read supported file names and sizes. Binary contents are not imported.",
    icon: FolderOpen,
    badge: "Metadata only",
    tone: "info",
  },
];

const MAX_FILE_BYTES = 2 * 1024 * 1024;

const statusTone: Record<
  string,
  "success" | "danger" | "warning" | "neutral" | "info"
> = {
  valid: "success",
  invalid: "danger",
  duplicate: "warning",
  imported: "success",
  skipped: "neutral",
  failed: "danger",
  ready: "info",
  importing: "warning",
  completed: "success",
  cancelled: "neutral",
};

export function ImportWizardPage() {
  const queryClient = useQueryClient();
  const folderInputRef = useRef<HTMLInputElement>(null);

  const [step, setStep] = useState(1);
  const [source, setSource] = useState<ImportSource | null>(null);
  const [fileName, setFileName] = useState("");
  const [fileSize, setFileSize] = useState(0);
  const [parsed, setParsed] = useState<{
    records: ParsedSourceRecord[];
    errors: string[];
    columns: string[];
  } | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [projectId, setProjectId] = useState<string | null>(null);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [overwriteDuplicates, setOverwriteDuplicates] = useState(false);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [progress, setProgress] = useState({ processed: 0, total: 0 });
  const [jobId, setJobId] = useState<string | null>(null);
  const [summary, setSummary] = useState<ImportSummary | null>(null);
  const [dragActive, setDragActive] = useState(false);

  const { data: projects = [] } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectsApi.list,
  });

  const { data: history = [], isLoading: historyLoading } = useQuery({
    queryKey: queryKeys.importJobs,
    queryFn: importApi.listImportHistory,
  });

  const invalidateHistory = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.importJobs });
    void queryClient.invalidateQueries({ queryKey: queryKeys.papers });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

  const resetUpload = () => {
    setParsed(null);
    setParseError(null);
    setValidation(null);
    setFileName("");
    setFileSize(0);
    setMapping({});
    setSummary(null);
    setJobId(null);
    setProgress({ processed: 0, total: 0 });
  };

  const chooseSource = (next: ImportSource) => {
    setSource(next);
    resetUpload();
    setStep(2);
  };

  const applyParsed = (
    result: { records: ParsedSourceRecord[]; errors: string[]; columns: string[] },
    name: string,
    size: number,
  ) => {
    if (result.records.length === 0) {
      setParseError(
        result.errors[0] ?? "No importable records were found in this file.",
      );
      setParsed(null);
      return;
    }
    setParsed(result);
    setParseError(result.errors.length > 0 ? result.errors.join(" ") : null);
    setFileName(name);
    setFileSize(size);
    setMapping(defaultMapping(result.columns));
  };

  const readTextFile = async (
    file: File,
    kind: "bibtex" | "csv" | "json" | "researchos",
  ) => {
    const extension = file.name.split(".").pop()?.toLowerCase();
    const expected =
      kind === "bibtex" ? "bib" : kind === "csv" ? "csv" : "json";
    if (extension !== expected) {
      setParseError(
        `Choose a .${expected} file. “${file.name}” has an unsupported type.`,
      );
      return;
    }
    if (file.size === 0) {
      setParseError("The selected file is empty.");
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setParseError(
        `The file is ${formatBytes(file.size)}. Use a file smaller than ${formatBytes(
          MAX_FILE_BYTES,
          0,
        )}.`,
      );
      return;
    }
    try {
      const text = await file.text();
      const result =
        kind === "bibtex"
          ? parseBibTeX(text)
          : kind === "csv"
            ? parseCSV(text)
            : kind === "researchos"
              ? parseResearchOSExport(text)
              : parseJSON(text);
      applyParsed(result, file.name, file.size);
    } catch {
      setParseError("The file could not be read.");
    }
  };

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    if (source === "folder") {
      const list = Array.from(files);
      const records: ParsedSourceRecord[] = list.map((file, index) => ({
        sourceIndex: index,
        values: {
          title: file.name.replace(/\.[^.]+$/, ""),
          notes: `Folder metadata only. ${formatBytes(file.size, 0)}; binary contents were not imported.`,
        },
      }));
      const size = list.reduce((sum, file) => sum + file.size, 0);
      applyParsed(
        {
          records,
          errors: [
            "Folder upload reads file metadata only. Supported binary contents are not imported.",
          ],
          columns: ["title", "notes"],
        },
        `${list.length} file${list.length === 1 ? "" : "s"} from a folder`,
        size,
      );
      return;
    }
    if (
      source === "bibtex" ||
      source === "csv" ||
      source === "json" ||
      source === "researchos"
    ) {
      await readTextFile(files[0], source);
    }
  };

  const validateMutation = useMutation({
    mutationFn: () =>
      importApi.validateImport({
        records: parsed?.records ?? [],
        mapping,
        projectId,
      }),
    onSuccess: (result) => {
      setValidation(result);
      setStep(4);
    },
    onError: (error: Error) =>
      toast.error("Could not validate records", { description: error.message }),
  });

  const importMutation = useMutation({
    mutationFn: async () => {
      if (!source || !parsed || !validation) {
        throw new Error("The import is not ready");
      }
      const job = await importApi.createImportJob({
        source,
        fileName: fileName || "import",
        mapping,
        records: toImportRecords(validation.records),
      });
      setJobId(job.id);
      setStep(5);
      setProgress({ processed: 0, total: validation.records.length });
      const result = await importApi.executeImport(job.id, {
        overwriteDuplicates,
        onProgress: (processed, total) => setProgress({ processed, total }),
      });
      return result;
    },
    onSuccess: (result) => {
      setSummary(result);
      invalidateHistory();
      toast.success("Import finished", {
        description: `${result.imported} imported · ${result.skipped} skipped · ${result.failed} failed`,
      });
    },
    onError: (error: Error) => {
      toast.error("Import failed", { description: error.message });
      invalidateHistory();
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (id: string) => importApi.cancelImport(id),
    onSuccess: () => {
      toast.info("Cancelling import…", {
        description: "Processed records remain; unprocessed records are skipped.",
      });
    },
    onError: (error: Error) =>
      toast.error("Could not cancel import", { description: error.message }),
  });

  const columns = parsed?.columns ?? [];
  const titleMapped = Boolean(mapping.title);
  const canContinueMapping =
    Boolean(parsed) && titleMapped && columns.length > 0;

  const canStartImport =
    Boolean(validation) &&
    (validation?.summary.valid ?? 0) + (validation?.summary.duplicates ?? 0) > 0 &&
    !importMutation.isPending;

  const progressPercent =
    progress.total > 0 ? Math.round((progress.processed / progress.total) * 100) : 0;

  const sampleFor = (column: string) => {
    const record = parsed?.records.find(
      (item) => (item.values[column] ?? "").trim().length > 0,
    );
    return record?.values[column] ?? "";
  };

  const sourceMeta = sources.find((item) => item.id === source);

  const historyById = useMemo(
    () => new Map(history.map((job) => [job.id, job])),
    [history],
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Migration"
        title="Import research data"
        description="Bring references into the library from BibTeX, CSV, JSON, a ResearchOS export, the demo Zotero dataset, or a folder of files. Parsing happens entirely in this browser."
        actions={
          <Badge variant="teal" className="h-6">
            Local parsing · no upload to a server
          </Badge>
        }
      />

      <ol
        className="flex items-center gap-1 overflow-x-auto rounded-xl border border-border bg-card p-2 shadow-subtle scrollbar-thin"
        aria-label="Import steps"
      >
        {steps.map((item, index) => {
          const active = step === item.id;
          const done = step > item.id;
          return (
            <li key={item.id} className="flex shrink-0 items-center gap-1">
              <div
                className={cn(
                  "flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11.5px] font-medium",
                  active && "bg-teal-50 text-teal-800 dark:bg-teal-500/10 dark:text-teal-300",
                  done && "text-teal-700 dark:text-teal-300",
                  !active && !done && "text-muted-foreground",
                )}
                aria-current={active ? "step" : undefined}
              >
                <span
                  className={cn(
                    "flex size-5 items-center justify-center rounded-full border text-[10px]",
                    active && "border-teal-500 bg-teal-600 text-white",
                    done && "border-teal-500 bg-teal-500 text-white",
                    !active && !done && "border-border",
                  )}
                >
                  {done ? <Check className="size-3" /> : item.id}
                </span>
                {item.label}
              </div>
              {index < steps.length - 1 && (
                <span className="h-px w-4 bg-border" aria-hidden="true" />
              )}
            </li>
          );
        })}
      </ol>

      {step === 1 && (
        <SectionCard
          title="Choose a source"
          description="Real local parsing is available for BibTeX, CSV, JSON, and ResearchOS exports. Zotero and folder import are clearly labeled simulations or metadata-only paths."
        >
          <div className="grid gap-3 sm:grid-cols-2">
            {sources.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => chooseSource(item.id)}
                  className="group flex h-full flex-col rounded-xl border border-border bg-card p-4 text-left shadow-subtle transition-colors hover:border-teal-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:hover:border-teal-500/40"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="flex size-9 items-center justify-center rounded-lg bg-muted text-foreground">
                      <Icon className="size-4" />
                    </span>
                    <Badge variant={item.tone}>{item.badge}</Badge>
                  </div>
                  <p className="mt-2.5 text-[13px] font-semibold group-hover:text-teal-800 dark:group-hover:text-teal-300">
                    {item.title}
                  </p>
                  <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground">
                    {item.description}
                  </p>
                </button>
              );
            })}
          </div>
        </SectionCard>
      )}

      {step === 2 && source && (
        <SectionCard
          title={`Upload · ${sourceMeta?.title ?? source}`}
          description="Files are read in the browser and are never uploaded to an external service."
          action={
            <Button variant="ghost" size="sm" onClick={() => setStep(1)}>
              <ArrowLeft /> Change source
            </Button>
          }
        >
          {source === "zotero" ? (
            <div className="rounded-xl border border-dashed border-border p-6 text-center">
              <Database className="mx-auto size-8 text-muted-foreground" />
              <p className="mt-2 text-[13px] font-semibold">Zotero demo dataset</p>
              <p className="mx-auto mt-1 max-w-md text-[11.5px] leading-relaxed text-muted-foreground">
                No Zotero connector, OAuth, or API call exists in this phase. Load
                four clearly labeled demo records to explore mapping and import.
              </p>
              <Button
                className="mt-3"
                onClick={() => {
                  const records = demoZoteroRecords();
                  applyParsed(
                    {
                      records,
                      errors: [],
                      columns: [
                        "title",
                        "authors",
                        "year",
                        "journal",
                        "doi",
                        "abstract",
                        "keywords",
                      ],
                    },
                    "zotero-demo-library.json",
                    0,
                  );
                }}
              >
                <Database /> Load demo Zotero records
              </Button>
            </div>
          ) : source === "folder" ? (
            <div className="rounded-xl border border-dashed border-border p-6 text-center">
              <FolderOpen className="mx-auto size-8 text-muted-foreground" />
              <p className="mt-2 text-[13px] font-semibold">Folder metadata import</p>
              <p className="mx-auto mt-1 max-w-md text-[11.5px] leading-relaxed text-muted-foreground">
                Select a folder to read file names and sizes. ResearchOS does not
                read or import binary file contents in this demo.
              </p>
              <input
                ref={folderInputRef}
                type="file"
                multiple
                className="sr-only"
                aria-label="Choose a folder"
                onChange={(event) => void handleFiles(event.target.files)}
              />
              <Button
                className="mt-3"
                onClick={() => {
                  const input = folderInputRef.current;
                  if (!input) return;
                  input.setAttribute("webkitdirectory", "");
                  input.setAttribute("directory", "");
                  input.click();
                }}
              >
                <FolderOpen /> Choose folder
              </Button>
            </div>
          ) : (
            <div
              onDragOver={(event) => {
                event.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(event) => {
                event.preventDefault();
                setDragActive(false);
                void handleFiles(event.dataTransfer.files);
              }}
              className={cn(
                "rounded-xl border-2 border-dashed px-5 py-10 text-center transition-colors",
                dragActive
                  ? "border-teal-400 bg-teal-50/50 dark:bg-teal-500/10"
                  : "border-border bg-muted/20",
              )}
            >
              <Upload className="mx-auto size-8 text-muted-foreground" />
              <p className="mt-2 text-[13px] font-semibold">
                Drag and drop a .
                {source === "bibtex"
                  ? "bib"
                  : source === "csv"
                    ? "csv"
                    : "json"}{" "}
                file
              </p>
              <p className="mt-1 text-[11.5px] text-muted-foreground">
                Maximum {formatBytes(MAX_FILE_BYTES, 0)}. The file is parsed locally.
              </p>
              <label className="mt-3 inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-[12.5px] font-medium text-primary-foreground hover:bg-teal-800">
                <Upload className="size-3.5" /> Choose file
                <input
                  type="file"
                  className="sr-only"
                  accept={
                    source === "bibtex"
                      ? ".bib,text/plain"
                      : source === "csv"
                        ? ".csv,text/csv"
                        : ".json,application/json"
                  }
                  onChange={(event) => void handleFiles(event.target.files)}
                />
              </label>
            </div>
          )}

          {parseError && (
            <p className="mt-3 flex items-start gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11.5px] text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              {parseError}
            </p>
          )}

          {parsed && (
            <div className="mt-4 rounded-lg border border-border bg-muted/20 px-3 py-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-[12px] font-medium">{fileName}</p>
                  <p className="text-[10.5px] text-muted-foreground">
                    {parsed.records.length} record
                    {parsed.records.length === 1 ? "" : "s"} ·{" "}
                    {parsed.columns.length} columns
                    {fileSize > 0 ? ` · ${formatBytes(fileSize)}` : ""}
                  </p>
                </div>
                <Badge variant="success">
                  <CheckCircle2 /> Ready to map
                </Badge>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {parsed.columns.slice(0, 8).map((column) => (
                  <Badge key={column} variant="outline" className="text-[9.5px]">
                    {column}
                  </Badge>
                ))}
              </div>
            </div>
          )}

          <div className="mt-4 flex justify-end">
            <Button
              onClick={() => setStep(3)}
              disabled={!parsed}
            >
              Continue to mapping <ArrowRight />
            </Button>
          </div>
        </SectionCard>
      )}

      {step === 3 && parsed && (
        <SectionCard
          title="Map fields"
          description="Choose which source column feeds each ResearchOS field. Title is required."
          action={
            <Button variant="ghost" size="sm" onClick={() => setStep(2)}>
              <ArrowLeft /> Back
            </Button>
          }
        >
          <div className="mb-4 grid gap-3 sm:grid-cols-2">
            <div>
              <Label className="mb-1 block text-[11.5px]">Import into project (optional)</Label>
              <Select
                value={projectId ?? "none"}
                onValueChange={(value) =>
                  setProjectId(value === "none" ? null : value)
                }
              >
                <SelectTrigger aria-label="Target project">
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
            <div className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-[11px] text-muted-foreground">
              Duplicate detection uses normalized DOI first, then normalized title.
              Nothing is overwritten unless you explicitly allow it.
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-left text-[11.5px]">
              <thead>
                <tr className="border-b border-border text-[10px] uppercase tracking-wide text-muted-foreground">
                  <th className="px-1 py-2 font-medium">ResearchOS field</th>
                  <th className="px-1 py-2 font-medium">Source column</th>
                  <th className="px-1 py-2 font-medium">Sample value</th>
                </tr>
              </thead>
              <tbody>
                {importTargetFields.map((field) => (
                  <tr key={field.key} className="border-b border-border/70 last:border-0">
                    <td className="px-1 py-2">
                      <span className="font-medium">{field.label}</span>
                      {field.required && (
                        <span className="ml-1 text-destructive" aria-label="required">
                          *
                        </span>
                      )}
                    </td>
                    <td className="px-1 py-2">
                      <Select
                        value={mapping[field.key] ?? "none"}
                        onValueChange={(value) =>
                          setMapping((current) => {
                            const next = { ...current };
                            if (value === "none") delete next[field.key];
                            else next[field.key] = value;
                            return next;
                          })
                        }
                      >
                        <SelectTrigger
                          className="h-8 text-[11.5px]"
                          aria-label={`Source column for ${field.label}`}
                        >
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="none">Not mapped</SelectItem>
                          {columns.map((column) => (
                            <SelectItem key={column} value={column}>
                              {column}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </td>
                    <td className="max-w-[240px] px-1 py-2">
                      <span className="line-clamp-1 text-muted-foreground">
                        {mapping[field.key]
                          ? sampleFor(mapping[field.key]) || "—"
                          : "—"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {!titleMapped && (
            <p className="mt-3 text-[11.5px] font-medium text-destructive">
              Map a source column to Paper title before continuing.
            </p>
          )}

          <div className="mt-4 flex justify-end">
            <Button
              onClick={() => validateMutation.mutate()}
              disabled={!canContinueMapping || validateMutation.isPending}
            >
              {validateMutation.isPending ? (
                <Loader2 className="animate-spin" />
              ) : (
                <ArrowRight />
              )}
              Validate records
            </Button>
          </div>
        </SectionCard>
      )}

      {step === 4 && validation && (
        <SectionCard
          title="Review before import"
          description="Invalid rows are skipped and reported. Duplicates are skipped unless you explicitly allow overwrite."
          action={
            <Button variant="ghost" size="sm" onClick={() => setStep(3)}>
              <ArrowLeft /> Back to mapping
            </Button>
          }
        >
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[
              { label: "Detected", value: validation.summary.total, tone: "info" },
              { label: "Valid", value: validation.summary.valid, tone: "success" },
              { label: "Invalid", value: validation.summary.invalid, tone: "danger" },
              {
                label: "Duplicates",
                value: validation.summary.duplicates,
                tone: "warning",
              },
            ].map((stat) => (
              <div
                key={stat.label}
                className="rounded-lg border border-border bg-card px-3 py-2"
              >
                <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  {stat.label}
                </p>
                <p className="mt-0.5 text-[18px] font-semibold tabular-nums">
                  {stat.value}
                </p>
              </div>
            ))}
          </div>

          {validation.warnings.length > 0 && (
            <ul className="mt-3 space-y-1">
              {validation.warnings.map((warning) => (
                <li
                  key={warning}
                  className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300"
                >
                  <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                  {warning}
                </li>
              ))}
            </ul>
          )}

          <div className="mt-3 max-h-[360px] overflow-auto rounded-lg border border-border">
            <table className="w-full min-w-[620px] text-left text-[11.5px]">
              <thead className="sticky top-0 bg-card">
                <tr className="border-b border-border text-[10px] uppercase tracking-wide text-muted-foreground">
                  <th className="px-2 py-2 font-medium">#</th>
                  <th className="px-2 py-2 font-medium">Title</th>
                  <th className="px-2 py-2 font-medium">Year</th>
                  <th className="px-2 py-2 font-medium">DOI</th>
                  <th className="px-2 py-2 font-medium">Status</th>
                  <th className="px-2 py-2 font-medium">Notes</th>
                </tr>
              </thead>
              <tbody>
                {validation.records.map((record) => (
                  <tr
                    key={record.sourceIndex}
                    className="border-b border-border/70 last:border-0"
                  >
                    <td className="px-2 py-1.5 text-muted-foreground">
                      {record.sourceIndex + 1}
                    </td>
                    <td className="max-w-[220px] px-2 py-1.5">
                      <span className="line-clamp-1">
                        {record.mapped.title || "(missing title)"}
                      </span>
                    </td>
                    <td className="px-2 py-1.5 tabular-nums">
                      {record.mapped.year ?? "—"}
                    </td>
                    <td className="max-w-[160px] px-2 py-1.5">
                      <span className="line-clamp-1 font-mono text-[10px] text-muted-foreground">
                        {record.mapped.doi || "—"}
                      </span>
                    </td>
                    <td className="px-2 py-1.5">
                      <Badge variant={statusTone[record.status]}>
                        {record.status}
                      </Badge>
                    </td>
                    <td className="max-w-[220px] px-2 py-1.5 text-[10.5px] text-muted-foreground">
                      {record.messages.join(" ") || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-start gap-2 rounded-lg border border-border px-3 py-2">
            <Checkbox
              id="overwrite-duplicates"
              checked={overwriteDuplicates}
              onCheckedChange={(next) => setOverwriteDuplicates(Boolean(next))}
              disabled={validation.summary.duplicates === 0}
            />
            <div className="min-w-0">
              <Label htmlFor="overwrite-duplicates" className="text-[11.5px]">
                Overwrite matching existing papers
              </Label>
              <p className="text-[10.5px] text-muted-foreground">
                Off by default. When enabled, duplicates update the existing paper
                after an explicit confirmation.
              </p>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
            <p className="text-[11px] text-muted-foreground">
              {validation.summary.valid} new ·{" "}
              {validation.summary.duplicates} duplicate ·{" "}
              {validation.summary.invalid} invalid
            </p>
            <Button
              onClick={() => {
                if (overwriteDuplicates) setConfirmOverwrite(true);
                else importMutation.mutate();
              }}
              disabled={!canStartImport}
            >
              {importMutation.isPending ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Upload />
              )}
              Start import
            </Button>
          </div>
        </SectionCard>
      )}

      {step === 5 && (
        <SectionCard
          title={summary ? "Import complete" : "Importing…"}
          description={
            summary
              ? "Results are persisted with the import job and its provenance."
              : "Records are written through the local import service. You can cancel between records."
          }
        >
          {!summary ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="flex items-center gap-1.5 font-medium">
                  <Loader2 className="size-3.5 animate-spin" />
                  Processing records
                </span>
                <span className="tabular-nums text-muted-foreground">
                  {progress.processed} / {progress.total}
                </span>
              </div>
              <Progress value={progressPercent} aria-label="Import progress" />
              <p className="text-[11px] text-muted-foreground">
                {progressPercent}% complete. Invalid and duplicate records are
                skipped, never silently discarded.
              </p>
              <div className="flex justify-end">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => jobId && cancelMutation.mutate(jobId)}
                  disabled={!jobId || cancelMutation.isPending}
                >
                  <X /> Cancel import
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {[
                  { label: "Imported", value: summary.imported, tone: "text-emerald-600 dark:text-emerald-400" },
                  { label: "Skipped", value: summary.skipped, tone: "text-slate-600 dark:text-slate-300" },
                  { label: "Failed", value: summary.failed, tone: "text-rose-600 dark:text-rose-400" },
                  { label: "Duplicates", value: summary.duplicates, tone: "text-amber-600 dark:text-amber-400" },
                ].map((stat) => (
                  <div key={stat.label} className="rounded-lg border border-border px-3 py-2">
                    <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                      {stat.label}
                    </p>
                    <p className={cn("mt-0.5 text-[18px] font-semibold tabular-nums", stat.tone)}>
                      {stat.value}
                    </p>
                  </div>
                ))}
              </div>

              <div className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-[11.5px] leading-relaxed">
                <p className="font-medium">Import summary</p>
                <p className="text-muted-foreground">
                  {summary.imported} records were written to the research library
                  from “{fileName}”. {summary.skipped} were skipped and{" "}
                  {summary.failed} failed. Source provenance is stored on each
                  imported paper.
                </p>
              </div>

              <div className="flex flex-wrap gap-2">
                <Button asChild>
                  <Link to="/app/library">
                    <CheckCircle2 /> View imported items
                  </Link>
                </Button>
                <Button
                  variant="outline"
                  onClick={() => {
                    resetUpload();
                    setSource(null);
                    setStep(1);
                  }}
                >
                  <RefreshCw /> Import another file
                </Button>
              </div>
            </div>
          )}
        </SectionCard>
      )}

      <SectionCard
        title="Import history"
        description="Completed and cancelled imports are recorded locally."
        action={
          <Badge variant="outline">
            <History /> {history.length}
          </Badge>
        }
      >
        {historyLoading ? (
          <div className="space-y-2">
            {[0, 1].map((index) => (
              <Skeleton key={index} className="h-12 w-full rounded-lg" />
            ))}
          </div>
        ) : history.length === 0 ? (
          <p className="rounded-lg border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
            No imports have run yet.
          </p>
        ) : (
          <ul className="space-y-2">
            {history.map((job) => {
              const current = historyById.get(job.id) ?? job;
              return (
                <li
                  key={job.id}
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-border px-3 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[12px] font-medium">
                      {job.fileName}
                    </p>
                    <p className="text-[10.5px] text-muted-foreground">
                      {job.source} · {formatDate(job.createdAt)} ·{" "}
                      {job.completedAt ? fromNow(job.completedAt) : "in progress"}
                    </p>
                  </div>
                  <Badge variant={statusTone[current.status] ?? "neutral"}>
                    {current.status}
                  </Badge>
                  <span className="text-[10.5px] tabular-nums text-muted-foreground">
                    {current.summary.imported} imported ·{" "}
                    {current.summary.skipped} skipped ·{" "}
                    {current.summary.failed} failed
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </SectionCard>

      <ConfirmDialog
        open={confirmOverwrite}
        onOpenChange={setConfirmOverwrite}
        title="Overwrite duplicate papers?"
        description="Matching papers will be updated with values from this import. This changes existing library records."
        confirmLabel="Overwrite and import"
        onConfirm={async () => {
          await importMutation.mutateAsync();
        }}
      />

      {importMutation.isError && step === 5 && !summary && (
        <div className="flex items-start gap-2 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-[12px] text-destructive">
          <XCircle className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">The import stopped before completion.</p>
            <p className="text-[11px]">
              {(importMutation.error as Error).message} Processed records remain
              persisted; review the import history.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
