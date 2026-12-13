import type { ResearchDatabase } from "@/types";
import { StorageUnavailableError } from "@/lib/errors";
import { CutoverHttpError } from "./client";
import type { CutoverIdMapStore } from "./idmap";
import { WRITABLE_CUTOVER_SPECS } from "./scope";
import type {
  CutoverIdMap,
  CutoverSpec,
  CutoverSyncChange,
  CutoverSyncPage,
  CutoverSyncSnapshot,
  ServerRow,
} from "./types";

/**
 * Phase 8.1 WP-5 cursor sync contract.
 *
 * The server owns an append-only change feed. A client persists an opaque
 * cursor (the checkpoint) only after applying a page to the local mirror, then
 * asks for everything after that position. A full snapshot is the explicit
 * resync path when a checkpoint is missing, corrupt, or rejected.
 *
 * Reads in the write-through transport stay local; this module is the explicit
 * server-to-local pull. It is not run automatically on every read, so a UI
 * session never performs hidden network I/O.
 */

export interface CutoverSyncSource {
  sync(
    cursor: string | null,
    options?: { signal?: AbortSignal },
  ): Promise<CutoverSyncPage>;
  syncSnapshot(
    options?: { signal?: AbortSignal },
  ): Promise<CutoverSyncSnapshot>;
}

export interface CutoverSyncCheckpointStore {
  load(): string | null;
  /** Persist only after the corresponding page is durable in the mirror. */
  save(cursor: string): void;
  clear(): void;
}

export function createMemorySyncCheckpointStore(
  initial: string | null = null,
): CutoverSyncCheckpointStore {
  let current = initial;
  return {
    load: () => current,
    save: (cursor) => {
      current = cursor;
    },
    clear: () => {
      current = null;
    },
  };
}

export const CUTOVER_SYNC_KEY_PREFIX = "researchos.cutover.sync.v1";

interface StoredCheckpoint {
  version: 1;
  workspaceId: string;
  cursor: string;
  updatedAt: string;
}

function storageOrNull(storage?: Storage): Storage | null {
  if (storage) return storage;
  if (typeof window !== "undefined" && window.localStorage) return window.localStorage;
  return null;
}

function isStoredCheckpoint(
  value: unknown,
  workspaceId: string,
): value is StoredCheckpoint {
  if (!value || typeof value !== "object") return false;
  const record = value as Record<string, unknown>;
  return (
    record.version === 1 &&
    record.workspaceId === workspaceId &&
    typeof record.cursor === "string" &&
    record.cursor !== "" &&
    typeof record.updatedAt === "string"
  );
}

/**
 * Workspace-scoped checkpoint storage. A cursor from another workspace is
 * ignored, so switching workspaces can never advance the wrong feed.
 */
export function createLocalStorageSyncCheckpointStore(
  workspaceId: string,
  storage?: Storage,
  now: () => Date = () => new Date(),
  storageScope = workspaceId,
): CutoverSyncCheckpointStore {
  const key = `${CUTOVER_SYNC_KEY_PREFIX}:${storageScope}`;

  return {
    load: () => {
      const target = storageOrNull(storage);
      if (!target) return null;
      let raw: string | null;
      try {
        raw = target.getItem(key);
      } catch {
        return null;
      }
      if (!raw) return null;
      try {
        const parsed: unknown = JSON.parse(raw);
        return isStoredCheckpoint(parsed, workspaceId) ? parsed.cursor : null;
      } catch {
        return null;
      }
    },
    save: (cursor) => {
      const target = storageOrNull(storage);
      if (!target) return;
      const payload: StoredCheckpoint = {
        version: 1,
        workspaceId,
        cursor,
        updatedAt: now().toISOString(),
      };
      try {
        target.setItem(key, JSON.stringify(payload));
      } catch (error) {
        throw new StorageUnavailableError(
          "The sync checkpoint could not be saved. The page will be re-applied on the next pull.",
          { cause: error },
        );
      }
    },
    clear: () => {
      const target = storageOrNull(storage);
      if (!target) return;
      try {
        target.removeItem(key);
      } catch {
        // A blocked clear only means the previous cursor may be re-read; the
        // next pull is idempotent and remains safe.
      }
    },
  };
}

export class CutoverSyncProtocolError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CutoverSyncProtocolError";
  }
}

/** The checkpoint was rejected; only a snapshot resync is safe. */
export class CutoverSyncCursorError extends Error {
  constructor(
    message: string,
    readonly cause: unknown,
  ) {
    super(message);
    this.name = "CutoverSyncCursorError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function cloneDatabase(db: ResearchDatabase): ResearchDatabase {
  if (typeof structuredClone === "function") return structuredClone(db);
  return JSON.parse(JSON.stringify(db)) as ResearchDatabase;
}

function cloneMap(map: CutoverIdMap): CutoverIdMap {
  if (typeof structuredClone === "function") return structuredClone(map);
  return JSON.parse(JSON.stringify(map)) as CutoverIdMap;
}

function rowsOf(
  db: ResearchDatabase,
  collection: string,
): Record<string, unknown>[] {
  return (db as unknown as Record<string, Record<string, unknown>[]>)[collection];
}

/**
 * A notebook created from a sync upsert starts without an `entries` array; the
 * embedded stream is filled by later changes or a snapshot page. Normalizing it
 * here keeps every caller safe and preserves the local shape.
 */
function entriesOf(notebook: { entries?: unknown }): Record<string, unknown>[] {
  if (!Array.isArray(notebook.entries)) {
    (notebook as { entries: Record<string, unknown>[] }).entries = [];
  }
  return notebook.entries as Record<string, unknown>[];
}

function specForPath(
  specs: readonly CutoverSpec[],
  path: string,
): CutoverSpec {
  const spec = specs.find((candidate) => candidate.path === path);
  if (!spec) {
    throw new CutoverSyncProtocolError(
      `The server returned a change for unsupported collection "${path}".`,
    );
  }
  return spec;
}

type ReverseIndex = Record<string, Map<string, string>>;

function buildReverseIndex(map: CutoverIdMap): ReverseIndex {
  const reverse: ReverseIndex = {};
  for (const [collection, entries] of Object.entries(map)) {
    const byServer = new Map<string, string>();
    for (const [localId, entry] of Object.entries(entries)) {
      byServer.set(entry.serverId, localId);
    }
    reverse[collection] = byServer;
  }
  return reverse;
}

function reverseFor(reverse: ReverseIndex, collection: string): Map<string, string> {
  const existing = reverse[collection];
  if (existing) return existing;
  const created = new Map<string, string>();
  reverse[collection] = created;
  return created;
}

function serverIdOf(record: ServerRow | undefined, change: CutoverSyncChange): string {
  if (!record || typeof record.id !== "string" || record.id === "") {
    throw new CutoverSyncProtocolError(
      `The server upsert for ${change.collection}/${change.id} has no id.`,
    );
  }
  if (record.id !== change.id) {
    throw new CutoverSyncProtocolError(
      `The server upsert id ${record.id} does not match change id ${change.id}.`,
    );
  }
  return record.id;
}

function translateReferences(
  spec: CutoverSpec,
  row: Record<string, unknown>,
  reverse: ReverseIndex,
): void {
  for (const [field, target] of Object.entries(spec.references ?? {})) {
    const value = row[field];
    if (typeof value !== "string" || value === "") continue;
    const local = reverse[target]?.get(value);
    if (local) row[field] = local;
  }
}

function localRowFor(
  spec: CutoverSpec,
  record: ServerRow,
  localId: string,
  reverse: ReverseIndex,
): Record<string, unknown> {
  const row: Record<string, unknown> = { ...record, id: localId };
  delete row.deletedAt;
  delete row.deleted_at;
  if (spec.collection === "notebooks") delete row.entries;
  if (spec.collection === "notebookEntries") delete row.notebookId;
  translateReferences(spec, row, reverse);
  return row;
}

function upsertTopLevel(
  db: ResearchDatabase,
  spec: CutoverSpec,
  record: ServerRow,
  change: CutoverSyncChange,
  reverse: ReverseIndex,
  map: CutoverIdMap,
): void {
  if (spec.collection === "templates" && record.system === true) return;
  const serverId = serverIdOf(record, change);
  const localId = reverseFor(reverse, spec.collection).get(serverId) ?? serverId;
  const target = rowsOf(db, spec.collection);
  const row = localRowFor(spec, record, localId, reverse);
  const index = target.findIndex((candidate) => String(candidate.id) === localId);
  if (index >= 0) target[index] = { ...target[index], ...row };
  else target.push(row);
  reverseFor(reverse, spec.collection).set(serverId, localId);
  map[spec.collection] = {
    ...(map[spec.collection] ?? {}),
    [localId]: {
      serverId,
      version: change.version,
    },
  };
}

function upsertNotebookEntry(
  db: ResearchDatabase,
  spec: CutoverSpec,
  record: ServerRow,
  change: CutoverSyncChange,
  reverse: ReverseIndex,
  map: CutoverIdMap,
): void {
  const serverId = serverIdOf(record, change);
  const serverNotebookId = record.notebookId;
  if (typeof serverNotebookId !== "string" || serverNotebookId === "") {
    throw new CutoverSyncProtocolError(
      `Notebook entry ${serverId} has no notebookId.`,
    );
  }
  const localNotebookId =
    reverseFor(reverse, "notebooks").get(serverNotebookId) ?? serverNotebookId;
  const notebook = db.notebooks.find((candidate) => candidate.id === localNotebookId);
  if (!notebook) {
    throw new CutoverSyncProtocolError(
      `Notebook entry ${serverId} references notebook ${localNotebookId}, which is not in the local mirror. Resync is required.`,
    );
  }
  const localId =
    reverseFor(reverse, spec.collection).get(serverId) ?? serverId;
  const row = localRowFor(spec, record, localId, reverse);
  const entries = entriesOf(notebook);
  const index = entries.findIndex((candidate) => String(candidate.id) === localId);
  if (index >= 0) entries[index] = { ...entries[index], ...row };
  else entries.push(row);
  reverseFor(reverse, spec.collection).set(serverId, localId);
  map[spec.collection] = {
    ...(map[spec.collection] ?? {}),
    [localId]: { serverId, version: change.version },
  };
}

function deleteTopLevel(
  db: ResearchDatabase,
  spec: CutoverSpec,
  change: CutoverSyncChange,
  reverse: ReverseIndex,
  map: CutoverIdMap,
): void {
  const localId = reverseFor(reverse, spec.collection).get(change.id);
  if (localId) {
    const rows = rowsOf(db, spec.collection);
    const index = rows.findIndex((candidate) => String(candidate.id) === localId);
    if (index >= 0) rows.splice(index, 1);
    if (map[spec.collection]) delete map[spec.collection][localId];
  }
  reverseFor(reverse, spec.collection).delete(change.id);
}

function deleteNotebookEntry(
  db: ResearchDatabase,
  spec: CutoverSpec,
  change: CutoverSyncChange,
  reverse: ReverseIndex,
  map: CutoverIdMap,
): void {
  const localId = reverseFor(reverse, spec.collection).get(change.id);
  if (localId) {
    for (const notebook of db.notebooks) {
      const entries = entriesOf(notebook);
      const index = entries.findIndex((candidate) => String(candidate.id) === localId);
      if (index >= 0) {
        entries.splice(index, 1);
        break;
      }
    }
    if (map[spec.collection]) delete map[spec.collection][localId];
  }
  reverseFor(reverse, spec.collection).delete(change.id);
}

function orderedSpecs(specs: readonly CutoverSpec[]): CutoverSpec[] {
  return [...specs].sort((left, right) => left.order - right.order);
}

export interface ApplySyncResult {
  database: ResearchDatabase;
  idMap: CutoverIdMap;
  applied: number;
}

/**
 * Apply a change page to a copy of the mirror. The caller writes the returned
 * database first and persists the cursor only afterwards.
 */
export function applySyncChanges(
  db: ResearchDatabase,
  map: CutoverIdMap,
  changes: readonly CutoverSyncChange[],
  specs: readonly CutoverSpec[] = WRITABLE_CUTOVER_SPECS,
): ApplySyncResult {
  const database = cloneDatabase(db);
  const nextMap = cloneMap(map);
  const reverse = buildReverseIndex(nextMap);
  let applied = 0;

  const upserts = changes
    .filter((change) => change.operation === "upsert")
    .sort(
      (left, right) =>
        specForPath(specs, left.collection).order -
        specForPath(specs, right.collection).order,
    );
  const deletes = changes
    .filter((change) => change.operation === "delete")
    .sort(
      (left, right) =>
        specForPath(specs, right.collection).order -
        specForPath(specs, left.collection).order,
    );

  for (const change of upserts) {
    const spec = specForPath(specs, change.collection);
    if (!isRecord(change.record)) {
      throw new CutoverSyncProtocolError(
        `Upsert ${spec.path}/${change.id} has no record.`,
      );
    }
    if (spec.collection === "notebookEntries") {
      upsertNotebookEntry(database, spec, change.record, change, reverse, nextMap);
    } else {
      upsertTopLevel(database, spec, change.record, change, reverse, nextMap);
    }
    applied += 1;
  }

  for (const change of deletes) {
    const spec = specForPath(specs, change.collection);
    if (spec.collection === "notebookEntries") {
      deleteNotebookEntry(database, spec, change, reverse, nextMap);
    } else {
      deleteTopLevel(database, spec, change, reverse, nextMap);
    }
    applied += 1;
  }

  return { database, idMap: nextMap, applied };
}

/**
 * Apply a full snapshot. Rows already mapped to a server id that is absent from
 * the snapshot are removed; unmapped local rows are retained so a resync never
 * deletes an unsynced local draft.
 */
export function applySyncSnapshot(
  db: ResearchDatabase,
  map: CutoverIdMap,
  snapshot: CutoverSyncSnapshot,
  specs: readonly CutoverSpec[] = WRITABLE_CUTOVER_SPECS,
): ApplySyncResult {
  const database = cloneDatabase(db);
  const nextMap = cloneMap(map);
  const reverse = buildReverseIndex(nextMap);
  let applied = 0;

  for (const spec of orderedSpecs(specs)) {
    const rows = snapshot.collections[spec.path];
    if (!Array.isArray(rows)) {
      throw new CutoverSyncProtocolError(
        `The sync snapshot is missing collection "${spec.path}".`,
      );
    }
    const serverIds = new Set(
      rows
        .map((row) => (typeof row.id === "string" ? row.id : null))
        .filter((id): id is string => Boolean(id)),
    );

    if (spec.collection === "notebookEntries") {
      for (const notebook of database.notebooks) {
        const entries = entriesOf(notebook);
        for (let index = entries.length - 1; index >= 0; index -= 1) {
          const localId = String(entries[index].id);
          const entry = nextMap[spec.collection]?.[localId];
          if (entry && !serverIds.has(entry.serverId)) {
            entries.splice(index, 1);
            delete nextMap[spec.collection][localId];
          }
        }
      }
    } else {
      for (const [localId, entry] of Object.entries(nextMap[spec.collection] ?? {})) {
        if (serverIds.has(entry.serverId)) continue;
        const target = rowsOf(database, spec.collection);
        const index = target.findIndex((candidate) => String(candidate.id) === localId);
        if (index >= 0) target.splice(index, 1);
        delete nextMap[spec.collection][localId];
      }
    }

    for (const record of rows) {
      if (spec.collection === "templates" && record.system === true) continue;
      const change: CutoverSyncChange = {
        collection: spec.path,
        id: String(record.id),
        operation: "upsert",
        version: typeof record.version === "number" ? record.version : 1,
        record,
      };
      if (spec.collection === "notebookEntries") {
        upsertNotebookEntry(database, spec, record, change, reverse, nextMap);
      } else {
        upsertTopLevel(database, spec, record, change, reverse, nextMap);
      }
      applied += 1;
    }
  }

  return { database, idMap: nextMap, applied };
}

export interface CutoverSyncPullResult {
  applied: number;
  cursor: string;
  pages: number;
}

export interface CutoverSyncResyncResult {
  applied: number;
  cursor: string;
}

export interface CutoverSyncOptions {
  workspaceId: string;
  source: CutoverSyncSource;
  read: () => ResearchDatabase;
  write: (db: ResearchDatabase) => void;
  idMapStore: CutoverIdMapStore;
  checkpointStore: CutoverSyncCheckpointStore;
  specs?: readonly CutoverSpec[];
  maxPages?: number;
}

export interface CutoverSyncClient {
  readonly workspaceId: string;
  checkpoint(): string | null;
  /** Apply every page after the checkpoint, then durably advance it. */
  pull(options?: { signal?: AbortSignal }): Promise<CutoverSyncPullResult>;
  /** Discard the checkpoint and replace every mapped row from a snapshot. */
  resync(options?: { signal?: AbortSignal }): Promise<CutoverSyncResyncResult>;
}

function isInvalidCursor(error: unknown): boolean {
  if (!(error instanceof CutoverHttpError) || error.status !== 400) return false;
  if (!isRecord(error.body)) return false;
  const errors = error.body.errors;
  return (
    Array.isArray(errors) &&
    errors.some(
      (entry) =>
        isRecord(entry) &&
        (entry.code === "INVALID_CURSOR" || entry.code === "STALE_CURSOR"),
    )
  );
}

export function createCutoverSyncClient(options: CutoverSyncOptions): CutoverSyncClient {
  const { workspaceId, source, read, write, idMapStore, checkpointStore } = options;
  const specs = options.specs ?? WRITABLE_CUTOVER_SPECS;
  const maxPages = Math.max(1, Math.floor(options.maxPages ?? 1000));

  async function pull(
    requestOptions: { signal?: AbortSignal } = {},
  ): Promise<CutoverSyncPullResult> {
    let cursor = checkpointStore.load();
    let map = idMapStore.load();
    let applied = 0;
    let pages = 0;

    for (;;) {
      let page: CutoverSyncPage;
      try {
        page = await source.sync(cursor, requestOptions);
      } catch (error) {
        if (isInvalidCursor(error)) {
          throw new CutoverSyncCursorError(
            "The sync checkpoint was rejected. Call resync() to replace the mirror from a snapshot.",
            error,
          );
        }
        throw error;
      }
      pages += 1;

      if (page.changes.length > 0) {
        const result = applySyncChanges(read(), map, page.changes, specs);
        write(result.database);
        map = result.idMap;
        idMapStore.save(map);
        applied += result.applied;
      }
      cursor = page.cursor;
      checkpointStore.save(cursor);
      if (!page.hasMore) break;
      if (pages >= maxPages) {
        throw new CutoverSyncProtocolError(
          `The sync feed exceeded the ${maxPages}-page safety limit.`,
        );
      }
    }

    return { applied, cursor: cursor ?? "", pages };
  }

  async function resync(
    requestOptions: { signal?: AbortSignal } = {},
  ): Promise<CutoverSyncResyncResult> {
    const snapshot = await source.syncSnapshot(requestOptions);
    const result = applySyncSnapshot(read(), idMapStore.load(), snapshot, specs);
    write(result.database);
    idMapStore.save(result.idMap);
    checkpointStore.save(snapshot.cursor);
    return { applied: result.applied, cursor: snapshot.cursor };
  }

  return {
    workspaceId,
    checkpoint: () => checkpointStore.load(),
    pull,
    resync,
  };
}
