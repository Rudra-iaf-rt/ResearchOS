import {
  ClipboardList,
  FlaskConical,
  FolderKanban,
  Lock,
  NotebookPen,
  Pencil,
  Trash2,
} from "lucide-react";
import type { ResearchTemplate } from "@/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { templateKindMeta } from "../lib";
import { TemplatePreview } from "./template-preview";

const kindIcons = {
  project: FolderKanban,
  notebook: NotebookPen,
  protocol: ClipboardList,
  experiment: FlaskConical,
};

export function TemplateCard({
  template,
  onUse,
  onDelete,
  onEdit,
  canWrite = true,
}: {
  template: ResearchTemplate;
  onUse: (template: ResearchTemplate) => void;
  onDelete: (template: ResearchTemplate) => void;
  onEdit?: (template: ResearchTemplate) => void;
  canWrite?: boolean;
}) {
  const Icon = kindIcons[template.kind];
  const meta = templateKindMeta[template.kind];

  return (
    <article
      className="flex h-full flex-col overflow-hidden rounded-xl border border-border bg-card shadow-subtle transition-all hover:-translate-y-0.5 hover:shadow-raised"
      aria-label={`${template.name}, ${meta.label} template${template.system ? ", system" : ""}`}
    >
      <div className="p-3 pb-0">
        <TemplatePreview template={template} />
      </div>

      <div className="flex flex-1 flex-col gap-2 p-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-teal-50 text-teal-700 dark:bg-teal-500/10 dark:text-teal-300">
              <Icon className="size-3.5" aria-hidden="true" />
            </span>
            <h3 className="min-w-0 truncate text-[13px] font-semibold">{template.name}</h3>
          </div>
          {template.system ? (
            <Badge variant="neutral" className="shrink-0 gap-1 font-normal">
              <Lock className="size-2.5" aria-hidden="true" /> System
            </Badge>
          ) : (
            <Badge variant="teal" className="shrink-0 font-normal">
              Yours
            </Badge>
          )}
        </div>

        <p className="line-clamp-2 text-[11.5px] leading-relaxed text-muted-foreground">
          {template.description}
        </p>

        <div className="mt-auto flex items-center justify-between gap-2 pt-1">
          <Badge variant="outline" className="font-normal">
            {meta.label}
          </Badge>
          <div className="flex items-center gap-1.5">
            {!template.system && canWrite && (
              <>
                {onEdit && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-7 text-muted-foreground hover:text-teal-700 dark:hover:text-teal-300"
                    aria-label={`Edit ${template.name}`}
                    onClick={() => onEdit(template)}
                  >
                    <Pencil className="size-3.5" />
                  </Button>
                )}
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="size-7 text-muted-foreground hover:text-rose-600 dark:hover:text-rose-300"
                  aria-label={`Delete ${template.name}`}
                  onClick={() => onDelete(template)}
                >
                  <Trash2 className="size-3.5" />
                </Button>
              </>
            )}
            <Button
              type="button"
              size="sm"
              disabled={!canWrite}
              onClick={() => onUse(template)}
            >
              Use template
            </Button>
          </div>
        </div>
      </div>
    </article>
  );
}
