import { beforeEach, describe, expect, it } from "vitest";
import { DEMO_DB_KEY, loadDatabase } from "@/services/mock/storage";
import { createSeedTemplates } from "@/services/mock/template-seed";
import { projectsApi } from "@/features/projects/api";
import { notebooksApi } from "@/features/notebooks/api";
import { templatesApi } from "./api";
import {
  createKindForTemplate,
  groupTemplatesByKind,
  templateKindMeta,
  templateToExperimentDefaults,
  templateToNotebookDefaults,
  templateToProjectDefaults,
} from "./lib";

describe("system template seed", () => {
  it("ships read-only templates for every kind", () => {
    const templates = createSeedTemplates();
    const kinds = new Set(templates.map((template) => template.kind));

    expect(templates.length).toBeGreaterThanOrEqual(10);
    expect(templates.every((template) => template.system)).toBe(true);
    expect(kinds).toEqual(new Set(["project", "notebook", "protocol", "experiment"]));
    expect(new Set(templates.map((template) => template.id)).size).toBe(templates.length);
    Object.values(templateKindMeta).forEach((meta) => {
      expect(meta.label.length).toBeGreaterThan(0);
    });
  });

  it("maps template kinds to the existing creation dialogs", () => {
    expect(createKindForTemplate("project")).toBe("project");
    expect(createKindForTemplate("notebook")).toBe("notebook");
    expect(createKindForTemplate("protocol")).toBe("notebook");
    expect(createKindForTemplate("experiment")).toBe("experiment");
  });
});

describe("template service", () => {
  beforeEach(() => {
    window.localStorage.removeItem(DEMO_DB_KEY);
  });

  it("lists seeded templates and persists a user template", async () => {
    const seeded = await templatesApi.list();
    expect(seeded.length).toBeGreaterThanOrEqual(10);
    expect(seeded.every((template) => template.system)).toBe(true);

    const created = await templatesApi.create({
      kind: "project",
      name: "My replication plan",
      description: "A reusable plan for replication studies in this lab.",
      definition: {
        title: "Replication plan",
        description: "Replicate a finding with a pre-specified analysis.",
        tags: ["Replication", " Planning "],
        objectives: ["Pre-register", "Collect data"],
        status: "planning",
        durationDays: 60,
      },
    });

    expect(created.system).toBe(false);
    expect(created.definition.tags).toEqual(["Replication", "Planning"]);

    const listed = await templatesApi.list();
    expect(listed.some((template) => template.id === created.id)).toBe(true);

    const stored = loadDatabase();
    expect(stored.templates.some((template) => template.id === created.id)).toBe(true);
    expect(window.localStorage.getItem(DEMO_DB_KEY)).toContain(created.id);
  });

  it("updates and deletes a user template", async () => {
    const created = await templatesApi.create({
      kind: "notebook",
      name: "Weekly lab notes",
      description: "A recurring notebook for the weekly lab meeting.",
      definition: {
        title: "Lab notes",
        description: "Notes from the weekly meeting.",
        tags: ["Meeting"],
        entries: [{ title: "Agenda" }],
      },
    });

    const updated = await templatesApi.update(created.id, {
      name: "Weekly group notes",
      description: "Updated description for the weekly group meeting.",
    });
    expect(updated.name).toBe("Weekly group notes");
    expect(updated.updatedAt >= created.updatedAt).toBe(true);

    await templatesApi.remove(created.id);
    const listed = await templatesApi.list();
    expect(listed.some((template) => template.id === created.id)).toBe(false);
  });

  it("protects system templates from updates and deletes", async () => {
    const system = (await templatesApi.list()).find((template) => template.system);
    expect(system).toBeDefined();

    await expect(
      templatesApi.update(system!.id, { name: "Changed" }),
    ).rejects.toThrow(/read-only/i);
    await expect(templatesApi.remove(system!.id)).rejects.toThrow(/cannot be deleted/i);
  });

  it("validates template names and descriptions", async () => {
    await expect(
      templatesApi.create({
        kind: "project",
        name: "ab",
        description: "A long enough description.",
        definition: { title: "Title", description: "", tags: [] },
      }),
    ).rejects.toThrow(/at least 3 characters/i);

    await expect(
      templatesApi.create({
        kind: "project",
        name: "Valid name",
        description: "short",
        definition: { title: "Title", description: "", tags: [] },
      }),
    ).rejects.toThrow(/at least 10 characters/i);
  });

  it("derives a project template without collaborators", async () => {
    const projects = await projectsApi.list();
    const project = projects[0];
    const created = await templatesApi.createFromProject(project.id, {
      name: "Project-derived template",
      description: "Derived from an existing project for reuse.",
    });

    expect(created.definition.objectives).toEqual(project.objectives);
    expect(created.definition.durationDays).toBeGreaterThan(0);
    expect(created.definition).not.toHaveProperty("members");
    expect(created.definition).not.toHaveProperty("owner");
    expect(created.definition.status).toBe("planning");
  });

  it("derives a notebook template with entry titles but not private note bodies", async () => {
    const notebooks = await notebooksApi.list();
    const notebook = notebooks.find((item) => item.entries.length > 0);
    expect(notebook).toBeDefined();

    const created = await templatesApi.createFromNotebook(notebook!.id, {
      name: "Notebook-derived template",
      description: "Derived from an existing notebook for reuse.",
    });

    expect(created.definition.entries?.map((entry) => entry.title)).toEqual(
      notebook!.entries.map((entry) => entry.title),
    );
    expect(created.definition.entries?.every((entry) => entry.content === undefined)).toBe(
      true,
    );
  });

  it("groups templates by kind with system templates first", () => {
    const templates = createSeedTemplates();
    const groups = groupTemplatesByKind(templates);

    expect(groups.project.length).toBeGreaterThan(0);
    expect(groups.notebook.length).toBeGreaterThan(0);
    expect(groups.protocol.length).toBeGreaterThan(0);
    expect(groups.experiment.length).toBeGreaterThan(0);
    Object.values(groups).forEach((group) => {
      const firstUserIndex = group.findIndex((template) => !template.system);
      if (firstUserIndex !== -1) {
        expect(group.slice(firstUserIndex).every((template) => !template.system)).toBe(true);
      }
    });
  });
});

describe("template prefill mappers", () => {
  const [projectTemplate] = createSeedTemplates().filter(
    (template) => template.kind === "project",
  );
  const notebookTemplate = createSeedTemplates().find(
    (template) => template.kind === "notebook",
  )!;
  const experimentTemplate = createSeedTemplates().find(
    (template) => template.kind === "experiment",
  )!;

  it("maps project templates into editable form defaults", () => {
    const values = templateToProjectDefaults(projectTemplate);
    expect(values.title).toBe(projectTemplate.definition.title);
    expect(values.objectives).toBe(projectTemplate.definition.objectives?.join("\n"));
    expect(values.durationDays).toBeGreaterThan(0);
  });

  it("maps notebook templates into entry seeds", () => {
    const values = templateToNotebookDefaults(notebookTemplate);
    expect(values.entries.length).toBeGreaterThan(0);
    expect(values.entries[0].title.length).toBeGreaterThan(0);
  });

  it("maps experiment templates into parameters", () => {
    const values = templateToExperimentDefaults(experimentTemplate);
    expect(values.parameters.length).toBeGreaterThan(0);
    expect(values.parameters.every((parameter) => parameter.key.length > 0)).toBe(true);
  });
});
