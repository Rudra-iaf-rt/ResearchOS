import { describe, expect, it } from "vitest";
import { StorageQuotaError } from "@/lib/errors";
import type { ResearchDatabase } from "@/types";
import {
  CutoverAbortedError,
  CutoverCircuitOpenError,
  CutoverHttpError,
  CutoverTimeoutError,
  type CutoverClient,
} from "./client";
import {
  createLocalStorageIdMapStore,
  createMemoryIdMapStore,
  type CutoverIdMapStore,
} from "./idmap";
import {
  createLocalStorageJournalStore,
  createMemoryJournalStore,
  CUTOVER_JOURNAL_KEY_PREFIX,
  type CutoverJournalStore,
} from "./journal";
import { createFakeClient, makeDatabase, type FakeCutoverClient } from "./testing";
import {
  createCutoverTransport,
  CutoverCancellationError,
  CutoverConflictError,
  CutoverMappingError,
  CutoverRecoveryPendingError,
  CutoverUnsupportedError,
} from "./transport";
import type { CutoverConfig, CutoverSpec } from "./types";

const CONFIG: CutoverConfig = {
  enabled: true,
  baseUrl: "http://127.0.0.1:8011",
  workspaceId: "ws-test",
  reason: "test",
};

const silentLogger = {
  warn: () => {},
  info: () => {},
};

function stream(
  db: ResearchDatabase,
  key: keyof ResearchDatabase,
): Record<string, unknown>[] {
  return db[key] as unknown as Record<string, unknown>[];
}

const projectSpec: CutoverSpec = {
  collection: "projects",
  path: "projects",
  order: 10,
  writable: true,
  naturalKeys: ["title"],
  fields: ["title", "description", "startDate", "targetDate"],
  dateFields: ["startDate", "targetDate"],
  records: (db) => stream(db, "projects"),
};

const milestoneSpec: CutoverSpec = {
  collection: "milestones",
  path: "milestones",
  order: 30,
  writable: true,
  naturalKeys: ["title"],
  fields: ["title", "projectId", "dueDate"],
  dateFields: ["dueDate"],
  references: { projectId: "projects" },
  records: (db) => stream(db, "milestones"),
};

const taskSpec: CutoverSpec = {
  collection: "tasks",
  path: "tasks",
  order: 40,
  writable: true,
  naturalKeys: ["title"],
  fields: ["title", "projectId", "status"],
  references: { projectId: "projects" },
  records: (db) => stream(db, "tasks"),
};

interface SetupOptions {
  db?: ResearchDatabase;
  client?: FakeCutoverClient;
  specs?: readonly CutoverSpec[];
  journalStore?: CutoverJournalStore;
  idMapStore?: CutoverIdMapStore;
  failWrites?: boolean;
}

function setup(options: SetupOptions = {}) {
  const state = { db: options.db ?? makeDatabase() };
  const clients = options.client ? [options.client] : [createFakeClient()];
  const client = clients[0];
  const writes: ResearchDatabase[] = [];
  const idMapStore = options.idMapStore ?? createMemoryIdMapStore();
  const journalStore = options.journalStore ?? createMemoryJournalStore();
  const write = (next: ResearchDatabase) => {
    if (options.failWrites) throw new StorageQuotaError();
    writes.push(next);
    state.db = next;
  };
  const transport = createCutoverTransport({
    config: CONFIG,
    client,
    read: () => state.db,
    write,
    specs: options.specs ?? [projectSpec, taskSpec],
    idMapStore,
    journalStore,
    logger: silentLogger,
    wait: async () => {},
  });
  return { transport, client, state, writes, idMapStore, journalStore, write };
}

function setupWithClient(
  client: CutoverClient,
  options: Omit<SetupOptions, "client"> = {},
) {
  const state = { db: options.db ?? makeDatabase() };
  const writes: ResearchDatabase[] = [];
  const idMapStore = options.idMapStore ?? createMemoryIdMapStore();
  const journalStore = options.journalStore ?? createMemoryJournalStore();
  const write = (next: ResearchDatabase) => {
    if (options.failWrites) throw new StorageQuotaError();
    writes.push(next);
    state.db = next;
  };
  const transport = createCutoverTransport({
    config: CONFIG,
    client,
    read: () => state.db,
    write,
    specs: options.specs ?? [projectSpec, taskSpec],
    idMapStore,
    journalStore,
    logger: silentLogger,
    wait: async () => {},
  });
  return { transport, client, state, writes, idMapStore, journalStore, write };
}

function lastBatch(client: FakeCutoverClient) {
  const calls = client.calls.filter((call) => call.method === "batch");
  expect(calls.length).toBeGreaterThan(0);
  return calls[calls.length - 1];
}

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

describe("cutover write-through transport", () => {
  it("refuses to build without a complete configuration", () => {
    expect(() =>
      createCutoverTransport({
        config: { ...CONFIG, enabled: false },
        client: createFakeClient(),
        read: () => makeDatabase(),
        write: () => {},
        specs: [projectSpec],
        idMapStore: createMemoryIdMapStore(),
        journalStore: createMemoryJournalStore(),
        logger: silentLogger,
        wait: async () => {},
      }),
    ).toThrow(/enabled cutover configuration/);
  });

  it("sends a multi-record mutation as one atomic batch and maps the new ids", async () => {
    const { transport, client, state, writes } = setup();

    const result = await transport.mutate((draft) => {
      stream(draft, "projects").push({
        id: "p1",
        title: "Alpha",
        description: "first",
      });
      stream(draft, "tasks").push({
        id: "t1",
        title: "Task",
        projectId: "p1",
        status: "todo",
      });
      return stream(draft, "projects").length;
    });

    expect(result).toBe(1);
    expect(writes).toHaveLength(1);
    expect(state.db.projects as unknown as Array<Record<string, unknown>>).toHaveLength(1);
    expect(client.calls.filter((call) => call.method === "batch")).toHaveLength(1);

    const batch = lastBatch(client);
    expect(batch.idempotencyKey).toMatch(/^ws-test:/);
    expect(batch.operations).toEqual([
      {
        op: "create",
        collection: "projects",
        clientRef: "projects:p1",
        data: { title: "Alpha", description: "first" },
      },
      {
        op: "create",
        collection: "tasks",
        clientRef: "tasks:t1",
        data: { title: "Task", projectId: { $ref: "projects:p1" }, status: "todo" },
      },
    ]);

    expect(transport.idMap().projects.p1).toEqual({
      serverId: "srv-new-1",
      version: 1,
    });
    expect(transport.idMap().tasks.t1).toEqual({
      serverId: "srv-new-2",
      version: 1,
    });
    expect(transport.stats()).toMatchObject({ creates: 2, writes: 1 });
    expect(transport.pending()).toBeNull();
  });

  it("patches only the changed fields with the current version in the batch", async () => {
    const db = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "old" }],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-p1", title: "Alpha", description: "old", version: 2 },
        ],
      },
    });
    const { transport, state } = setup({ db, client });

    await transport.mutate((draft) => {
      stream(draft, "projects")[0].description = "new";
    });

    expect(lastBatch(client).operations).toEqual([
      {
        op: "update",
        collection: "projects",
        id: "srv-p1",
        clientRef: "projects:p1",
        ifMatch: '"2"',
        data: { description: "new" },
      },
    ]);
    expect(transport.idMap().projects.p1).toEqual({
      serverId: "srv-p1",
      version: 3,
    });
    expect(stream(state.db, "projects")[0].description).toBe("new");
  });

  it("maps a soft delete to DELETE and removes the mapping", async () => {
    const db = makeDatabase({ projects: [{ id: "p1", title: "Alpha" }] });
    const client = createFakeClient({
      rows: { projects: [{ id: "srv-p1", title: "Alpha", version: 1 }] },
    });
    const { transport, state } = setup({ db, client });

    await transport.mutate((draft) => {
      stream(draft, "projects")[0].deletedAt = "2026-12-10T00:00:00.000Z";
    });

    expect(lastBatch(client).operations).toEqual([
      {
        op: "delete",
        collection: "projects",
        id: "srv-p1",
        clientRef: "projects:p1",
        ifMatch: '"1"',
      },
    ]);
    expect(transport.idMap().projects.p1).toBeUndefined();
    expect(stream(state.db, "projects")[0].deletedAt).toBe(
      "2026-12-10T00:00:00.000Z",
    );
  });

  it("leaves the local mirror untouched and keeps a recoverable journal when a response is lost", async () => {
    const db = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "old" }],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-p1", title: "Alpha", description: "old", version: 1 },
        ],
      },
      failBatchAfterCommit: true,
    });
    const { transport, state, writes } = setup({ db, client });

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects")[0].description = "new";
      }),
    ).rejects.toBeInstanceOf(CutoverHttpError);

    // The server committed but the local mirror did not, so the journal is the
    // only source of truth and must not be cleared.
    expect(writes).toHaveLength(0);
    expect(stream(state.db, "projects")[0].description).toBe("old");
    expect(client.rows.projects?.[0].description).toBe("new");
    expect(transport.pending()).toMatchObject({ phase: "pending" });
  });

  it("replays the same batch after a process restart without duplicating rows", async () => {
    const db = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "old" }],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-p1", title: "Alpha", description: "old", version: 1 },
        ],
      },
      failBatchAfterCommit: true,
    });
    const journalStore = createMemoryJournalStore();
    const first = setup({ db, client, journalStore });

    await expect(
      first.transport.mutate((draft) => {
        stream(draft, "projects")[0].description = "new";
      }),
    ).rejects.toBeInstanceOf(CutoverHttpError);
    expect(client.rows.projects).toHaveLength(1);

    // A fresh transport instance represents a browser restart. The journal and
    // id map survive in storage; the server is the same.
    const state = { db };
    const restarted = createCutoverTransport({
      config: CONFIG,
      client,
      read: () => state.db,
      write: (next) => {
        state.db = next;
      },
      specs: [projectSpec, taskSpec],
      idMapStore: createMemoryIdMapStore(),
      journalStore,
      logger: silentLogger,
      wait: async () => {},
    });

    const recovered = await restarted.recover();
    expect(recovered).toMatchObject({ replayed: true, phase: "server-committed" });
    expect(restarted.pending()).toBeNull();
    expect(stream(state.db, "projects")[0].description).toBe("new");
    expect(client.rows.projects).toHaveLength(1);
    expect(client.replays).toBe(1);

    await expect(restarted.recover()).resolves.toBeNull();
  });

  it("recovers a server-committed journal after a local quota failure", async () => {
    const db = makeDatabase();
    const client = createFakeClient();
    const journalStore = createMemoryJournalStore();
    const state = { db };

    const failing = createCutoverTransport({
      config: CONFIG,
      client,
      read: () => state.db,
      write: () => {
        throw new StorageQuotaError();
      },
      specs: [projectSpec, taskSpec],
      idMapStore: createMemoryIdMapStore(),
      journalStore,
      logger: silentLogger,
      wait: async () => {},
    });

    await expect(
      failing.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverRecoveryPendingError);

    expect(failing.pending()).toMatchObject({ phase: "server-committed" });
    expect(client.rows.projects).toHaveLength(1);
    expect(state.db.projects).toHaveLength(0);

    const restarted = createCutoverTransport({
      config: CONFIG,
      client,
      read: () => state.db,
      write: (next) => {
        state.db = next;
      },
      specs: [projectSpec, taskSpec],
      idMapStore: createMemoryIdMapStore(),
      journalStore,
      logger: silentLogger,
      wait: async () => {},
    });

    const recovered = await restarted.recover();
    expect(recovered).toMatchObject({ replayed: false, phase: "server-committed" });
    expect(state.db.projects).toHaveLength(1);
    expect(restarted.pending()).toBeNull();
  });

  it("aborts before any server write when the journal cannot be saved", async () => {
    const journalStore: CutoverJournalStore = {
      load: () => null,
      save: () => {
        throw new StorageQuotaError();
      },
      clear: () => {},
    };
    const { transport, client, writes } = setup({ journalStore });

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toMatchObject({ code: "STORAGE_QUOTA_EXCEEDED" });

    expect(writes).toHaveLength(0);
    expect(client.calls.filter((call) => call.method === "batch")).toHaveLength(0);
  });

  it("clears the journal on a definitive server rejection and keeps the server unchanged", async () => {
    let reject = true;
    const client = createFakeClient({
      failOn: (call) =>
        reject && call.method === "batch"
          ? new CutoverHttpError("Invalid batch", 422, "batch-mutations")
          : null,
    });
    const { transport, state, writes } = setup({ client });

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
        stream(draft, "projects").push({ id: "p2", title: "Beta" });
      }),
    ).rejects.toBeInstanceOf(CutoverHttpError);

    expect(writes).toHaveLength(0);
    expect(state.db.projects).toHaveLength(0);
    expect(client.rows.projects ?? []).toHaveLength(0);
    expect(transport.pending()).toBeNull();

    // A 4xx rejection covers the whole batch, so no key or journal is poisoned.
    reject = false;
    await transport.mutate((draft) => {
      stream(draft, "projects").push({ id: "p3", title: "Gamma" });
    });
    expect(state.db.projects).toHaveLength(1);
    expect(client.rows.projects).toHaveLength(1);
  });

  it("treats a stale idempotency replay as definitive and does not retry the same key", async () => {
    const client = createFakeClient({
      failOn: (call) =>
        call.method === "batch"
          ? new CutoverHttpError("Stale replay", 409, "batch-mutations", {
              code: "IDEMPOTENCY_REPLAY_STALE",
            })
          : null,
    });
    const { transport, state, writes } = setup({ client });

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverHttpError);

    // The server refused the keyed response, so the journal is cleared and the
    // local database stays untouched; the same key is never replayed.
    expect(writes).toHaveLength(0);
    expect(state.db.projects).toHaveLength(0);
    expect(client.rows.projects ?? []).toHaveLength(0);
    expect(transport.pending()).toBeNull();
    expect(client.calls.filter((call) => call.method === "batch")).toHaveLength(1);
  });

  it("does not clear the journal on a transient failure and can recover later", async () => {
    let fail = true;
    const client = createFakeClient({
      failOn: (call) =>
        fail && call.method === "batch"
          ? new CutoverHttpError("Server is down", 503, "batch-mutations")
          : null,
    });
    const { transport, state, writes } = setup({ client });

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverHttpError);

    expect(transport.pending()).toMatchObject({ phase: "pending" });
    expect(writes).toHaveLength(0);
    expect(client.rows.projects ?? []).toHaveLength(0);

    fail = false;
    const recovered = await transport.recover();
    expect(recovered).toMatchObject({ replayed: true });
    expect(state.db.projects).toHaveLength(1);
    expect(transport.pending()).toBeNull();
  });

  it("aborts before any request when a referenced identity is missing", async () => {
    const db = makeDatabase({
      tasks: [
        { id: "t1", title: "Task", projectId: "p-missing", status: "todo" },
      ],
    });
    const client = createFakeClient({
      rows: { tasks: [{ id: "srv-t1", title: "Task", version: 1 }] },
    });
    const { transport, writes } = setup({ db, client });

    await expect(
      transport.mutate((draft) => {
        stream(draft, "tasks")[0].status = "in-progress";
      }),
    ).rejects.toBeInstanceOf(CutoverMappingError);

    expect(writes).toHaveLength(0);
    expect(client.calls.filter((call) => call.method === "batch")).toEqual([]);
  });

  it("rejects restoring a soft-deleted record", async () => {
    const db = makeDatabase({
      projects: [
        { id: "p1", title: "Alpha", deletedAt: "2026-12-10T00:00:00.000Z" },
      ],
    });
    const { transport, client, writes } = setup({ db });

    await expect(
      transport.mutate((draft) => {
        delete stream(draft, "projects")[0].deletedAt;
      }),
    ).rejects.toBeInstanceOf(CutoverUnsupportedError);

    expect(writes).toHaveLength(0);
    expect(client.calls).toEqual([]);
  });

  it("truncates date fields and remaps foreign keys on create", async () => {
    const { transport, client } = setup({ specs: [projectSpec, milestoneSpec] });

    await transport.mutate((draft) => {
      stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      stream(draft, "milestones").push({
        id: "m1",
        title: "M1",
        projectId: "p1",
        dueDate: "2026-08-19T05:19:36.987Z",
      });
    });

    const operations = lastBatch(client).operations ?? [];
    const milestoneCreate = operations.find(
      (operation) => operation.op === "create" && operation.collection === "milestones",
    );
    expect(milestoneCreate?.data).toEqual({
      title: "M1",
      projectId: { $ref: "projects:p1" },
      dueDate: "2026-08-19",
    });
  });

  it("recovers a pending journal before the first read after a restart", async () => {
    const state = { db: makeDatabase() };
    const client = createFakeClient();
    const journalStore = createMemoryJournalStore({
      version: 1,
      id: "ws-test:restart-read",
      workspaceId: "ws-test",
      createdAt: "2026-12-11T00:00:00.000Z",
      phase: "pending",
      operations: [
        {
          op: "create",
          collection: "projects",
          clientRef: "projects:p1",
          data: { title: "Alpha" },
        },
      ],
      idMap: {},
      targetDatabase: makeDatabase({ projects: [{ id: "p1", title: "Alpha" }] }),
    });

    const transport = createCutoverTransport({
      config: CONFIG,
      client,
      read: () => state.db,
      write: (next) => {
        state.db = next;
      },
      specs: [projectSpec, taskSpec],
      idMapStore: createMemoryIdMapStore(),
      journalStore,
      logger: silentLogger,
      wait: async () => {},
    });

    const count = await transport.read((db) => db.projects.length);
    expect(count).toBe(1);
    expect(client.rows.projects).toHaveLength(1);
    expect(transport.pending()).toBeNull();
    expect(transport.idMap().projects.p1).toMatchObject({ serverId: "srv-new-1" });
  });

  it("reads locally without touching the server", async () => {
    const db = makeDatabase({ projects: [{ id: "p1", title: "Alpha" }] });
    const { transport, client } = setup({ db });

    const count = await transport.read((current) => current.projects.length);
    expect(count).toBe(1);
    expect(client.calls).toEqual([]);
    expect(transport.mode()).toBe("server");
    expect(transport.kind).toBe("http");
  });
});

function cloneClient(
  inner: FakeCutoverClient,
  batch: CutoverClient["batch"],
): CutoverClient {
  return {
    kind: inner.kind,
    list: (path) => inner.list(path),
    create: (path, payload, key) => inner.create(path, payload, key),
    update: (path, id, payload, version) => inner.update(path, id, payload, version),
    remove: (path, id, version) => inner.remove(path, id, version),
    batch,
    sync: (cursor, options) => inner.sync(cursor, options),
    syncSnapshot: (options) => inner.syncSnapshot(options),
    stats: () => inner.stats(),
  };
}

describe("cutover transport reliability (WP-2)", () => {
  it("retries a batch after the server committed and the response was lost, reusing the key", async () => {
    const inner = createFakeClient({ failBatchAfterCommit: true });
    let retried = false;
    const client = cloneClient(inner, async (operations, key, options) => {
      try {
        return await inner.batch(operations, key, options);
      } catch (error) {
        if (!retried && error instanceof CutoverHttpError && error.status === 0) {
          retried = true;
          return inner.batch(operations, key, options);
        }
        throw error;
      }
    });
    const { transport, state, writes } = setupWithClient(client);

    await transport.mutate((draft) => {
      stream(draft, "projects").push({ id: "p1", title: "Alpha" });
    });

    expect(writes).toHaveLength(1);
    expect(inner.rows.projects).toHaveLength(1);
    expect(inner.replays).toBe(1);
    const batches = inner.calls.filter((call) => call.method === "batch");
    expect(batches).toHaveLength(2);
    expect(batches[0].idempotencyKey).toBe(batches[1].idempotencyKey);
    expect(stream(state.db, "projects")).toHaveLength(1);
    expect(transport.pending()).toBeNull();
  });

  it("keeps the journal pending after an in-flight timeout, then replays the same key", async () => {
    const inner = createFakeClient({ failBatchAfterCommit: true });
    let timedOut = false;
    const client = cloneClient(inner, async (operations, key, options) => {
      try {
        return await inner.batch(operations, key, options);
      } catch (error) {
        if (!timedOut && error instanceof CutoverHttpError && error.status === 0) {
          timedOut = true;
          throw new CutoverTimeoutError(
            "The batch timed out after the server may have committed.",
            "batch-mutations",
          );
        }
        throw error;
      }
    });
    const { transport, state, writes } = setupWithClient(client);

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverTimeoutError);

    expect(writes).toHaveLength(0);
    expect(stream(state.db, "projects")).toHaveLength(0);
    expect(inner.rows.projects).toHaveLength(1);
    expect(transport.pending()).toMatchObject({ phase: "pending" });

    const recovered = await transport.recover();
    expect(recovered).toMatchObject({ replayed: true });
    expect(stream(state.db, "projects")).toHaveLength(1);
    expect(inner.rows.projects).toHaveLength(1);
    expect(inner.replays).toBe(1);
    expect(transport.pending()).toBeNull();
  });

  it("retains the journal when cancellation happens after the request may have been sent", async () => {
    const inner = createFakeClient();
    let cancelled = false;
    const client = cloneClient(inner, async (operations, key, options) => {
      if (!cancelled) {
        cancelled = true;
        await inner.batch(operations, key, options);
        throw new CutoverAbortedError(
          "The caller cancelled after the request was sent.",
          "batch-mutations",
          true,
        );
      }
      return inner.batch(operations, key, options);
    });
    const { transport, state, writes } = setupWithClient(client);

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverCancellationError);

    expect(writes).toHaveLength(0);
    expect(inner.rows.projects).toHaveLength(1);
    expect(transport.pending()).toMatchObject({ phase: "pending" });

    const recovered = await transport.recover();
    expect(recovered).toMatchObject({ replayed: true });
    expect(stream(state.db, "projects")).toHaveLength(1);
    expect(transport.pending()).toBeNull();
  });

  it("clears the journal when cancellation happened before anything was sent", async () => {
    const inner = createFakeClient();
    const client = cloneClient(inner, async () => {
      throw new CutoverAbortedError(
        "The caller cancelled before the request was sent.",
        "batch-mutations",
        false,
      );
    });
    const { transport, writes } = setupWithClient(client);

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverAbortedError);

    expect(writes).toHaveLength(0);
    expect(transport.pending()).toBeNull();
  });

  it("does not create a journal for an already-cancelled mutation", async () => {
    const controller = new AbortController();
    controller.abort();
    const { transport, client, writes } = setup();

    await expect(
      transport.mutate(
        (draft) => {
          stream(draft, "projects").push({ id: "p1", title: "Alpha" });
        },
        { signal: controller.signal },
      ),
    ).rejects.toBeInstanceOf(CutoverAbortedError);

    expect(writes).toHaveLength(0);
    expect(transport.pending()).toBeNull();
    expect(client.calls).toEqual([]);
  });

  it("surfaces a version conflict without overwriting the local record", async () => {
    const db = makeDatabase({
      projects: [{ id: "p1", title: "Local title", description: "kept" }],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-p1", title: "Local title", description: "kept", version: 1 },
        ],
      },
      failOn: (call) =>
        call.method === "batch"
          ? new CutoverHttpError("Version conflict", 409, "batch-mutations", {
              code: "VERSION_CONFLICT",
              current: {
                id: "srv-p1",
                title: "Server title",
                description: "server",
                version: 2,
              },
            })
          : null,
    });
    const { transport, state, writes } = setup({ db, client });

    let caught: unknown;
    try {
      await transport.mutate((draft) => {
        stream(draft, "projects")[0].title = "Unsaved title";
      });
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(CutoverConflictError);
    const conflict = caught as CutoverConflictError;
    expect(conflict.details).toMatchObject({
      collection: "projects",
      operation: "update",
      serverId: "srv-p1",
      localId: "p1",
      serverRecord: { id: "srv-p1", title: "Server title", version: 2 },
      attempted: { title: "Unsaved title" },
      localRecord: { id: "p1", title: "Local title", description: "kept" },
    });
    expect(writes).toHaveLength(0);
    expect(stream(state.db, "projects")[0].title).toBe("Local title");
    expect(client.rows.projects?.[0].title).toBe("Local title");
    expect(transport.pending()).toBeNull();
    expect(client.calls.filter((call) => call.method === "batch")).toHaveLength(1);
  });

  it("never discards a pending journal when the circuit is open", async () => {
    const inner = createFakeClient();
    let open = true;
    const client = cloneClient(inner, async (operations, key, options) => {
      if (open) throw new CutoverCircuitOpenError("circuit open", "batch-mutations");
      return inner.batch(operations, key, options);
    });
    const { transport, state, writes } = setupWithClient(client);

    await expect(
      transport.mutate((draft) => {
        stream(draft, "projects").push({ id: "p1", title: "Alpha" });
      }),
    ).rejects.toBeInstanceOf(CutoverCircuitOpenError);

    expect(transport.pending()).toMatchObject({ phase: "pending" });
    expect(writes).toHaveLength(0);
    expect(inner.calls.filter((call) => call.method === "batch")).toHaveLength(0);

    open = false;
    const recovered = await transport.recover();
    expect(recovered).toMatchObject({ replayed: true });
    expect(stream(state.db, "projects")).toHaveLength(1);
    expect(transport.pending()).toBeNull();
  });

  it("processes only one mutation at a time while the journal requires serialization", async () => {
    const inner = createFakeClient();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    let active = 0;
    let maxActive = 0;
    const client = cloneClient(inner, async (operations, key, options) => {
      active += 1;
      maxActive = Math.max(maxActive, active);
      try {
        await gate;
        return await inner.batch(operations, key, options);
      } finally {
        active -= 1;
      }
    });
    const { transport, state } = setupWithClient(client);

    const first = transport.mutate((draft) => {
      stream(draft, "projects").push({ id: "p1", title: "One" });
    });
    const second = transport.mutate((draft) => {
      stream(draft, "projects").push({ id: "p2", title: "Two" });
    });

    for (let index = 0; index < 20 && maxActive === 0; index += 1) {
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
    expect(maxActive).toBe(1);

    release();
    await Promise.all([first, second]);

    expect(maxActive).toBe(1);
    expect(inner.calls.filter((call) => call.method === "batch")).toHaveLength(2);
    expect(stream(state.db, "projects")).toHaveLength(2);
  });

  it("recovers after a browser reload with persisted journal and id-map stores", async () => {
    const storage = memoryStorage();
    const db = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "old" }],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-p1", title: "Alpha", description: "old", version: 1 },
        ],
      },
      failBatchAfterCommit: true,
    });
    const state = { db };

    const first = createCutoverTransport({
      config: CONFIG,
      client,
      read: () => state.db,
      write: (next) => {
        state.db = next;
      },
      specs: [projectSpec, taskSpec],
      idMapStore: createLocalStorageIdMapStore("ws-test", storage),
      journalStore: createLocalStorageJournalStore("ws-test", storage),
      logger: silentLogger,
      wait: async () => {},
    });

    await expect(
      first.mutate((draft) => {
        stream(draft, "projects")[0].description = "new";
      }),
    ).rejects.toBeInstanceOf(CutoverHttpError);

    expect(storage.getItem(`${CUTOVER_JOURNAL_KEY_PREFIX}:ws-test`)).not.toBeNull();
    expect(state.db.projects[0].description).toBe("old");

    // New store and transport instances represent a browser reload.
    const reloaded = createCutoverTransport({
      config: CONFIG,
      client,
      read: () => state.db,
      write: (next) => {
        state.db = next;
      },
      specs: [projectSpec, taskSpec],
      idMapStore: createLocalStorageIdMapStore("ws-test", storage),
      journalStore: createLocalStorageJournalStore("ws-test", storage),
      logger: silentLogger,
      wait: async () => {},
    });

    const recovered = await reloaded.recover();
    expect(recovered).toMatchObject({ replayed: true });
    expect(state.db.projects[0].description).toBe("new");
    expect(client.rows.projects).toHaveLength(1);
    expect(client.replays).toBe(1);
    expect(storage.getItem(`${CUTOVER_JOURNAL_KEY_PREFIX}:ws-test`)).toBeNull();
    expect(reloaded.pending()).toBeNull();
  });
});
