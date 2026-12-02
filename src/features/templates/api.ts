import type {
  ResearchTemplate,
  TemplateDefinition,
} from "@/types";
import { uid } from "@/lib/format";
import { mutateDb, readDb } from "@/services/mock/client";
import { assertPermission, identityProvider } from "@/services/identity";
import {
  experimentTemplateDefinition,
  notebookTemplateDefinition,
  projectTemplateDefinition,
  type TemplateInput,
  type TemplateOverrides,
} from "./lib";

async function requireWrite() {
  const identity = await identityProvider.getIdentity();
  assertPermission(identity, "artifact:write");
  return identity;
}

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
    readDb((db) =>
      [...db.templates].sort((a, b) => {
        if (a.system !== b.system) return a.system ? -1 : 1;
        return a.name.localeCompare(b.name);
      }),
    ),

  get: (id: string): Promise<ResearchTemplate> =>
    readDb((db) => {
      const template = db.templates.find((item) => item.id === id);
      if (!template) throw new Error("Template not found");
      return template;
    }),

  create: async (input: TemplateInput): Promise<ResearchTemplate> => {
    const identity = await requireWrite();
    assertValidTemplate(input.name, input.description);
    const now = new Date().toISOString();
    const template: ResearchTemplate = {
      id: uid("tpl"),
      workspaceId: identity.workspace.id,
      kind: input.kind,
      name: input.name.trim(),
      description: input.description.trim(),
      system: false,
      accent: input.accent ?? "teal",
      definition: cleanDefinition(input.definition),
      createdBy: identity.user.id,
      createdAt: now,
      updatedAt: now,
    };
    return mutateDb((db) => {
      db.templates.unshift(template);
      return template;
    });
  },

  update: async (
    id: string,
    input: Partial<Omit<TemplateInput, "kind">>,
  ): Promise<ResearchTemplate> => {
    await requireWrite();
    return mutateDb((db) => {
      const template = db.templates.find((item) => item.id === id);
      if (!template) throw new Error("Template not found");
      if (template.system) {
        throw new Error("System templates are read-only. Duplicate it to make changes.");
      }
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
    await requireWrite();
    return mutateDb((db) => {
      const template = db.templates.find((item) => item.id === id);
      if (!template) throw new Error("Template not found");
      if (template.system) {
        throw new Error("System templates cannot be deleted.");
      }
      db.templates = db.templates.filter((item) => item.id !== id);
      return { id };
    });
  },

  createFromProject: async (
    projectId: string,
    overrides: TemplateOverrides = {},
  ): Promise<ResearchTemplate> => {
    const project = await readDb((db) =>
      db.projects.find((item) => item.id === projectId),
    );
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
    const notebook = await readDb((db) =>
      db.notebooks.find((item) => item.id === notebookId),
    );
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
    const experiment = await readDb((db) =>
      db.experiments.find((item) => item.id === experimentId),
    );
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
