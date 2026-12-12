/// <reference types="node" />
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { describe, expect, it } from "vitest";
import type { ResearchDatabase } from "@/types";
import type { WorkspaceTransport } from "@/services/contracts";
import { createCutoverClient } from "./client";
import { createLocalStorageIdMapStore } from "./idmap";
import { WRITABLE_CUTOVER_SPECS } from "./scope";
import { makeDatabase } from "./testing";
import { createCutoverTransport } from "./transport";
import type { ServerRow } from "./types";

/**
 * Real-server cutover rehearsal for WP-12.
 *
 * Skipped unless a running v1 server and a migrated staging workspace are
 * supplied:
 *
 *   RESEARCHOS_CUTOVER_BASE_URL=http://127.0.0.1:8011
 *   RESEARCHOS_CUTOVER_WORKSPACE_ID=<staging workspace uuid>
 *   RESEARCHOS_CUTOVER_REPORT_OUT=cutover_run_report.json     (optional)
 *   RESEARCHOS_CUTOVER_MIRROR_OUT=cutover_local_mirror.json   (optional)
 *
 * The rehearsal writes only rows it creates itself, verifies them through the
 * same v1 API, demonstrates rollback to local mode, and removes what it can.
 * It never touches ETL-imported rows.
 */
const baseUrl = process.env.RESEARCHOS_CUTOVER_BASE_URL ?? "";
const workspaceId = process.env.RESEARCHOS_CUTOVER_WORKSPACE_ID ?? "";
const reportOut = process.env.RESEARCHOS_CUTOVER_REPORT_OUT ?? "";
const mirrorOut = process.env.RESEARCHOS_CUTOVER_MIRROR_OUT ?? "";
const configured = Boolean(baseUrl && workspaceId);

function stream(
  db: ResearchDatabase,
  key: keyof ResearchDatabase,
): Record<string, unknown>[] {
  return db[key] as unknown as Record<string, unknown>[];
}

function byTitle(rows: readonly ServerRow[], title: string): ServerRow | undefined {
  return rows.find((row) => row.title === title);
}

function writeJson(path: string, value: unknown): void {
  if (!path) return;
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, `${JSON.stringify(value, null, 2)}\n`, "utf8");
}

describe.skipIf(!configured)("WP-12 real-server cutover rehearsal", () => {
  it(
    "creates, updates, soft-deletes, verifies the mirror, and rolls back to local",
    async () => {
      const runId = `${Date.now()}`;
      const projectTitle = `WP12 Rehearsal Project ${runId}`;
      const taskTitle = `WP12 Rehearsal Task ${runId}`;
      const notebookTitle = `WP12 Rehearsal Notebook ${runId}`;
      const entryTitle = `WP12 Rehearsal Entry ${runId}`;
      const localProject = `wp12-project-${runId}`;
      const localTask = `wp12-task-${runId}`;
      const localNotebook = `wp12-notebook-${runId}`;
      const localEntry = `wp12-entry-${runId}`;

      const client = createCutoverClient({ baseUrl, workspaceId, pageSize: 200 });
      const state = { db: makeDatabase() };
      const mirrorWrites: number[] = [];
      const persist = (db: ResearchDatabase): void => {
        if (!mirrorOut) return;
        writeJson(mirrorOut, db);
        mirrorWrites.push(1);
      };

      const transport = createCutoverTransport({
        config: {
          enabled: true,
          baseUrl,
          workspaceId,
          reason: "WP-12 rehearsal",
        },
        client,
        read: () => state.db,
        write: (next) => {
          state.db = next;
          persist(next);
        },
        idMapStore: createLocalStorageIdMapStore(workspaceId),
        logger: { warn: () => {}, info: () => {} },
        wait: async () => {},
      });

      const steps: Array<{ step: string; at: string; ok: boolean }> = [];
      const mark = (step: string, ok: boolean): void => {
        steps.push({ step, at: new Date().toISOString(), ok });
      };

      let cleanupReport: { removed: string[]; errors: string[] } = {
        removed: [],
        errors: [],
      };

      try {
        // 1. Create a project, task, notebook, and nested notebook entry.
        await transport.mutate((draft) => {
          stream(draft, "projects").push({
            id: localProject,
            title: projectTitle,
            description: "created by WP-12 rehearsal",
            objectives: ["prove the create path"],
            status: "planning",
            progress: 10,
            tags: ["wp12"],
            startDate: "2026-12-10",
            targetDate: "2027-01-10",
            accent: "teal",
          });
          stream(draft, "tasks").push({
            id: localTask,
            title: taskTitle,
            description: "rehearsal task",
            status: "todo",
            priority: "medium",
            projectId: localProject,
            dueDate: "2027-01-05",
            tags: [],
          });
          stream(draft, "notebooks").push({
            id: localNotebook,
            title: notebookTitle,
            description: "rehearsal notebook",
            projectId: localProject,
            tags: ["wp12"],
            favorite: false,
            entries: [
              {
                id: localEntry,
                title: entryTitle,
                content: "<p>created</p>",
                createdAt: new Date().toISOString(),
                updatedAt: new Date().toISOString(),
              },
            ],
          });
        });
        mark("create", true);

        const projectServer = byTitle(await client.list("projects"), projectTitle);
        const notebookServer = byTitle(await client.list("notebooks"), notebookTitle);
        const taskServer = byTitle(await client.list("tasks"), taskTitle);
        const entryServer = (
          await client.list("notebook-entries")
        ).find(
          (row) => row.title === entryTitle && row.notebookId === notebookServer?.id,
        );

        expect(projectServer).toBeDefined();
        expect(notebookServer).toBeDefined();
        expect(taskServer).toBeDefined();
        expect(entryServer).toBeDefined();
        expect(taskServer?.projectId).toBe(projectServer?.id);
        expect(entryServer?.notebookId).toBe(notebookServer?.id);
        expect(entryServer?.content).toBe("<p>created</p>");

        // 2. Update the project, task, and nested entry.
        await transport.mutate((draft) => {
          const project = stream(draft, "projects").find(
            (row) => row.id === localProject,
          );
          if (project) {
            project.description = "updated by WP-12 rehearsal";
            project.progress = 55;
          }
          const task = stream(draft, "tasks").find((row) => row.id === localTask);
          if (task) task.status = "in-progress";
          const notebook = stream(draft, "notebooks").find(
            (row) => row.id === localNotebook,
          );
          const entries = notebook?.entries as Record<string, unknown>[] | undefined;
          const entry = entries?.find((row) => row.id === localEntry);
          if (entry) entry.content = "<p>updated</p>";
        });
        mark("update", true);

        const updatedProject = byTitle(await client.list("projects"), projectTitle);
        const updatedTask = byTitle(await client.list("tasks"), taskTitle);
        const updatedEntry = (
          await client.list("notebook-entries")
        ).find(
          (row) => row.title === entryTitle && row.notebookId === notebookServer?.id,
        );
        expect(updatedProject?.description).toBe("updated by WP-12 rehearsal");
        expect(updatedProject?.progress).toBe(55);
        expect(updatedProject?.version).toBe(2);
        expect(updatedTask?.status).toBe("in-progress");
        expect(updatedEntry?.content).toBe("<p>updated</p>");

        // 3. Soft-delete the task and confirm the server trash stream.
        await transport.mutate((draft) => {
          const task = stream(draft, "tasks").find((row) => row.id === localTask);
          if (task) task.deletedAt = new Date().toISOString();
        });
        mark("soft-delete", true);

        expect(byTitle(await client.list("tasks"), taskTitle)).toBeUndefined();
        const trash = await client.list("trash");
        expect(
          trash.some(
            (row) =>
              row.artifactType === "task" && row.artifactId === taskServer?.id,
          ),
        ).toBe(true);

        // 4. Rollback rehearsal: with the flag off, the local mirror keeps
        // working and the server sees no additional request.
        const serverCounts = async () => ({
          projects: (await client.list("projects")).length,
          tasks: (await client.list("tasks")).length,
          notebooks: (await client.list("notebooks")).length,
          entries: (await client.list("notebook-entries")).length,
        });
        const beforeRollback = await serverCounts();
        const requestsBeforeRollback = client.stats().requests;

        const localTransport: WorkspaceTransport = {
          kind: "local",
          apiVersion: "v1",
          read: async (selector) => selector(state.db),
          mutate: async (updater) => {
            const next = structuredClone(state.db);
            const result = updater(next);
            state.db = next;
            persist(next);
            return result;
          },
        };
        await localTransport.mutate((draft) => {
          stream(draft, "notifications").push({
            id: `wp12-local-only-${runId}`,
            kind: "system",
            title: "WP12 local-only rollback write",
            description: "written while cutover was off",
            read: false,
            href: null,
          });
        });

        expect(client.stats().requests).toBe(requestsBeforeRollback);
        expect(await serverCounts()).toEqual(beforeRollback);
        expect(
          stream(state.db, "notifications").some(
            (row) => row.id === `wp12-local-only-${runId}`,
          ),
        ).toBe(true);
        mark("rollback", true);

        // 5. The local mirror retained every cutover write plus the rollback write.
        const mirrorProject = stream(state.db, "projects").find(
          (row) => row.id === localProject,
        );
        const mirrorTask = stream(state.db, "tasks").find(
          (row) => row.id === localTask,
        );
        const mirrorNotebook = stream(state.db, "notebooks").find(
          (row) => row.id === localNotebook,
        );
        const mirrorEntry = (
          mirrorNotebook?.entries as Record<string, unknown>[] | undefined
        )?.find((row) => row.id === localEntry);
        expect(mirrorProject?.description).toBe("updated by WP-12 rehearsal");
        expect(mirrorProject?.progress).toBe(55);
        expect(mirrorTask?.deletedAt).toBeTruthy();
        expect(mirrorEntry?.content).toBe("<p>updated</p>");
        mark("mirror", true);

        // 6. Remove the active rehearsal rows in dependency order.
        const map = transport.idMap();
        const removed: string[] = [];
        const errors: string[] = [];
        const cleanupOrder = ["notebookEntries", "notebooks", "tasks", "projects"];
        for (const collection of cleanupOrder) {
          const spec = WRITABLE_CUTOVER_SPECS.find(
            (candidate) => candidate.collection === collection,
          );
          const entries = map[collection] ?? {};
          for (const [localId, entry] of Object.entries(entries)) {
            if (!spec) continue;
            try {
              await client.remove(spec.path, entry.serverId, entry.version);
              removed.push(`${collection}:${localId}`);
            } catch (error) {
              errors.push(
                `${collection}:${localId}: ${
                  error instanceof Error ? error.message : String(error)
                }`,
              );
            }
          }
        }
        cleanupReport = { removed, errors };
        mark("cleanup", errors.length === 0);

        expect(byTitle(await client.list("projects"), projectTitle)).toBeUndefined();
        expect(byTitle(await client.list("notebooks"), notebookTitle)).toBeUndefined();

        const stats = transport.stats();
        expect(stats.conflicts).toBe(0);
        expect(stats.errors).toBe(0);
        expect(stats.creates).toBeGreaterThanOrEqual(4);
        expect(stats.updates).toBeGreaterThanOrEqual(3);
        expect(stats.deletes).toBeGreaterThanOrEqual(1);

        writeJson(reportOut, {
          kind: "researchos.cutover_run_report",
          version: 1,
          generatedAt: new Date().toISOString(),
          mode: "server",
          baseUrl,
          workspaceId,
          runId,
          steps,
          stats,
          serverIds: {
            project: projectServer?.id ?? null,
            task: taskServer?.id ?? null,
            notebook: notebookServer?.id ?? null,
            entry: entryServer?.id ?? null,
          },
          rollback: {
            serverCountsUnchanged: true,
            serverRequestsUnchanged: requestsBeforeRollback,
            localMirrorWrites: mirrorWrites.length,
          },
          cleanup: cleanupReport,
          passed: steps.every((step) => step.ok),
        });
      } finally {
        // Best-effort cleanup even if an assertion failed mid-rehearsal.
        if (cleanupReport.removed.length === 0) {
          const map = transport.idMap();
          for (const collection of ["notebookEntries", "notebooks", "tasks", "projects"]) {
            const spec = WRITABLE_CUTOVER_SPECS.find(
              (candidate) => candidate.collection === collection,
            );
            if (!spec) continue;
            for (const entry of Object.values(map[collection] ?? {})) {
              try {
                await client.remove(spec.path, entry.serverId, entry.version);
              } catch {
                // A row already deleted by the main path is expected here.
              }
            }
          }
        }
      }
    },
    180_000,
  );
});
