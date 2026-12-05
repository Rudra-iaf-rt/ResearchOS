import { beforeEach, describe, expect, it } from "vitest";
import {
  DEMO_DB_KEY,
  DEMO_DB_VERSION,
  loadDatabase,
  resetDatabase,
} from "@/services/mock/storage";
import { createSeedDatabase } from "@/services/mock/seed";

describe("demo database migration", () => {
  beforeEach(() => {
    window.localStorage.removeItem(DEMO_DB_KEY);
  });

  it("seeds version 8 with templates, graph, reasoning, collaboration, and integration collections", () => {
    const db = loadDatabase();
    expect(db.version).toBe(DEMO_DB_VERSION);
    expect(db.version).toBe(8);
    expect(db.researchLog.length).toBeGreaterThan(0);
    expect(db.notifications.some((item) => item.kind === "review")).toBe(true);
    expect(db.graphNodes.length).toBeGreaterThan(0);
    expect(db.graphEdges.length).toBeGreaterThan(0);
    expect(db.citations.length).toBeGreaterThan(0);
    expect(db.tasks.some((task) => task.parentTaskId)).toBe(true);
    expect(db.experiments.length).toBeGreaterThan(0);
    expect(db.experimentRuns.length).toBeGreaterThan(0);
    expect(db.hypotheses.length).toBeGreaterThan(0);
    expect(db.evidence.length).toBeGreaterThan(0);
    expect(db.decisions.length).toBeGreaterThan(0);
    expect(db.snapshots.length).toBeGreaterThan(0);
    expect(db.versions.length).toBeGreaterThan(0);
    expect(db.members.length).toBeGreaterThan(0);
    expect(db.reviews.length).toBeGreaterThan(0);
    expect(db.shares.length).toBeGreaterThan(0);
    expect(db.integrations.length).toBeGreaterThan(0);
    expect(db.trash.length).toBeGreaterThan(0);
    expect(db.templates.length).toBeGreaterThan(0);
    expect(db.templates.some((template) => template.system)).toBe(true);
    expect(db.preferences.gettingStartedDismissedAt).toBeNull();
  });

  it("upgrades a stored version 1 database without losing existing records", () => {
    const legacy = createSeedDatabase();
    legacy.version = 1;
    // Simulate a database written before Phase 1.
    delete (legacy as { researchLog?: unknown }).researchLog;
    legacy.notifications = legacy.notifications.filter((item) => item.kind !== "review");
    const originalProjectIds = legacy.projects.map((project) => project.id);
    const originalTaskCount = legacy.tasks.length;

    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();

    expect(upgraded.version).toBe(8);
    expect(upgraded.projects.map((project) => project.id)).toEqual(originalProjectIds);
    expect(upgraded.tasks.length).toBeGreaterThanOrEqual(originalTaskCount);
    expect(upgraded.researchLog.length).toBeGreaterThan(0);
    expect(upgraded.notifications.some((item) => item.kind === "review")).toBe(true);
    expect(upgraded.graphNodes.length).toBeGreaterThan(0);
    expect(upgraded.graphEdges.every((edge) => typeof edge.from === "string")).toBe(true);
    expect(upgraded.citations.length).toBeGreaterThan(0);
    expect(upgraded.experiments.length).toBeGreaterThan(0);
    expect(upgraded.decisions.length).toBeGreaterThan(0);
  });

  it("upgrades a version 2 database in place and keeps tasks and files", () => {
    const legacy = createSeedDatabase();
    legacy.version = 2;
    const originalTask = legacy.tasks[0];
    const originalFileIds = legacy.files.map((file) => file.id);
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();

    expect(upgraded.version).toBe(8);
    expect(upgraded.tasks.find((task) => task.id === originalTask.id)?.title).toBe(
      originalTask.title,
    );
    expect(upgraded.files.map((file) => file.id)).toEqual(originalFileIds);
    expect(upgraded.graphNodes.length).toBeGreaterThan(0);
    expect(upgraded.folders.some((folder) => folder.projectId === "proj_cortical")).toBe(true);
    expect(upgraded.versions.length).toBeGreaterThan(0);
  });

  it("upgrades a version 3 database and keeps graph records intact", () => {
    const legacy = createSeedDatabase();
    legacy.version = 3;
    delete (legacy as { experiments?: unknown }).experiments;
    delete (legacy as { experimentRuns?: unknown }).experimentRuns;
    delete (legacy as { hypotheses?: unknown }).hypotheses;
    delete (legacy as { evidence?: unknown }).evidence;
    delete (legacy as { decisions?: unknown }).decisions;
    delete (legacy as { snapshots?: unknown }).snapshots;
    delete (legacy as { versions?: unknown }).versions;
    const originalGraphNodeIds = legacy.graphNodes.map((node) => node.id);
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();

    expect(upgraded.version).toBe(8);
    expect(upgraded.graphNodes.map((node) => node.id)).toEqual(originalGraphNodeIds);
    expect(upgraded.experiments.length).toBeGreaterThan(0);
    expect(upgraded.experimentRuns.length).toBeGreaterThan(0);
    expect(upgraded.hypotheses.length).toBeGreaterThan(0);
    expect(upgraded.evidence.length).toBeGreaterThan(0);
    expect(upgraded.decisions.length).toBeGreaterThan(0);
    expect(upgraded.snapshots.length).toBeGreaterThan(0);
    expect(upgraded.versions.length).toBeGreaterThan(0);
  });

  it("upgrades a version 4 database through v5 to v6 without losing records", () => {
    const legacy = createSeedDatabase();
    legacy.version = 4;
    delete (legacy as { shares?: unknown }).shares;
    delete (legacy as { shareLinks?: unknown }).shareLinks;
    delete (legacy as { shareInvitations?: unknown }).shareInvitations;
    delete (legacy as { reviews?: unknown }).reviews;
    delete (legacy as { comments?: unknown }).comments;
    delete (legacy as { integrations?: unknown }).integrations;
    delete (legacy as { apiKeys?: unknown }).apiKeys;
    delete (legacy as { webhooks?: unknown }).webhooks;
    delete (legacy as { importJobs?: unknown }).importJobs;
    delete (legacy as { trash?: unknown }).trash;
    delete (legacy as { members?: unknown }).members;
    delete (legacy as { memberInvitations?: unknown }).memberInvitations;
    const originalProjectIds = legacy.projects.map((project) => project.id);
    const originalExperimentIds = legacy.experiments.map((experiment) => experiment.id);
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();

    expect(upgraded.version).toBe(8);
    expect(upgraded.projects.map((project) => project.id)).toEqual(originalProjectIds);
    expect(upgraded.experiments.map((experiment) => experiment.id)).toEqual(
      originalExperimentIds,
    );
    expect(upgraded.shares.length).toBeGreaterThan(0);
    expect(upgraded.shareLinks.length).toBeGreaterThan(0);
    expect(upgraded.reviews.length).toBeGreaterThan(0);
    expect(upgraded.comments.length).toBeGreaterThan(0);
    expect(upgraded.integrations.length).toBeGreaterThan(0);
    expect(upgraded.webhooks.length).toBeGreaterThan(0);
    expect(upgraded.importJobs.length).toBeGreaterThan(0);
    expect(upgraded.trash.length).toBeGreaterThan(0);
    expect(upgraded.members.length).toBeGreaterThan(0);
    expect(upgraded.templates.length).toBeGreaterThan(0);
  });

  it("upgrades a version 5 database to v6 and adds templates without losing records", () => {
    const legacy = createSeedDatabase();
    legacy.version = 5;
    delete (legacy as { templates?: unknown }).templates;
    delete (legacy.preferences as { gettingStartedDismissedAt?: unknown })
      .gettingStartedDismissedAt;
    const originalProjectIds = legacy.projects.map((project) => project.id);
    const originalNotebookIds = legacy.notebooks.map((notebook) => notebook.id);
    const originalLogIds = legacy.researchLog.map((entry) => entry.id);
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();

    expect(upgraded.version).toBe(8);
    expect(upgraded.projects.map((project) => project.id)).toEqual(originalProjectIds);
    expect(upgraded.notebooks.map((notebook) => notebook.id)).toEqual(originalNotebookIds);
    expect(upgraded.researchLog.map((entry) => entry.id)).toEqual(originalLogIds);
    expect(upgraded.templates.length).toBeGreaterThan(0);
    expect(upgraded.templates.every((template) => template.system)).toBe(true);
    expect(upgraded.preferences.gettingStartedDismissedAt).toBeNull();
  });

  it("upgrades a version 6 database to v7 and adds integration lifecycle collections", () => {
    const legacy = createSeedDatabase();
    legacy.version = 6;
    delete (legacy as { integrationSyncJobs?: unknown }).integrationSyncJobs;
    delete (legacy as { integrationExternalRecords?: unknown })
      .integrationExternalRecords;
    delete (legacy as { exportJobs?: unknown }).exportJobs;
    delete (legacy as { backupManifests?: unknown }).backupManifests;
    delete (legacy as { webhookDeliveries?: unknown }).webhookDeliveries;
    legacy.apiKeys = [
      {
        id: "api_key_legacy",
        workspaceId: "ws_northlight",
        name: "Legacy key",
        prefix: "demo_not_a_real_key",
        lastFour: "abcd",
        scopes: ["papers:read"],
        createdBy: legacy.user.id,
        createdAt: new Date().toISOString(),
        revokedAt: null,
      } as (typeof legacy.apiKeys)[number],
    ];
    const originalProjectIds = legacy.projects.map((project) => project.id);
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();

    expect(upgraded.version).toBe(8);
    expect(upgraded.projects.map((project) => project.id)).toEqual(originalProjectIds);
    expect(upgraded.integrationSyncJobs).toEqual([]);
    expect(upgraded.integrationExternalRecords).toEqual([]);
    expect(upgraded.exportJobs).toEqual([]);
    expect(upgraded.backupManifests).toEqual([]);
    expect(upgraded.webhookDeliveries).toEqual([]);
    const key = upgraded.apiKeys.find((item) => item.id === "api_key_legacy");
    expect(key?.expiresAt).toBeNull();
    expect(key?.lastUsedAt).toBeNull();
    expect(key?.usageCount).toBe(0);
  });

  it("upgrades a version 7 database to v8 with deterministic workspace ownership", () => {
    const legacy = createSeedDatabase();
    legacy.version = 7;
    legacy.projects = legacy.projects.map((project) => {
      const { workspaceId: _workspaceId, createdBy: _createdBy, updatedBy: _updatedBy, ...rest } =
        project as typeof project & {
          workspaceId?: string;
          createdBy?: string;
          updatedBy?: string;
        };
      return rest;
    });
    legacy.templates = legacy.templates.map((template) => {
      if (!template.system) return template;
      const {
        workspaceId: _templateWorkspaceId,
        createdBy: _templateCreatedBy,
        updatedBy: _templateUpdatedBy,
        ...rest
      } = template as typeof template & {
        workspaceId?: string;
        createdBy?: string;
        updatedBy?: string;
      };
      return rest;
    });
    const originalProjectIds = legacy.projects.map((project) => project.id);
    const originalTaskIds = legacy.tasks.map((task) => task.id);
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(legacy));

    const upgraded = loadDatabase();
    expect(upgraded.version).toBe(8);
    expect(upgraded.projects.map((project) => project.id)).toEqual(originalProjectIds);
    expect(upgraded.tasks.map((task) => task.id)).toEqual(originalTaskIds);
    expect(upgraded.projects.every((project) => project.workspaceId === "ws_northlight")).toBe(
      true,
    );
    expect(upgraded.projects.every((project) => Boolean(project.createdBy))).toBe(true);
    expect(
      upgraded.templates
        .filter((template) => template.system)
        .every((template) => !("workspaceId" in template) || !template.workspaceId),
    ).toBe(true);

    // Re-running the migration must be a no-op that preserves provenance.
    const second = loadDatabase();
    expect(second.version).toBe(8);
    expect(second.projects.map((project) => project.createdBy)).toEqual(
      upgraded.projects.map((project) => project.createdBy),
    );
  });

  it("resets the database back to the seeded state", () => {
    const db = loadDatabase();
    db.projects = [];
    window.localStorage.setItem(DEMO_DB_KEY, JSON.stringify(db));

    const reset = resetDatabase();
    expect(reset.projects.length).toBeGreaterThan(0);
    expect(loadDatabase().projects.length).toBeGreaterThan(0);
  });
});
