import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  ClipboardList,
  FlaskConical,
  FolderKanban,
  LayoutTemplate,
  NotebookPen,
  Plus,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { EmptyState } from "@/components/shared/empty-state";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { CardGridSkeleton, PageHeaderSkeleton } from "@/components/shared/skeletons";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { queryKeys } from "@/lib/query-keys";
import { usePermissions } from "@/services/identity/use-identity";
import { useCreateDialogs } from "@/components/navigation/create-dialogs-provider";
import type { ResearchTemplate, TemplateKind } from "@/types";
import { templatesApi } from "../api";
import {
  createKindForTemplate,
  groupTemplatesByKind,
  templateKindMeta,
} from "../lib";
import { TemplateCard } from "../components/template-card";
import { EditTemplateDialog } from "../components/edit-template-dialog";

const tabIcons = {
  project: FolderKanban,
  notebook: NotebookPen,
  protocol: ClipboardList,
  experiment: FlaskConical,
};

const tabOrder: TemplateKind[] = ["project", "notebook", "protocol", "experiment"];

export function TemplatesPage() {
  const [tab, setTab] = useState<TemplateKind>("project");
  const [pendingDelete, setPendingDelete] = useState<ResearchTemplate | null>(null);
  const [editingTemplate, setEditingTemplate] = useState<ResearchTemplate | null>(null);
  const queryClient = useQueryClient();
  const { openCreate } = useCreateDialogs();
  const { can } = usePermissions();
  const canWrite = can("artifact:write");

  const { data: templates = [], isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.templates,
    queryFn: templatesApi.list,
  });

  const remove = useMutation({
    mutationFn: (id: string) => templatesApi.remove(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.templates });
      toast.success("Template deleted");
      setPendingDelete(null);
    },
    onError: (error: Error) => {
      toast.error("Could not delete the template", { description: error.message });
    },
  });

  const groups = groupTemplatesByKind(templates);
  const total = templates.length;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Templates"
        title="Start from a proven structure"
        description="Reusable project, notebook, protocol, and experiment templates. System templates are read-only; your own can be edited or deleted here, or saved from a project or notebook."
        actions={
          <Button variant="outline" asChild>
            <Link to="/app/projects">
              <Plus className="size-4" /> Save from a project
            </Link>
          </Button>
        }
      />

      {isLoading ? (
        <div className="space-y-5" aria-busy="true" aria-label="Loading templates">
          <PageHeaderSkeleton />
          <CardGridSkeleton count={6} />
        </div>
      ) : isError ? (
        <EmptyState
          icon={LayoutTemplate}
          title="Templates could not load"
          description="The local demo database could not be read. Try again, or reset the demo data from Settings."
          action={<Button onClick={() => void refetch()}>Try again</Button>}
        />
      ) : (
        <Tabs value={tab} onValueChange={(value) => setTab(value as TemplateKind)}>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <TabsList className="h-auto w-full justify-start gap-1 overflow-x-auto p-1 sm:w-auto">
              {tabOrder.map((kind) => {
                const Icon = tabIcons[kind];
                return (
                  <TabsTrigger key={kind} value={kind} className="gap-1.5 px-3 py-1.5">
                    <Icon className="size-3.5" aria-hidden="true" />
                    {templateKindMeta[kind].plural}
                    <span className="ml-1 rounded-full bg-background/70 px-1.5 text-[10px] tabular-nums text-muted-foreground">
                      {groups[kind].length}
                    </span>
                  </TabsTrigger>
                );
              })}
            </TabsList>
            <p className="text-[11px] text-muted-foreground">
              {total} {total === 1 ? "template" : "templates"} in this workspace
            </p>
          </div>

          {tabOrder.map((kind) => (
            <TabsContent key={kind} value={kind} className="mt-4">
              {groups[kind].length === 0 ? (
                <EmptyState
                  icon={tabIcons[kind]}
                  title={`No ${templateKindMeta[kind].plural.toLowerCase()} templates yet`}
                  description={`Save an existing ${
                    kind === "experiment" ? "experiment" : kind === "project" ? "project" : "notebook"
                  } as a template, or use a system template once one is available.`}
                  action={
                    <Button variant="outline" asChild>
                      <Link
                        to={
                          kind === "project"
                            ? "/app/projects"
                            : kind === "experiment"
                              ? "/app/experiments"
                              : "/app/notebooks"
                        }
                      >
                        Browse {kind === "project" ? "projects" : kind === "experiment" ? "experiments" : "notebooks"}
                      </Link>
                    </Button>
                  }
                />
              ) : (
                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                  {groups[kind].map((template) => (
                    <TemplateCard
                      key={template.id}
                      template={template}
                      canWrite={canWrite}
                      onUse={(selected) =>
                        openCreate(createKindForTemplate(selected.kind), {
                          template: selected,
                        })
                      }
                      onDelete={setPendingDelete}
                      onEdit={setEditingTemplate}
                    />
                  ))}
                </div>
              )}
            </TabsContent>
          ))}
        </Tabs>
      )}

      <EditTemplateDialog
        open={Boolean(editingTemplate)}
        onOpenChange={(open) => !open && setEditingTemplate(null)}
        template={editingTemplate}
      />

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title="Delete template?"
        description={
          pendingDelete
            ? `“${pendingDelete.name}” will be removed from this workspace. This cannot be undone.`
            : ""
        }
        confirmLabel="Delete template"
        onConfirm={async () => {
          if (pendingDelete) await remove.mutateAsync(pendingDelete.id);
        }}
      />
    </div>
  );
}
