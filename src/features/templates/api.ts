import type {
  ResearchTemplate,
  TemplateDefinition,
} from "@/types";
import { uid } from "@/lib/format";
import { transport } from "@/services/transport";
import {
  assertActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";
import {
  experimentTemplateDefinition,
  notebookTemplateDefinition,
  projectTemplateDefinition,
  type TemplateInput,
  type TemplateOverrides,
} from "./lib";

function cleanDefinition(definition: TemplateDefinition): TemplateDefinition {
  return {
    ...structuredClone(definition),
    title: definition.title.trim(),
    description: definition.description.trim(),
    tags: definition.tags.map((tag) => tag.trim()).filter(Boolean),
  };
}

function assertValidTemplate(name: string, description: string) {
  if (name.trim().length < 3) {
    throw new Error("Give the template a name of at least 3 characters.");
  }
  if (description.trim().length < 10) {
    throw new Error("Describe the template in at least 10 characters.");
  }
}

export const templatesApi = {
  list: (): Promise<ResearchTemplate[]> =>
    transport.read((db) =>
      db.templates
        .filter(
          (template) =>
            template.system ||
            !template.workspaceId ||
            template.workspaceId === db.workspace.id,
        )
        .sort((a, b) => {
          if (a.system !== b.system) return a.system ? -1 : 1;
          return a.name.localeCompare(b.name);
        }),
    ),

  get: (id: string): Promise<ResearchTemplate> =>
    transport.read((db) => {
      const template = db.templates.find((item) => item.id === id);
      if (!template) throw new Error("Template not found");
      if (!template.system && template.workspaceId) {
        assertActiveWorkspaceRecord(db, template);
      }
      return template;
    }),

  create: async (input: TemplateInput): Promise<ResearchTemplate> => {
    assertValidTemplate(input.name, input.description);
    return mutateAuthorized("artifact:write", (db) => {
      const now = new Date().toISOString();
      const template: ResearchTemplate = {
        id: uid("tpl"),
        workspaceId: db.workspace.id,
        kind: input.kind,
        name: input.name.trim(),
        description: input.description.trim(),
        system: false,
        accent: input.accent ?? "teal",
        definition: cleanDefinition(input.definition),
        createdBy: db.user.id,
        createdAt: now,
        updatedAt: now,
      };
      db.templates.unshift(template);
      return template;
    });
  },

  update: async (
    id: string,
    input: Partial<Omit<TemplateInput, "kind">>,
  ): Promise<ResearchTemplate> => {
    return mutateAuthorized("artifact:write", (db) => {
      const template = db.templates.find((item) => item.id === id);
      if (!template) throw new Error("Template not found");
      if (template.system) {
        throw new Error("System templates are read-only. Duplicate it to make changes.");
      }
      assertActiveWorkspaceRecord(db, template);
      if (input.name !== undefined) {
        assertValidTemplate(input.name, input.description ?? template.description);
        template.name = input.name.trim();
      }
      if (input.description !== undefined) {
        assertValidTemplate(input.name ?? template.name, input.description);
        template.description = input.description.trim();
      }
      if (input.accent !== undefined) template.accent = input.accent;
      if (input.definition !== undefined) {
        template.definition = cleanDefinition(input.definition);
      }
      template.updatedAt = new Date().toISOString();
      return template;
    });
  },

  remove: async (id: string) => {
    return mutateAuthorized("artifact:delete", (db) => {
      const template = db.templates.find((item) => item.id === id);
      if (!template) throw new Error("Template not found");
      if (template.system) {
        throw new Error("System templates cannot be deleted.");
      }
      assertActiveWorkspaceRecord(db, template);
      db.templates = db.templates.filter((item) => item.id !== id);
      return { id };
    });
  },

  createFromProject: async (
    projectId: string,
    overrides: TemplateOverrides = {},
  ): Promise<ResearchTemplate> => {
    const project = await transport.read((db) => {
      const found = db.projects.find((item) => item.id === projectId);
      if (!found) throw new Error("Project not found");
      assertActiveWorkspaceRecord(db, found);
      return found;
    });
    if (!project) throw new Error("Project not found");
    return templatesApi.create({
      kind: "project",
      name: overrides.name ?? `${project.title} template`,
      description:
        overrides.description ?? `Reusable structure derived from ${project.title}.`,
      accent: project.accent,
      definition: projectTemplateDefinition(project),
    });
  },

  createFromNotebook: async (
    notebookId: string,
    overrides: TemplateOverrides = {},
  ): Promise<ResearchTemplate> => {
    const notebook = await transport.read((db) => {
      const found = db.notebooks.find((item) => item.id === notebookId);
      if (!found) throw new Error("Notebook not found");
      assertActiveWorkspaceRecord(db, found);
      return found;
    });
    if (!notebook) throw new Error("Notebook not found");
    return templatesApi.create({
      kind: "notebook",
      name: overrides.name ?? `${notebook.title} template`,
      description:
        overrides.description ??
        `Reusable entry structure derived from ${notebook.title}. Note bodies are not copied.`,
      accent: "indigo",
      definition: notebookTemplateDefinition(notebook),
    });
  },

  createFromExperiment: async (
    experimentId: string,
    overrides: TemplateOverrides = {},
  ): Promise<ResearchTemplate> => {
    const experiment = await transport.read((db) => {
      const found = db.experiments.find((item) => item.id === experimentId);
      if (!found) throw new Error("Experiment not found");
      assertActiveWorkspaceRecord(db, found);
      return found;
    });
    if (!experiment) throw new Error("Experiment not found");
    return templatesApi.create({
      kind: "experiment",
      name: overrides.name ?? `${experiment.title} template`,
      description:
        overrides.description ??
        `Reusable parameters derived from ${experiment.title}.`,
      accent: "amber",
      definition: experimentTemplateDefinition(experiment),
    });
  },
};
