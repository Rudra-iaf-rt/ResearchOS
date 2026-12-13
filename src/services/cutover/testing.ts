import type { ResearchDatabase } from "@/types";
import { CutoverHttpError, type CutoverClient, type CutoverClientOptions } from "./client";
import type {
  CutoverBatchOperation,
  CutoverBatchResponse,
  CutoverBatchResultItem,
  CutoverSyncPage,
  CutoverSyncSnapshot,
  CutoverWriteStats,
  ServerRow,
} from "./types";

/**
 * Test-only helpers for the WP-12 cutover suite.
 *
 * This module is not imported by the application, so it is tree-shaken out of
 * the production bundle. It exists so the scope, diff, client, id-map, and
 * transport tests share one minimal-but-complete database shape.
 */
export type DatabaseOverrides = Partial<Record<keyof ResearchDatabase, unknown>>;

export function makeDatabase(overrides: DatabaseOverrides = {}): ResearchDatabase {
  const base: Record<string, unknown> = {
    version: 8,
    user: {},
    workspace: {},
    preferences: {},
    projects: [],
    tasks: [],
    milestones: [],
    notebooks: [],
    papers: [],
    files: [],
    folders: [],
    activity: [],
    researchLog: [],
    notifications: [],
    analytics: [],
    graphNodes: [],
    graphEdges: [],
    citations: [],
    experiments: [],
    experimentRuns: [],
    hypotheses: [],
    evidence: [],
    decisions: [],
    snapshots: [],
    versions: [],
    comments: [],
    reviews: [],
    shares: [],
    shareLinks: [],
    shareInvitations: [],
    trash: [],
    templates: [],
    members: [],
    memberInvitations: [],
    integrations: [],
    integrationSyncJobs: [],
    integrationExternalRecords: [],
    apiKeys: [],
    webhooks: [],
    webhookDeliveries: [],
    importJobs: [],
    exportJobs: [],
    backupManifests: [],
  };
  return { ...base, ...overrides } as unknown as ResearchDatabase;
}

export interface RecordedCall {
  method: "list" | "create" | "update" | "remove" | "batch";
  path: string;
  payload?: Record<string, unknown>;
  serverId?: string;
  version?: number;
  idempotencyKey?: string;
  operations?: CutoverBatchOperation[];
}

export interface FakeClientOptions {
  /** Preloaded server rows keyed by resource path. */
  rows?: Record<string, ServerRow[]>;
  /** Version assigned to a newly created row. */
  createVersion?: number;
  /** Throw before a call is served. Return null to allow it. */
  failOn?: (call: RecordedCall) => Error | null;
  /**
   * Apply the batch and store its response, then simulate a lost response
   * (network error). A retry with the same key replays the stored response.
   */
  failBatchAfterCommit?: boolean;
}

export interface FakeCutoverClient extends CutoverClient {
  readonly calls: RecordedCall[];
  readonly rows: Record<string, ServerRow[]>;
  /** Number of batch calls answered from the replay store. */
  readonly replays: number;
}

function isRef(value: unknown): value is { $ref: string } {
  return (
    Boolean(value) &&
    typeof value === "object" &&
    Object.keys(value as Record<string, unknown>).length === 1 &&
    typeof (value as { $ref?: unknown }).$ref === "string"
  );
}

function parseVersion(raw: string | undefined): number {
  if (!raw) throw new CutoverHttpError("If-Match is required.", 428, "batch-mutations");
  const value = raw.replace(/^W\//, "").replace(/^"|"$/g, "");
  const parsed = Number.parseInt(value, 10);
  if (!Number.isFinite(parsed) || parsed < 1) {
    throw new CutoverHttpError("If-Match must be a version.", 400, "batch-mutations");
  }
  return parsed;
}

/**
 * In-memory server double.
 *
 * The batch method applies all operations or none. It records every call,
 * enforces optimistic concurrency the way the real API does, and stores the
 * response by Idempotency-Key so lost-response retries replay exactly once.
 */
export function createFakeClient(options: FakeClientOptions = {}): FakeCutoverClient {
  const calls: RecordedCall[] = [];
  const rows: Record<string, ServerRow[]> = {};
  for (const [path, items] of Object.entries(options.rows ?? {})) {
    rows[path] = items.map((row) => ({ ...row }));
  }
  const replayStore = new Map<string, { digest: string; body: CutoverBatchResponse }>();
  const stats: CutoverWriteStats = {
    requests: 0,
    writes: 0,
    creates: 0,
    updates: 0,
    deletes: 0,
    conflicts: 0,
    errors: 0,
    retries: 0,
    skipped: 0,
    totalDurationMs: 0,
  };
  let nextId = 0;
  let replays = 0;

  function guard(call: RecordedCall): void {
    const error = options.failOn?.(call) ?? null;
    if (error) {
      stats.errors += 1;
      throw error;
    }
  }

  function find(path: string, serverId: string, version: number): ServerRow {
    const row = (rows[path] ?? []).find((candidate) => candidate.id === serverId);
    if (!row) {
      stats.errors += 1;
      throw new CutoverHttpError(`No server row ${serverId} at ${path}`, 404, path);
    }
    if (row.version !== version) {
      stats.conflicts += 1;
      stats.errors += 1;
      throw new CutoverHttpError(
        `Version conflict on ${path}/${serverId}`,
        409,
        path,
        row,
      );
    }
    return row;
  }

  function resolve(
    data: Record<string, unknown> | undefined,
    refs: ReadonlyMap<string, string>,
  ): Record<string, unknown> {
    const resolved: Record<string, unknown> = {};
    for (const [field, value] of Object.entries(data ?? {})) {
      if (isRef(value)) {
        const target = refs.get(value.$ref);
        if (!target) {
          stats.errors += 1;
          throw new CutoverHttpError(
            `Unknown client reference ${value.$ref}`,
            422,
            "batch-mutations",
          );
        }
        resolved[field] = target;
      } else {
        resolved[field] = value;
      }
    }
    return resolved;
  }

  async function batch(
    operations: readonly CutoverBatchOperation[],
    idempotencyKey: string,
  ): Promise<CutoverBatchResponse> {
    const call: RecordedCall = {
      method: "batch",
      path: "batch-mutations",
      idempotencyKey,
      operations: [...operations],
    };
    calls.push(call);
    stats.requests += 1;
    stats.writes += 1;
    guard(call);

    const digest = JSON.stringify(operations);
    const stored = replayStore.get(idempotencyKey);
    if (stored) {
      if (stored.digest !== digest) {
        stats.conflicts += 1;
        stats.errors += 1;
        throw new CutoverHttpError(
          "This Idempotency-Key was already used with a different request.",
          409,
          "batch-mutations",
        );
      }
      replays += 1;
      return structuredClone(stored.body);
    }

    // Validate the whole batch before mutating anything.
    const refs = new Map<string, string>();
    const seenRefs = new Set<string>();
    const versions = new Map<number, number>();
    for (const [index, operation] of operations.entries()) {
      if (operation.clientRef) {
        if (seenRefs.has(operation.clientRef)) {
          stats.errors += 1;
          throw new CutoverHttpError("Duplicate clientRef.", 422, "batch-mutations");
        }
        seenRefs.add(operation.clientRef);
      }
      if (operation.op === "create") {
        if (operation.id) {
          stats.errors += 1;
          throw new CutoverHttpError("Create must not include an id.", 422, "batch-mutations");
        }
        resolve(operation.data, refs);
        if (operation.clientRef) refs.set(operation.clientRef, `placeholder-${index}`);
        continue;
      }
      if (!operation.id) {
        stats.errors += 1;
        throw new CutoverHttpError("Update/delete requires an id.", 422, "batch-mutations");
      }
      const version = parseVersion(operation.ifMatch);
      find(operation.collection, operation.id, version);
      versions.set(index, version);
      if (operation.op === "update") resolve(operation.data, refs);
    }

    const backupRows = structuredClone(rows);
    const backupNextId = nextId;
    try {
      // Allocate every create id first so `$ref` values in later operations
      // resolve to the same rows that are actually inserted.
      const refsAfterCreate = new Map<string, string>();
      const createdIds = new Map<number, string>();
      for (const [index, operation] of operations.entries()) {
        if (operation.op !== "create") continue;
        nextId += 1;
        const id = `srv-new-${nextId}`;
        createdIds.set(index, id);
        if (operation.clientRef) refsAfterCreate.set(operation.clientRef, id);
      }

      const results: CutoverBatchResultItem[] = [];
      for (const [index, operation] of operations.entries()) {
        if (operation.op === "create") {
          const id = createdIds.get(index) as string;
          const row: ServerRow = {
            ...resolve(operation.data, refsAfterCreate),
            id,
            version: options.createVersion ?? 1,
          };
          rows[operation.collection] = [...(rows[operation.collection] ?? []), row];
          stats.creates += 1;
          results.push({
            index,
            op: "create",
            collection: operation.collection,
            id,
            version: row.version as number,
            clientRef: operation.clientRef ?? null,
          });
          continue;
        }
        if (operation.op === "update") {
          const row = find(operation.collection, operation.id as string, versions.get(index) as number);
          Object.assign(row, resolve(operation.data, refsAfterCreate), {
            version: (versions.get(index) as number) + 1,
          });
          stats.updates += 1;
          results.push({
            index,
            op: "update",
            collection: operation.collection,
            id: row.id as string,
            version: row.version as number,
            clientRef: operation.clientRef ?? null,
          });
          continue;
        }
        const row = find(operation.collection, operation.id as string, versions.get(index) as number);
        rows[operation.collection] = (rows[operation.collection] ?? []).filter(
          (candidate) => candidate.id !== row.id,
        );
        stats.deletes += 1;
        results.push({
          index,
          op: "delete",
          collection: operation.collection,
          id: row.id as string,
          version: (versions.get(index) as number) + 1,
          clientRef: operation.clientRef ?? null,
        });
      }

      const body: CutoverBatchResponse = { results };
      replayStore.set(idempotencyKey, { digest, body: structuredClone(body) });
      if (options.failBatchAfterCommit) {
        // Simulate a response lost after the server committed. The next call
        // with this key replays the stored response instead of re-applying.
        options.failBatchAfterCommit = false;
        stats.errors += 1;
        throw new CutoverHttpError(
          "Response lost after commit.",
          0,
          "batch-mutations",
        );
      }
      return body;
    } catch (error) {
      if (!(error instanceof CutoverHttpError) || error.status !== 0) {
        Object.keys(rows).forEach((key) => delete rows[key]);
        Object.assign(rows, backupRows);
        nextId = backupNextId;
      }
      throw error;
    }
  }

  return {
    kind: "cutover-http",
    calls,
    rows,
    get replays() {
      return replays;
    },

    async list(path: string): Promise<ServerRow[]> {
      const call: RecordedCall = { method: "list", path };
      calls.push(call);
      stats.requests += 1;
      guard(call);
      return (rows[path] ?? []).map((row) => ({ ...row }));
    },

    async sync(cursor: string | null): Promise<CutoverSyncPage> {
      const call: RecordedCall = { method: "list", path: "sync" };
      calls.push(call);
      stats.requests += 1;
      guard(call);
      const previous = cursor ?? "fake-cursor-0";
      return { changes: [], cursor: previous, hasMore: false };
    },

    async syncSnapshot(): Promise<CutoverSyncSnapshot> {
      const call: RecordedCall = { method: "list", path: "sync/snapshot" };
      calls.push(call);
      stats.requests += 1;
      guard(call);
      return {
        collections: structuredClone(rows),
        cursor: "fake-cursor-0",
      };
    },

    async create(
      path: string,
      payload: Record<string, unknown>,
      idempotencyKey: string,
    ): Promise<ServerRow> {
      const call: RecordedCall = { method: "create", path, payload, idempotencyKey };
      calls.push(call);
      stats.requests += 1;
      stats.writes += 1;
      stats.creates += 1;
      guard(call);
      nextId += 1;
      const row: ServerRow = {
        ...payload,
        id: `srv-new-${nextId}`,
        version: options.createVersion ?? 1,
      };
      rows[path] = [...(rows[path] ?? []), row];
      return { ...row };
    },

    async update(
      path: string,
      serverId: string,
      payload: Record<string, unknown>,
      version: number,
    ): Promise<ServerRow> {
      const call: RecordedCall = { method: "update", path, serverId, payload, version };
      calls.push(call);
      stats.requests += 1;
      stats.writes += 1;
      stats.updates += 1;
      guard(call);
      const row = find(path, serverId, version);
      Object.assign(row, payload, { version: version + 1 });
      return { ...row };
    },

    async remove(path: string, serverId: string, version: number): Promise<void> {
      const call: RecordedCall = { method: "remove", path, serverId, version };
      calls.push(call);
      stats.requests += 1;
      stats.writes += 1;
      stats.deletes += 1;
      guard(call);
      find(path, serverId, version);
      rows[path] = (rows[path] ?? []).filter((row) => row.id !== serverId);
    },

    batch,

    stats(): CutoverWriteStats {
      return { ...stats };
    },
  };
}

/** Options accepted by the real client, re-exported for convenience. */
export type { CutoverClientOptions };
