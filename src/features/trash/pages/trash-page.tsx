import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArchiveRestore,
  Loader2,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { EmptyState } from "@/components/shared/empty-state";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { formatDate, fromNow } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { projectsApi } from "@/features/projects/api";
import { trashApi, TRASH_RETENTION_DAYS } from "../api";
import type { TrashArtifactType, TrashItem } from "@/types";

const typeLabels: Record<TrashArtifactType, string> = {
  project: "Project",
  notebook: "Notebook",
  experiment: "Experiment",
  decision: "Decision",
  paper: "Paper",
  file: "File",
  task: "Task",
  hypothesis: "Hypothesis",
};

const typeOptions: Array<{ value: string; label: string }> = [
  { value: "all", label: "All types" },
  ...Object.entries(typeLabels).map(([value, label]) => ({ value, label })),
];

const dateOptions = [
  { value: "all", label: "Any deletion date" },
  { value: "7", label: "Deleted in last 7 days" },
  { value: "30", label: "Deleted in last 30 days" },
];

function retention(item: TrashItem): { label: string; tone: "success" | "warning" | "danger" } {
  const days = Math.ceil(
    (new Date(item.expiresAt).getTime() - Date.now()) / (24 * 60 * 60 * 1000),
  );
  if (days <= 0) return { label: "Expired", tone: "danger" };
  if (days <= 7) {
    return { label: `${days} day${days === 1 ? "" : "s"} left`, tone: "warning" };
  }
  return { label: `${days} days left`, tone: "success" };
}

type ConfirmState =
  | { kind: "single"; item: TrashItem }
  | { kind: "bulk" }
  | null;

export function TrashPage() {
  const queryClient = useQueryClient();
  const [typeFilter, setTypeFilter] = useState("all");
  const [projectFilter, setProjectFilter] = useState("all");
  const [dateFilter, setDateFilter] = useState("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState<ConfirmState>(null);

  const { data: items = [], isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.trash,
    queryFn: trashApi.list,
  });
  const { data: projects = [] } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectsApi.list,
  });

  const projectNames = useMemo(
    () => new Map(projects.map((project) => [project.id, project.title])),
    [projects],
  );

  const invalidateAll = () => {
    const keys = [
      queryKeys.trash,
      queryKeys.projects,
      queryKeys.notebooks,
      queryKeys.papers,
      queryKeys.files,
      queryKeys.tasks,
      queryKeys.experiments,
      queryKeys.hypotheses,
      queryKeys.decisions,
      queryKeys.graph,
      queryKeys.activity,
      queryKeys.notifications,
      queryKeys.reviews,
    ];
    keys.forEach((key) => {
      void queryClient.invalidateQueries({ queryKey: key });
    });
  };

  // The retention policy runs explicitly when Trash loads. It is deterministic
  // and never deletes records from render logic or timers.
  useEffect(() => {
    let active = true;
    void trashApi.cleanupExpired().then(({ removed }) => {
      if (!active || removed === 0) return;
      toast.info("Expired Trash items were permanently deleted", {
        description: `${removed} item${removed === 1 ? "" : "s"} passed the ${TRASH_RETENTION_DAYS}-day retention window.`,
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.trash });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    });
    return () => {
      active = false;
    };
  }, [queryClient]);

  const filtered = useMemo(() => {
    const cutoff =
      dateFilter === "all"
        ? null
        : Date.now() - Number(dateFilter) * 24 * 60 * 60 * 1000;
    return items.filter((item) => {
      const matchesType = typeFilter === "all" || item.artifactType === typeFilter;
      const matchesProject =
        projectFilter === "all" ||
        (projectFilter === "none"
          ? item.projectId === null
          : item.projectId === projectFilter);
      const matchesDate =
        cutoff === null || new Date(item.deletedAt).getTime() >= cutoff;
      return matchesType && matchesProject && matchesDate;
    });
  }, [items, typeFilter, projectFilter, dateFilter]);

  const filteredIds = filtered.map((item) => item.id);
  const allSelected =
    filteredIds.length > 0 && filteredIds.every((id) => selected.has(id));

  const toggleAll = () => {
    setSelected((current) => {
      if (allSelected) {
        const next = new Set(current);
        filteredIds.forEach((id) => next.delete(id));
        return next;
      }
      return new Set([...current, ...filteredIds]);
    });
  };

  const toggleOne = (id: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const restoreMutation = useMutation({
    mutationFn: (id: string) => trashApi.restore(id),
    onSuccess: (result) => {
      toast.success("Item restored", {
        description:
          result.warnings.length > 0
            ? result.warnings.join(" ")
            : "The original record and its relationships were restored.",
      });
      invalidateAll();
    },
    onError: (error: Error) =>
      toast.error("Could not restore item", { description: error.message }),
  });

  const bulkRestoreMutation = useMutation({
    mutationFn: (ids: string[]) => trashApi.restoreMany(ids),
    onSuccess: (result) => {
      setSelected(new Set());
      toast.success(
        `${result.restored} item${result.restored === 1 ? "" : "s"} restored`,
        {
          description:
            result.warnings.length > 0
              ? result.warnings.join(" ")
              : "Original IDs and project links were preserved where valid.",
        },
      );
      invalidateAll();
    },
    onError: (error: Error) =>
      toast.error("Could not restore items", { description: error.message }),
  });

  const permanentMutation = useMutation({
    mutationFn: (id: string) => trashApi.removePermanently(id),
    onSuccess: () => {
      setConfirming(null);
      toast.success("Item permanently deleted");
      invalidateAll();
    },
    onError: (error: Error) =>
      toast.error("Could not delete item", { description: error.message }),
  });

  const bulkPermanentMutation = useMutation({
    mutationFn: (ids: string[]) => trashApi.removeManyPermanently(ids),
    onSuccess: (result) => {
      setConfirming(null);
      setSelected(new Set());
      toast.success(
        `${result.removed} item${result.removed === 1 ? "" : "s"} permanently deleted`,
      );
      invalidateAll();
    },
    onError: (error: Error) =>
      toast.error("Could not delete items", { description: error.message }),
  });

  const selectedItems = items.filter((item) => selected.has(item.id));

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Recovery"
        title="Trash"
        description="Deleted research records are recoverable for 30 days. Restoring preserves the original ID, provenance, and owned relationships."
        actions={
          <Badge variant="outline" className="h-6">
            {items.length} item{items.length === 1 ? "" : "s"}
          </Badge>
        }
      />

      <div className="flex items-start gap-2 rounded-xl border border-amber-200/70 bg-amber-50 px-4 py-2.5 text-[12px] text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
        <AlertTriangle className="mt-0.5 size-4 shrink-0" />
        <p>
          Items in trash are permanently deleted after {TRASH_RETENTION_DAYS} days.
          Expired items are cleaned when this page loads.
        </p>
      </div>

      <div className="grid gap-2 sm:grid-cols-3">
        <Select value={typeFilter} onValueChange={setTypeFilter}>
          <SelectTrigger aria-label="Filter by artifact type">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {typeOptions.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={projectFilter} onValueChange={setProjectFilter}>
          <SelectTrigger aria-label="Filter by project">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All projects</SelectItem>
            <SelectItem value="none">No project</SelectItem>
            {projects.map((project) => (
              <SelectItem key={project.id} value={project.id}>
                {project.title}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={dateFilter} onValueChange={setDateFilter}>
          <SelectTrigger aria-label="Filter by deletion date">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {dateOptions.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-teal-200 bg-teal-50/60 px-3 py-2 dark:border-teal-500/30 dark:bg-teal-500/10">
          <p className="text-[12px] font-medium">
            {selected.size} selected
          </p>
          <div className="ml-auto flex flex-wrap gap-2">
            <Button
              size="sm"
              onClick={() => bulkRestoreMutation.mutate([...selected])}
              disabled={bulkRestoreMutation.isPending}
            >
              {bulkRestoreMutation.isPending ? (
                <Loader2 className="animate-spin" />
              ) : (
                <ArchiveRestore />
              )}
              Restore selected
            </Button>
            <Button
              size="sm"
              variant="destructive"
              onClick={() => setConfirming({ kind: "bulk" })}
              disabled={bulkPermanentMutation.isPending}
            >
              <Trash2 /> Delete permanently
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setSelected(new Set())}
            >
              Clear
            </Button>
          </div>
        </div>
      )}

      {isLoading ? (
        <div className="space-y-2">
          {[0, 1, 2, 3].map((index) => (
            <Skeleton key={index} className="h-12 w-full rounded-lg" />
          ))}
        </div>
      ) : isError ? (
        <EmptyState
          icon={AlertTriangle}
          title="Trash could not be loaded"
          description="The local demo database returned an error. Try loading the list again."
          action={
            <Button variant="outline" size="sm" onClick={() => void refetch()}>
              Retry
            </Button>
          }
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Trash2}
          title={items.length === 0 ? "Trash is empty" : "No items match these filters"}
          description={
            items.length === 0
              ? "Deleted projects, notebooks, experiments, hypotheses, decisions, papers, files, and tasks appear here for 30 days."
              : "Adjust the artifact type, project, or deletion date filters."
          }
        />
      ) : (
        <div className="overflow-hidden rounded-xl border border-border bg-card shadow-subtle">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[12px]">
              <thead>
                <tr className="border-b border-border bg-muted/30 text-[10px] uppercase tracking-wide text-muted-foreground">
                  <th className="w-10 px-3 py-2">
                    <Checkbox
                      checked={allSelected}
                      onCheckedChange={toggleAll}
                      aria-label="Select all visible items"
                    />
                  </th>
                  <th className="px-2 py-2 font-medium">Item</th>
                  <th className="px-2 py-2 font-medium">Type</th>
                  <th className="px-2 py-2 font-medium">Project</th>
                  <th className="px-2 py-2 font-medium">Deleted</th>
                  <th className="px-2 py-2 font-medium">Deleted by</th>
                  <th className="px-2 py-2 font-medium">Retention</th>
                  <th className="px-3 py-2 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((item) => {
                  const retentionState = retention(item);
                  return (
                    <tr
                      key={item.id}
                      className="border-b border-border/70 last:border-0 hover:bg-muted/20"
                    >
                      <td className="px-3 py-2">
                        <Checkbox
                          checked={selected.has(item.id)}
                          onCheckedChange={() => toggleOne(item.id)}
                          aria-label={`Select ${item.label}`}
                        />
                      </td>
                      <td className="max-w-[260px] px-2 py-2">
                        <p className="truncate font-medium">{item.label}</p>
                        <p className="truncate font-mono text-[9.5px] text-muted-foreground">
                          {item.artifactId}
                        </p>
                      </td>
                      <td className="px-2 py-2">
                        <Badge variant="outline">
                          {typeLabels[item.artifactType]}
                        </Badge>
                      </td>
                      <td className="max-w-[160px] px-2 py-2">
                        <span className="line-clamp-1 text-muted-foreground">
                          {item.projectId
                            ? projectNames.get(item.projectId) ?? "Deleted project"
                            : "—"}
                        </span>
                      </td>
                      <td className="px-2 py-2 text-muted-foreground">
                        <p>{formatDate(item.deletedAt, "MMM d, yyyy")}</p>
                        <p className="text-[10px]">{fromNow(item.deletedAt)}</p>
                      </td>
                      <td className="px-2 py-2">
                        <span className="text-muted-foreground">
                          {item.deletedBy.name}
                        </span>
                      </td>
                      <td className="px-2 py-2">
                        <Badge variant={retentionState.tone}>
                          {retentionState.label}
                        </Badge>
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex items-center justify-end gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 text-[11px]"
                            onClick={() => restoreMutation.mutate(item.id)}
                            disabled={restoreMutation.isPending}
                          >
                            <RotateCcw className="size-3" /> Restore
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 text-[11px] text-destructive"
                            aria-label={`Delete ${item.label} permanently`}
                            onClick={() => setConfirming({ kind: "single", item })}
                          >
                            <Trash2 className="size-3" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(confirming)}
        onOpenChange={(next) => {
          if (!next) setConfirming(null);
        }}
        title={
          confirming?.kind === "bulk"
            ? `Permanently delete ${selectedItems.length} items?`
            : "Permanently delete this item?"
        }
        description={
          confirming?.kind === "bulk" ? (
            <>
              This cannot be undone. {selectedItems.length} selected items and
              their owned relationships will be removed. Unrelated linked
              artifacts are not deleted.
            </>
          ) : confirming?.kind === "single" ? (
            <>
              <strong>{confirming.item.label}</strong> (
              {typeLabels[confirming.item.artifactType]}) will be removed
              permanently. This cannot be undone.
            </>
          ) : (
            ""
          )
        }
        confirmLabel="Delete permanently"
        onConfirm={async () => {
          if (confirming?.kind === "bulk") {
            await bulkPermanentMutation.mutateAsync([...selected]);
          } else if (confirming?.kind === "single") {
            await permanentMutation.mutateAsync(confirming.item.id);
          }
        }}
      />
    </div>
  );
}
