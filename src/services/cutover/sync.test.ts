import { describe, expect, it } from "vitest";
import type { ResearchDatabase } from "@/types";
import { CutoverHttpError } from "./client";
import { WRITABLE_CUTOVER_SPECS } from "./scope";
import {
  CutoverSyncCursorError,
  applySyncSnapshot,
  createCutoverSyncClient,
  createMemorySyncCheckpointStore,
  type CutoverSyncCheckpointStore,
  type CutoverSyncClient,
  type CutoverSyncSource,
} from "./sync";
import {
  createMemoryIdMapStore,
  type CutoverIdMapStore,
} from "./idmap";
import { makeDatabase } from "./testing";
import type {
  CutoverSyncChange,
  CutoverSyncPage,
  CutoverSyncSnapshot,
  ServerRow,
} from "./types";

function emptyCollections(): Record<string, ServerRow[]> {
  return Object.fromEntries(
    WRITABLE_CUTOVER_SPECS.map((spec) => [spec.path, [] as ServerRow[]]),
  );
}

function clone<T>(value: T): T {
  return structuredClone(value);
}

/**
 * In-memory cursor feed with the same shape as the backend contract. The cursor
 * is the number of ledger entries already delivered; a page is at most two
 * entries so multi-page pulls are exercised.
 */
class FakeSyncServer implements CutoverSyncSource {
  readonly rows: Record<string, ServerRow[]> = emptyCollections();
  readonly log: CutoverSyncChange[] = [];
  rejectCursor: string | null = null;

  private push(change: CutoverSyncChange): void {
    this.log.push(clone(change));
  }

  create(path: string, row: ServerRow): CutoverSyncChange {
    const record: ServerRow = { ...row, version: 1 };
    this.rows[path] = [...(this.rows[path] ?? []), record];
    const change: CutoverSyncChange = {
      collection: path,
      id: String(record.id),
      operation: "upsert",
      version: 1,
      record,
    };
    this.push(change);
    return change;
  }

  update(path: string, id: string, patch: ServerRow): CutoverSyncChange {
    const rows = this.rows[path] ?? [];
    const index = rows.findIndex((row) => row.id === id);
    if (index < 0) throw new Error(`Missing fake row ${path}/${id}`);
    const next = {
      ...rows[index],
      ...patch,
      id,
      version: Number(rows[index].version ?? 1) + 1,
    };
    rows[index] = next;
    const change: CutoverSyncChange = {
      collection: path,
      id,
      operation: "upsert",
      version: Number(next.version),
      record: next,
    };
    this.push(change);
    return change;
  }

  remove(path: string, id: string): CutoverSyncChange {
    this.rows[path] = (this.rows[path] ?? []).filter((row) => row.id !== id);
    const change: CutoverSyncChange = {
      collection: path,
      id,
      operation: "delete",
      version: 1,
    };
    this.push(change);
    return change;
  }

  async sync(cursor: string | null): Promise<CutoverSyncPage> {
    if (this.rejectCursor !== null && cursor === this.rejectCursor) {
      throw new CutoverHttpError(
        "The sync cursor is invalid.",
        400,
        "sync",
        { errors: [{ code: "INVALID_CURSOR" }] },
      );
    }
    const start = cursor === null ? 0 : Number.parseInt(cursor.replace(/^c/, ""), 10);
    if (!Number.isInteger(start) || start < 0 || start > this.log.length) {
      throw new CutoverHttpError(
        "The sync cursor is invalid.",
        400,
        "sync",
        { errors: [{ code: "INVALID_CURSOR" }] },
      );
    }
    const page = this.log.slice(start, start + 2).map((change) => clone(change));
    const next = start + page.length;
    return {
      changes: page,
      cursor: `c${next}`,
      hasMore: next < this.log.length,
    };
  }

  async syncSnapshot(): Promise<CutoverSyncSnapshot> {
    return {
      collections: clone(this.rows),
      cursor: `c${this.log.length}`,
    };
  }
}

interface Session {
  db: ResearchDatabase;
  client: CutoverSyncClient;
  idMapStore: CutoverIdMapStore;
  checkpointStore: CutoverSyncCheckpointStore;
  writes: ResearchDatabase[];
}

function makeSession(
  server: FakeSyncServer,
  db: ResearchDatabase = makeDatabase(),
): Session {
  const state = { db };
  const writes: ResearchDatabase[] = [];
  const idMapStore = createMemoryIdMapStore();
  const checkpointStore = createMemorySyncCheckpointStore();
  const client = createCutoverSyncClient({
    workspaceId: "ws-shared",
    source: server,
    read: () => state.db,
    write: (next) => {
      writes.push(next);
      state.db = next;
    },
    idMapStore,
    checkpointStore,
  });
  return {
    get db() {
      return state.db;
    },
    client,
    idMapStore,
    checkpointStore,
    writes,
  };
}

const PROJECT: ServerRow = {
  id: "srv-p1",
  title: "Alpha",
  description: "remote",
  objectives: [],
  status: "active",
  progress: 10,
  tags: [],
  startDate: "2026-01-01",
  targetDate: "2026-12-31",
  accent: "teal",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  version: 1,
};

describe("cursor sync contract (WP-5 A-9)", () => {
  it("hydrates two independent sessions from one workspace feed", async () => {
    const server = new FakeSyncServer();
    const first = makeSession(server);
    const second = makeSession(server);

    await first.client.resync();
    await second.client.resync();
    expect(first.client.checkpoint()).toBe("c0");
    expect(second.client.checkpoint()).toBe("c0");

    server.create("projects", PROJECT);
    const firstPull = await first.client.pull();
    const secondPull = await second.client.pull();

    expect(firstPull.applied).toBe(1);
    expect(firstPull.pages).toBe(1);
    expect(secondPull.applied).toBe(1);
    for (const session of [first, second]) {
      expect(session.db.projects).toHaveLength(1);
      expect(session.db.projects[0]).toMatchObject({
        id: "srv-p1",
        title: "Alpha",
        version: 1,
      });
      expect(session.idMapStore.load().projects["srv-p1"]).toEqual({
        serverId: "srv-p1",
        version: 1,
      });
    }

    // The second pull is a true checkpoint: nothing is re-applied.
    const quietFirst = await first.client.pull();
    const quietSecond = await second.client.pull();
    expect(quietFirst.applied).toBe(0);
    expect(quietSecond.applied).toBe(0);
    expect(first.client.checkpoint()).toBe("c1");
    expect(second.client.checkpoint()).toBe("c1");
  });

  it("applies multi-page updates and deletes and advances the checkpoint", async () => {
    const server = new FakeSyncServer();
    const session = makeSession(server);
    await session.client.resync();

    const second: ServerRow = {
      ...PROJECT,
      id: "srv-p2",
      title: "Beta",
    };
    server.create("projects", PROJECT);
    server.create("projects", second);
    server.update("projects", "srv-p1", { title: "Alpha edited" });
    server.remove("projects", "srv-p2");

    const result = await session.client.pull();
    expect(result.pages).toBe(2);
    expect(session.db.projects).toHaveLength(1);
    expect(session.db.projects[0]).toMatchObject({
      id: "srv-p1",
      title: "Alpha edited",
      version: 2,
    });
    expect(session.idMapStore.load().projects["srv-p1"]).toMatchObject({
      serverId: "srv-p1",
      version: 2,
    });
    expect(session.client.checkpoint()).toBe("c4");
  });

  it("rejects a bad checkpoint and requires an explicit snapshot resync", async () => {
    const server = new FakeSyncServer();
    const session = makeSession(server);
    await session.client.resync();

    server.create("projects", PROJECT);
    server.rejectCursor = "c0";

    await expect(session.client.pull()).rejects.toBeInstanceOf(
      CutoverSyncCursorError,
    );
    // No bad page was applied and the old checkpoint is unchanged.
    expect(session.db.projects).toHaveLength(0);
    expect(session.client.checkpoint()).toBe("c0");

    const resync = await session.client.resync();
    expect(resync.applied).toBe(1);
    expect(session.db.projects).toHaveLength(1);
    expect(session.client.checkpoint()).toBe("c1");
  });

  it("resync removes mapped rows deleted on the server but keeps local drafts", async () => {
    const server = new FakeSyncServer();
    server.create("projects", PROJECT);
    const session = makeSession(
      server,
      makeDatabase({
        projects: [
          { id: "srv-p1", title: "Alpha", version: 1 },
          { id: "local-draft", title: "Unsaved draft" },
        ],
      }),
    );
    session.idMapStore.save({
      projects: { "srv-p1": { serverId: "srv-p1", version: 1 } },
    });
    server.remove("projects", "srv-p1");

    const result = await session.client.resync();
    expect(result.applied).toBe(0);
    expect(session.db.projects.map((project) => project.id)).toEqual([
      "local-draft",
    ]);
    expect(session.idMapStore.load().projects["srv-p1"]).toBeUndefined();
  });

  it("hydrates the synthetic notebookEntries stream in order", async () => {
    const server = new FakeSyncServer();
    server.create("notebooks", {
      id: "srv-nb-1",
      title: "Lab notebook",
      description: "",
      projectId: null,
      tags: [],
      favorite: false,
      createdAt: "2026-01-01T00:00:00Z",
      updatedAt: "2026-01-01T00:00:00Z",
      version: 1,
    });
    server.create("notebook-entries", {
      id: "srv-entry-1",
      notebookId: "srv-nb-1",
      title: "Entry one",
      content: "Remote entry",
      order: 0,
      createdAt: "2026-01-01T00:00:00Z",
      updatedAt: "2026-01-01T00:00:00Z",
      version: 1,
    });

    const session = makeSession(server);
    const result = await session.client.resync();
    expect(result.applied).toBe(2);
    const notebook = session.db.notebooks.find((item) => item.id === "srv-nb-1");
    expect(notebook).toBeDefined();
    expect(notebook?.entries).toHaveLength(1);
    expect(notebook?.entries[0]).toMatchObject({
      id: "srv-entry-1",
      title: "Entry one",
      content: "Remote entry",
    });
  });

  it("never deletes an unmapped local row during a snapshot replacement", () => {
    const db = makeDatabase({
      projects: [
        { id: "local-only", title: "Never pushed" } as never,
      ],
    });
    const result = applySyncSnapshot(
      db,
      {},
      { collections: emptyCollections(), cursor: "c0" },
    );
    expect(result.database.projects.map((project) => project.id)).toEqual([
      "local-only",
    ]);
  });
});
