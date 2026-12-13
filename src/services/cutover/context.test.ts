import { describe, expect, it } from "vitest";
import type { ResearchDatabase } from "@/types";
import {
  createCutoverWorkspaceContext,
  createCutoverWorkspaceRegistry,
  type CutoverWorkspaceContext,
} from "./context";
import { CUTOVER_ID_MAP_KEY_PREFIX } from "./idmap";
import { CUTOVER_JOURNAL_KEY_PREFIX } from "./journal";
import { CUTOVER_SYNC_KEY_PREFIX } from "./sync";
import { createFakeClient, makeDatabase, type FakeCutoverClient } from "./testing";

const BASE_URL = "http://127.0.0.1:8011";
const WORKSPACE_A = "0192f5c0-0000-7000-8000-0000000000a1";
const WORKSPACE_B = "0192f5c0-0000-7000-8000-0000000000b1";

const silentLogger = { warn: () => {}, info: () => {} };

function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => Array.from(data.keys())[index] ?? null,
    removeItem: (key) => {
      data.delete(key);
    },
    setItem: (key, value) => {
      data.set(key, value);
    },
  };
}

interface WorkspaceHarness {
  contexts: Record<string, CutoverWorkspaceContext>;
  clients: Record<string, FakeCutoverClient>;
  databases: Record<string, ResearchDatabase>;
  writes: Record<string, ResearchDatabase[]>;
  storage: Storage;
}

function makeHarness(): WorkspaceHarness {
  const storage = memoryStorage();
  const databases: Record<string, ResearchDatabase> = {
    [WORKSPACE_A]: makeDatabase(),
    [WORKSPACE_B]: makeDatabase(),
  };
  const writes: Record<string, ResearchDatabase[]> = {
    [WORKSPACE_A]: [],
    [WORKSPACE_B]: [],
  };
  const clients: Record<string, FakeCutoverClient> = {
    [WORKSPACE_A]: createFakeClient({ rows: { projects: [] } }),
    [WORKSPACE_B]: createFakeClient({ rows: { projects: [] } }),
  };
  const contexts: Record<string, CutoverWorkspaceContext> = {};
  for (const workspaceId of [WORKSPACE_A, WORKSPACE_B]) {
    contexts[workspaceId] = createCutoverWorkspaceContext({
      workspaceId,
      baseUrl: BASE_URL,
      read: (id) => databases[id],
      write: (database, id) => {
        writes[id].push(database);
        databases[id] = database;
      },
      clientFactory: (id) => clients[id],
      storage,
      logger: silentLogger,
      wait: async () => {},
    });
  }
  return { contexts, clients, databases, writes, storage };
}

describe("workspace-scoped cutover context (WP-5 A-10)", () => {
  it("binds each workspace to its own client, id map, journal, and checkpoint", () => {
    const { contexts, clients, databases, storage } = makeHarness();

    expect(contexts[WORKSPACE_A].workspaceId).toBe(WORKSPACE_A);
    expect(contexts[WORKSPACE_B].workspaceId).toBe(WORKSPACE_B);
    expect(contexts[WORKSPACE_A].client).toBe(clients[WORKSPACE_A]);
    expect(contexts[WORKSPACE_B].client).toBe(clients[WORKSPACE_B]);
    expect(databases[WORKSPACE_A]).not.toBe(databases[WORKSPACE_B]);

    contexts[WORKSPACE_A].idMapStore.save({
      projects: { p1: { serverId: "srv-a", version: 1 } },
    });
    contexts[WORKSPACE_B].idMapStore.save({
      projects: { p2: { serverId: "srv-b", version: 1 } },
    });

    expect(
      storage.getItem(`${CUTOVER_ID_MAP_KEY_PREFIX}:${WORKSPACE_A}`),
    ).toContain("srv-a");
    expect(
      storage.getItem(`${CUTOVER_ID_MAP_KEY_PREFIX}:${WORKSPACE_A}`),
    ).not.toContain("srv-b");
    expect(
      storage.getItem(`${CUTOVER_ID_MAP_KEY_PREFIX}:${WORKSPACE_B}`),
    ).toContain("srv-b");

    contexts[WORKSPACE_A].checkpointStore.save("cursor-a");
    contexts[WORKSPACE_B].checkpointStore.save("cursor-b");
    expect(contexts[WORKSPACE_A].sync.checkpoint()).toBe("cursor-a");
    expect(contexts[WORKSPACE_B].sync.checkpoint()).toBe("cursor-b");
    expect(
      storage.getItem(`${CUTOVER_SYNC_KEY_PREFIX}:${WORKSPACE_A}`),
    ).not.toContain("cursor-b");
    expect(
      storage.getItem(`${CUTOVER_JOURNAL_KEY_PREFIX}:${WORKSPACE_A}`),
    ).toBeNull();
  });

  it("writes only to the active workspace and does not leak its id map", async () => {
    const { contexts, clients, databases } = makeHarness();

    await contexts[WORKSPACE_A].transport.mutate((db) => {
      db.projects.push({
        id: "local-a",
        title: "Workspace A project",
      } as never);
    });
    expect(clients[WORKSPACE_A].rows.projects).toHaveLength(1);
    expect(clients[WORKSPACE_B].rows.projects).toHaveLength(0);
    expect(databases[WORKSPACE_A].projects).toHaveLength(1);
    expect(databases[WORKSPACE_B].projects).toHaveLength(0);
    expect(contexts[WORKSPACE_A].transport.idMap().projects["local-a"]).toMatchObject({
      serverId: "srv-new-1",
    });
    expect(contexts[WORKSPACE_B].transport.idMap().projects?.["local-a"]).toBeUndefined();

    await contexts[WORKSPACE_B].transport.mutate((db) => {
      db.projects.push({
        id: "local-b",
        title: "Workspace B project",
      } as never);
    });
    expect(clients[WORKSPACE_A].rows.projects).toHaveLength(1);
    expect(clients[WORKSPACE_B].rows.projects).toHaveLength(1);
    expect(contexts[WORKSPACE_A].transport.idMap().projects?.["local-b"]).toBeUndefined();
    expect(contexts[WORKSPACE_B].transport.idMap().projects["local-b"]).toMatchObject({
      serverId: "srv-new-1",
    });
  });

  it("switches through a registry without reusing the previous context", () => {
    const { contexts } = makeHarness();
    const registry = createCutoverWorkspaceRegistry(
      (id) => contexts[id] ?? null,
      [WORKSPACE_A, WORKSPACE_B],
    );

    expect(registry.active()).toBeNull();
    expect(registry.activate(WORKSPACE_A).workspaceId).toBe(WORKSPACE_A);
    expect(registry.activeWorkspaceId()).toBe(WORKSPACE_A);

    contexts[WORKSPACE_A].checkpointStore.save("cursor-a");
    registry.activate(WORKSPACE_B);
    contexts[WORKSPACE_B].checkpointStore.save("cursor-b");
    expect(registry.active()?.workspaceId).toBe(WORKSPACE_B);
    expect(registry.active()?.sync.checkpoint()).toBe("cursor-b");

    const back = registry.activate(WORKSPACE_A);
    expect(back).toBe(contexts[WORKSPACE_A]);
    expect(back.sync.checkpoint()).toBe("cursor-a");
    expect(registry.get("ws-unknown")).toBeNull();
    expect(() => registry.activate("ws-unknown")).toThrow(/not allowed/);
  });

  it("rejects a context factory that returns a different workspace", () => {
    const { contexts } = makeHarness();
    const registry = createCutoverWorkspaceRegistry(
      () => contexts[WORKSPACE_B],
      [WORKSPACE_A],
    );
    expect(() => registry.activate(WORKSPACE_A)).toThrow(
      /returned workspace/,
    );
  });

  it("refuses an empty workspace id or base URL", () => {
    expect(() =>
      createCutoverWorkspaceContext({
        workspaceId: " ",
        baseUrl: BASE_URL,
        read: () => makeDatabase(),
        write: () => {},
      }),
    ).toThrow(/workspace id/);
    expect(() =>
      createCutoverWorkspaceContext({
        workspaceId: WORKSPACE_A,
        baseUrl: " ",
        read: () => makeDatabase(),
        write: () => {},
      }),
    ).toThrow(/base URL/);
  });
});
