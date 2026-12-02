import { differenceInCalendarDays, isValid } from "date-fns";
import type {
  Experiment,
  Notebook,
  Project,
  ResearchTemplate,
  TemplateDefinition,
  TemplateKind,
} from "@/types";
import type { CreateKind } from "@/components/navigation/create-dialogs-provider";

export const templateKindMeta: Record<
  TemplateKind,
  { label: string; plural: string; description: string }
> = {
  project: {
    label: "Project",
    plural: "Projects",
    description: "Research questions, objectives, timelines, and tags.",
  },
  notebook: {
    label: "Notebook",
    plural: "Notebooks",
    description: "Writing spaces with a ready-made entry structure.",
  },
  protocol: {
    label: "Protocol",
    plural: "Protocols",
    description: "Step-by-step methods that open as a structured notebook.",
  },
  experiment: {
    label: "Experiment",
    plural: "Experiments",
    description: "Parameters and context for a reproducible run.",
  },
};

export interface TemplateInput {
  kind: TemplateKind;
  name: string;
  description: string;
  accent?: ResearchTemplate["accent"];
  definition: TemplateDefinition;
}

export interface TemplateOverrides {
  name?: string;
  description?: string;
}

export function createKindForTemplate(kind: TemplateKind): CreateKind {
  if (kind === "project") return "project";
  if (kind === "experiment") return "experiment";
  return "notebook";
}

function safeDuration(startDate: string, targetDate: string): number {
  const start = new Date(startDate);
  const target = new Date(targetDate);
  if (!isValid(start) || !isValid(target)) return 90;
  const days = differenceInCalendarDays(target, start);
  return Math.min(730, Math.max(1, days));
}

/** Build a reusable project template without collaborators or private metadata. */
export function projectTemplateDefinition(project: Project): TemplateDefinition {
  return {
    title: project.title,
    description: project.description,
    objectives: [...project.objectives],
    status: "planning",
    durationDays: safeDuration(project.startDate, project.targetDate),
    tags: [...project.tags],
  };
}

/** Preserve notebook structure and entry titles, but never copy private note bodies. */
export function notebookTemplateDefinition(notebook: Notebook): TemplateDefinition {
  return {
    title: notebook.title,
    description: notebook.description,
    tags: [...notebook.tags],
    entries: notebook.entries.map((entry) => ({ title: entry.title })),
  };
}

export function experimentTemplateDefinition(experiment: Experiment): TemplateDefinition {
  return {
    title: experiment.title,
    description: experiment.description,
    tags: [],
    parameters: structuredClone(experiment.parameters),
  };
}

export function templateToProjectDefaults(template: ResearchTemplate) {
  return {
    title: template.definition.title,
    description: template.definition.description,
    objectives: (template.definition.objectives ?? []).join("\n"),
    status: template.definition.status ?? ("planning" as const),
    tags: template.definition.tags,
    durationDays: template.definition.durationDays ?? 90,
  };
}

export function templateToNotebookDefaults(template: ResearchTemplate) {
  return {
    title: template.definition.title,
    description: template.definition.description,
    tags: template.definition.tags,
    entries: template.definition.entries ?? [],
  };
}

export function templateToExperimentDefaults(template: ResearchTemplate) {
  return {
    title: template.definition.title,
    description: template.definition.description,
    parameters: template.definition.parameters ?? [],
  };
}

export function groupTemplatesByKind(templates: ResearchTemplate[]) {
  const groups: Record<TemplateKind, ResearchTemplate[]> = {
    project: [],
    notebook: [],
    protocol: [],
    experiment: [],
  };
  templates.forEach((template) => groups[template.kind].push(template));
  (Object.keys(groups) as TemplateKind[]).forEach((kind) => {
    groups[kind].sort((a, b) => {
      if (a.system !== b.system) return a.system ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
  });
  return groups;
}

/** A compact, deterministic preview seed derived from the template name. */
export function templatePreviewSeed(template: ResearchTemplate): number {
  return template.id.split("").reduce((sum, character) => sum + character.charCodeAt(0), 0);
}
