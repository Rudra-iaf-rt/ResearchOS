import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AppProviders } from "@/app/providers";
import { AppShell } from "@/components/layout/app-shell";
import { sha256 } from "@/lib/checksum";
import {
  MigrationError,
  PermissionError,
  RestoreValidationError,
  SerializationError,
  StorageQuotaError,
  WorkspaceScopeError,
  errorCode,
} from "@/lib/errors";
import {
  DEMO_DB_KEY,
  loadDatabase,
  saveDatabase,
} from "@/services/mock/storage";
import {
  resetIdentityProvider,
  setIdentityProvider,
} from "@/services/identity";
import { createStaticIdentityProvider } from "@/services/identity/test-provider";
import {
  API_V1_PREFIX,
  transport,
} from "@/services/transport";
import {
  BACKUP_KIND,
  BACKUP_SCHEMA_VERSION,
  EXCLUDED_COLLECTIONS,
  FULL_BACKUP_COLLECTIONS,
} from "@/features/settings/backup-schema";
import {
  createBackup,
  previewRestore,
  restoreBackup,
} from "@/features/settings/data-api";
import { projectsApi } from "@/features/projects/api";
import { commentsApi } from "@/features/comments/api";
import { trashApi } from "@/features/trash/api";
import { searchApi } from "@/features/search/api";
import { dashboardApi } from "@/features/dashboard/api";
import {
  assertActiveWorkspaceRecord,
  scopeDatabaseToWorkspace,
} from "@/features/collaboration/access";

interface BackupEnvelopeShape {
  kind: string;
  schemaVersion: number;
  appVersion: string;
  manifest: {
    workspaceId: string;
    schemaVersion: number;
    checksum: string;
    includedCollections: string[];
    recordCounts: Record<string, number>;
    collectionChecksums?: Record<string, string>;
    complete?: boolean;
    scope?: string;
    excludedCollections?: string[];
    excludedFields?: Record<string, string[]>;
    workspace?: { id: string; name: string; slug: string };
    [key: string]: unknown;
  };
  payload: Record<string, Array<Record<string, unknown>>>;
}

/** Recompute every integrity field so a test can isolate one specific defect. */
function resign(envelope: BackupEnvelopeShape): string {
  const payload = envelope.payload;
  envelope.manifest.checksum = sha256(JSON.stringify(payload));
  envelope.manifest.includedCollections = Object.keys(payload);
  envelope.manifest.recordCounts = Object.fromEntries(
    Object.entries(payload).map(([collection, records]) => [
      collection,
      records.length,
    ]),
  );
  envelope.manifest.collectionChecksums = Object.fromEntries(
    Object.entries(payload).map(([collection, records]) => [
      collection,
      sha256(JSON.stringify(records)),
    ]),
  );
  return JSON.stringify(envelope);
}

async function readEnvelope(): Promise<BackupEnvelopeShape> {
  const result = await createBackup();
  return JSON.parse(result.content) as BackupEnvelopeShape;
}

describe("Phase 7.1 data safety and authorization", () => {
  beforeEach(() => {
    window.localStorage.removeItem(DEMO_DB_KEY);
    resetIdentityProvider();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    resetIdentityProvider();
  });

  describe("persistence failure reporting (B-05)", () => {
    it("throws a quota error and leaves the previous database intact", () => {
      const db = loadDatabase();
      const previous = window.localStorage.getItem(DEMO_DB_KEY);
      db.projects[0].title = "Unsaved title";
      const spy = vi
        .spyOn(Storage.prototype, "setItem")
        .mockImplementation(() => {
          throw new DOMException("full", "QuotaExceededError");
        });

      try {
        expect(() => saveDatabase(db)).toThrow(StorageQuotaError);
        expect(window.localStorage.getItem(DEMO_DB_KEY)).toBe(previous);
      } finally {
        spy.mockRestore();
      }
    });

    it("throws a serialization error for an unserializable database", () => {
      const db = loadDatabase();
      (db as unknown as Record<string, unknown>).circular = db;
      expect(() => saveDatabase(db)).toThrow(SerializationError);
    });

    it("reports a failed migration and does not overwrite the v7 database", () => {
      const legacy = loadDatabase();
      legacy.version = 7;
      const stored = JSON.stringify(legacy);
      window.localStorage.setItem(DEMO_DB_KEY, stored);
      const spy = vi
        .spyOn(Storage.prototype, "setItem")
        .mockImplementation(() => {
          throw new DOMException("full", "QuotaExceededError");
        });

      try {
        expect(() => loadDatabase()).toThrow(MigrationError);
        expect(window.localStorage.getItem(DEMO_DB_KEY)).toBe(stored);
        expect(
          (JSON.parse(window.localStorage.getItem(DEMO_DB_KEY)!) as { version: number })
            .version,
        ).toBe(7);
      } finally {
        spy.mockRestore();
      }
    });
  });

  describe("project cascade delete and restore (B-01)", () => {
    it("moves project-owned reasoning records to Trash and restores them together", async () => {
      const initial = loadDatabase();
      const projectId =
        initial.experiments.find((experiment) => experiment.projectId)?.projectId ??
        initial.projects[0].id;
      const experiments = initial.experiments.filter(
        (experiment) => experiment.projectId === projectId,
      );
      const hypotheses = initial.hypotheses.filter(
        (hypothesis) => hypothesis.projectId === projectId,
      );
      const notebookIds = initial.notebooks
        .filter((notebook) => notebook.projectId === projectId)
        .map((notebook) => notebook.id);

      await projectsApi.remove(projectId);

      const trashed = loadDatabase();
      expect(trashed.projects.some((project) => project.id === projectId)).toBe(false);
      expect(
        trashed.experiments.some((experiment) => experiment.projectId === projectId),
      ).toBe(false);
      expect(
        trashed.hypotheses.some((hypothesis) => hypothesis.projectId === projectId),
      ).toBe(false);

      // Shared library artifacts are unlinked, not deleted.
      notebookIds.forEach((id) => {
        const notebook = trashed.notebooks.find((item) => item.id === id);
        expect(notebook).toBeTruthy();
        expect(notebook?.projectId).toBeNull();
      });

      const item = trashed.trash.find(
        (entry) => entry.artifactType === "project" && entry.artifactId === projectId,
      );
      expect(item).toBeTruthy();
      expect(item?.related.experiments?.map((experiment) => experiment.id)).toEqual(
        experiments.map((experiment) => experiment.id),
      );

      await trashApi.restore(item!.id);

      const restored = loadDatabase();
      expect(restored.projects.some((project) => project.id === projectId)).toBe(true);
      experiments.forEach((experiment) => {
        expect(restored.experiments.some((row) => row.id === experiment.id)).toBe(true);
      });
      hypotheses.forEach((hypothesis) => {
        expect(restored.hypotheses.some((row) => row.id === hypothesis.id)).toBe(true);
      });
    });
  });

  describe("complete backup and secret exclusion (B-02, F-02)", () => {
    it("includes every persisted workspace collection and records exclusions", async () => {
      const envelope = await readEnvelope();

      expect(envelope.kind).toBe(BACKUP_KIND);
      expect(envelope.schemaVersion).toBe(BACKUP_SCHEMA_VERSION);
      expect(envelope.manifest.complete).toBe(true);
      expect(Object.keys(envelope.payload).sort()).toEqual(
        [...FULL_BACKUP_COLLECTIONS].sort(),
      );
      FULL_BACKUP_COLLECTIONS.forEach((collection) => {
        expect(envelope.manifest.includedCollections).toContain(collection);
        expect(Array.isArray(envelope.payload[collection])).toBe(true);
      });
      expect(envelope.manifest.excludedCollections).toEqual(
        expect.arrayContaining([...EXCLUDED_COLLECTIONS]),
      );
      expect(envelope.payload).not.toHaveProperty("user");
      expect(envelope.payload).not.toHaveProperty("workspace");
      expect(envelope.payload).not.toHaveProperty("analytics");
      expect(envelope.payload).not.toHaveProperty("preferences");
    });

    it("never writes credential-shaped fields and lists them in the manifest", async () => {
      const db = loadDatabase();
      (db.projects[0] as unknown as Record<string, unknown>).password =
        "SUPER_SECRET_PASSWORD_VALUE";
      saveDatabase(db);

      const result = await createBackup();
      expect(result.content).not.toContain("SUPER_SECRET_PASSWORD_VALUE");
      const envelope = JSON.parse(result.content) as BackupEnvelopeShape;
      expect(envelope.manifest.excludedFields?.projects).toContain("password");
      expect(envelope.payload.projects[0]).not.toHaveProperty("password");
    });
  });

  describe("validated restore (B-03, G-02)", () => {
    it("rejects a tampered payload and leaves persisted data unchanged", async () => {
      const envelope = await readEnvelope();
      envelope.payload.projects[0].title = "Tampered project title";
      const text = JSON.stringify(envelope);
      const before = window.localStorage.getItem(DEMO_DB_KEY);

      await expect(previewRestore(text)).rejects.toThrow(/checksum/i);
      await expect(restoreBackup(text, "merge")).rejects.toBeInstanceOf(
        RestoreValidationError,
      );
      expect(window.localStorage.getItem(DEMO_DB_KEY)).toBe(before);
    });

    it("rejects unsupported future schema versions", async () => {
      const envelope = await readEnvelope();
      envelope.schemaVersion = BACKUP_SCHEMA_VERSION + 1;
      envelope.manifest.schemaVersion = BACKUP_SCHEMA_VERSION + 1;
      const text = resign(envelope);

      await expect(previewRestore(text)).rejects.toThrow(
        /Unsupported backup schema version/i,
      );
    });

    it("rejects malformed records and duplicate IDs", async () => {
      const envelope = await readEnvelope();
      envelope.payload.projects[0].title = "";
      const malformed = resign(envelope);
      await expect(previewRestore(malformed)).rejects.toThrow(/title/i);

      const duplicate = await readEnvelope();
      duplicate.payload.projects.push(
        structuredClone(duplicate.payload.projects[0]),
      );
      const duplicateText = resign(duplicate);
      await expect(previewRestore(duplicateText)).rejects.toThrow(
        /duplicate record id/i,
      );
    });

    it("rejects foreign-workspace backups unless remapping is explicit", async () => {
      const envelope = await readEnvelope();
      const foreign = "ws_foreign_lab";
      Object.values(envelope.payload).forEach((records) => {
        records.forEach((record) => {
          record.workspaceId = foreign;
        });
      });
      envelope.manifest.workspaceId = foreign;
      if (envelope.manifest.workspace) envelope.manifest.workspace.id = foreign;
      const text = resign(envelope);

      await expect(previewRestore(text)).rejects.toThrow(
        /different workspace|remapping/i,
      );

      const preview = await previewRestore(text, { remapWorkspace: true });
      expect(preview.workspaceMatch).toBe(false);

      const result = await restoreBackup(text, "merge", {
        remapWorkspace: true,
      });
      expect(result.remappedWorkspace).toBe(true);
      const after = loadDatabase();
      expect(after.projects.some((project) => project.workspaceId === foreign)).toBe(
        false,
      );
    });

    it("merges colliding records with new IDs and remaps nested references", async () => {
      const envelope = await readEnvelope();
      const result = await restoreBackup(JSON.stringify(envelope), "merge");

      expect(result.imported).toBeGreaterThan(0);
      const after = loadDatabase();
      const projectIds = new Set(after.projects.map((project) => project.id));
      const projectIdList = after.projects.map((project) => project.id);
      expect(new Set(projectIdList).size).toBe(projectIdList.length);

      after.tasks.forEach((task) => {
        if (task.projectId) expect(projectIds.has(task.projectId)).toBe(true);
      });
      after.experiments.forEach((experiment) => {
        expect(projectIds.has(experiment.projectId)).toBe(true);
      });
    });

    it("clean restore replaces only exported collections and keeps identity data", async () => {
      const envelope = await readEnvelope();
      const originalTitle = String(envelope.payload.projects[0].title);
      const db = loadDatabase();
      db.projects[0].title = "Locally edited before restore";
      db.preferences.gettingStartedDismissedAt = "2026-01-01T00:00:00.000Z";
      saveDatabase(db);
      const workspaceId = db.workspace.id;
      const userId = db.user.id;

      const result = await restoreBackup(JSON.stringify(envelope), "clean");
      expect(result.strategy).toBe("clean");

      const restored = loadDatabase();
      expect(restored.projects[0].title).toBe(originalTitle);
      expect(restored.workspace.id).toBe(workspaceId);
      expect(restored.user.id).toBe(userId);
      expect(restored.preferences.gettingStartedDismissedAt).toBe(
        "2026-01-01T00:00:00.000Z",
      );
    });
  });

  describe("permission enforcement (C-01, C-03, G-01)", () => {
    it("denies viewers mutations at the service layer", async () => {
      setIdentityProvider(createStaticIdentityProvider({ role: "viewer" }));
      const db = loadDatabase();

      await expect(
        projectsApi.create({
          title: "Viewer project",
          description: "",
          objectives: [],
          status: "active",
          startDate: "2026-01-01",
          targetDate: "2026-06-01",
          tags: [],
        }),
      ).rejects.toBeInstanceOf(PermissionError);
      expect(db.projects.some((project) => project.title === "Viewer project")).toBe(
        false,
      );
    });

    it("lets commenters write comments but not moderate threads", async () => {
      setIdentityProvider(createStaticIdentityProvider({ role: "commenter" }));
      const projectId = loadDatabase().projects[0].id;

      const comment = await commentsApi.create({
        artifactType: "project",
        artifactId: projectId,
        body: "Commenter can post this.",
      });
      expect(comment.id).toBeTruthy();

      await expect(commentsApi.resolve(comment.id)).rejects.toBeInstanceOf(
        PermissionError,
      );
    });

    it("lets editors export but reserves restore for owners and admins", async () => {
      const backup = await createBackup();
      setIdentityProvider(createStaticIdentityProvider({ role: "editor" }));

      await expect(
        restoreBackup(backup.content, "merge"),
      ).rejects.toBeInstanceOf(PermissionError);
      expect(errorCode(new PermissionError("denied"))).toBe("PERMISSION_DENIED");
    });
  });

  describe("workspace isolation (C-02, G-01)", () => {
    it("hides and protects records owned by another workspace", async () => {
      const db = loadDatabase();
      const foreignProject = {
        ...structuredClone(db.projects[0]),
        id: "proj_foreign",
        workspaceId: "ws_foreign",
        title: "Foreign secret project",
        status: "active" as const,
      };
      const foreignTask = {
        ...structuredClone(db.tasks[0]),
        id: "task_foreign",
        workspaceId: "ws_foreign",
        projectId: "proj_foreign",
        title: "Foreign secret task",
      };
      db.projects.push(foreignProject);
      db.tasks.push(foreignTask);
      saveDatabase(db);

      const scoped = scopeDatabaseToWorkspace(loadDatabase());
      expect(scoped.projects.some((project) => project.id === "proj_foreign")).toBe(
        false,
      );

      const projects = await projectsApi.list();
      expect(projects.some((project) => project.id === "proj_foreign")).toBe(false);

      const search = await searchApi.search("foreign secret");
      expect(search.projects).toHaveLength(0);
      expect(search.tasks).toHaveLength(0);

      const dashboard = await dashboardApi.get();
      expect(
        dashboard.projects.some(
          (summary) => summary.project.id === "proj_foreign",
        ),
      ).toBe(false);
      expect(dashboard.stats.activeProjects).toBe(
        projects.filter((project) => project.status === "active").length,
      );

      await expect(
        projectsApi.update("proj_foreign", { title: "Hijacked project" }),
      ).rejects.toBeInstanceOf(WorkspaceScopeError);
      expect(() =>
        assertActiveWorkspaceRecord(loadDatabase(), { workspaceId: "ws_foreign" }),
      ).toThrow(WorkspaceScopeError);
    });
  });

  describe("transport boundary (E-01)", () => {
    it("exposes a versioned local adapter that reads and writes through one contract", async () => {
      expect(transport.kind).toBe("local");
      expect(transport.apiVersion).toBe("v1");
      expect(API_V1_PREFIX).toBe("/api/v1");

      const workspaceId = await transport.read((db) => db.workspace.id);
      expect(workspaceId).toBe("ws_northlight");

      const title = await transport.mutate((db) => {
        db.notifications[0].title = "Transport write";
        return db.notifications[0].title;
      });
      expect(title).toBe("Transport write");
      expect(loadDatabase().notifications[0].title).toBe("Transport write");
    });
  });

  describe("accessibility landmarks (D-01)", () => {
    it("renders a skip link that targets the main landmark", () => {
      render(
        <MemoryRouter
          initialEntries={["/app/projects"]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <AppProviders>
            <Routes>
              <Route element={<AppShell />}>
                <Route
                  path="/app/projects"
                  element={<h1>Projects workspace</h1>}
                />
              </Route>
            </Routes>
          </AppProviders>
        </MemoryRouter>,
      );

      const skipLink = screen.getByRole("link", {
        name: /skip to main content/i,
      });
      expect(skipLink).toHaveAttribute("href", "#main");
      const main = document.querySelector("main#main");
      expect(main).toBeInTheDocument();
      expect(main).toContainElement(
        screen.getByRole("heading", { name: "Projects workspace" }),
      );
    });
  });
});
