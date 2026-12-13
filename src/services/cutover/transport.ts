import type { ResearchDatabase } from "@/types";
import type { WorkspaceTransport } from "@/services/contracts";
import { PersistenceError } from "@/lib/errors";
import {
  CutoverAbortedError,
  CutoverHttpError,
  type CutoverClient,
} from "./client";
import { changedFields, planChanges, type CutoverPlan } from "./diff";
import {
  createLocalStorageIdMapStore,
  reconcileIdMap,
  type CutoverIdMapStore,
  type ReconcileResult,
} from "./idmap";
import {
  createLocalStorageJournalStore,
  type CutoverJournalEntry,
  type CutoverJournalStore,
} from "./journal";
import { WRITABLE_CUTOVER_SPECS } from "./scope";
import type {
  CutoverBatchOperation,
  CutoverBatchResponse,
  CutoverBatchResultItem,
  CutoverChange,
  CutoverConfig,
  CutoverIdMap,
  CutoverLogger,
  CutoverSpec,
  CutoverWriteStats,
} from "./types";

export class CutoverMappingError extends Error {
  constructor(
    message: string,
    readonly missing: ReadonlyArray<{ collection: string; localId: string; field: string }>,
  ) {
    super(message);
    this.name = "CutoverMappingError";
  }
}

export class CutoverUnsupportedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CutoverUnsupportedError";
  }
}

/**
 * The server committed the batch but the local mirror could not be written.
 * The durable journal keeps the exact snapshot; recovery happens before the
 * next mutation or through `recover()`.
 */
export class CutoverRecoveryPendingError extends Error {
  constructor(
    message: string,
    readonly cause: unknown,
  ) {
    super(message);
    this.name = "CutoverRecoveryPendingError";
  }
}

export class CutoverJournalScopeError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CutoverJournalScopeError";
  }
}

/**
 * The server rejected this batch with a version conflict. The local mirror and
 * the caller's unsaved form state are untouched; the payload carries enough
 * context to show the conflict and let the user reapply their change.
 */
export class CutoverConflictError extends Error {
  constructor(
    message: string,
    readonly details: CutoverConflictDetails,
  ) {
    super(message);
    this.name = "CutoverConflictError";
  }
}

export interface CutoverConflictDetails {
  /** Server resource path, e.g. `projects`. */
  collection?: string;
  operation?: "create" | "update" | "delete";
  serverId?: string;
  localId?: string;
  /** Current server representation returned with 409 VERSION_CONFLICT. */
  serverRecord?: Record<string, unknown>;
  /** The local change the user attempted, preserved for reapplication. */
  attempted?: Record<string, unknown>;
  /** The local record before the attempted change. */
  localRecord?: Record<string, unknown>;
}

/**
 * The caller cancelled while the outcome was still unknown. The journal is
 * deliberately retained: cancellation stops waiting, it does not prove the
 * server failed to commit. `recover()` replays the same idempotent batch.
 */
export class CutoverCancellationError extends Error {
  constructor(
    message: string,
    readonly journalId: string,
    readonly cause: unknown,
  ) {
    super(message);
    this.name = "CutoverCancellationError";
  }
}

export interface CutoverMutationOptions {
  signal?: AbortSignal;
}

export interface CutoverTransportOptions {
  /** Must be enabled; `maybeCreateCutoverTransport` enforces this. */
  config: CutoverConfig;
  client: CutoverClient;
  read: () => ResearchDatabase;
  write: (db: ResearchDatabase) => void;
  specs?: readonly CutoverSpec[];
  idMapStore?: CutoverIdMapStore;
  hasSyncCheckpoint?: () => boolean;
  journalStore?: CutoverJournalStore;
  logger?: CutoverLogger;
  wait?: () => Promise<void>;
  now?: () => Date;
}

export interface CutoverPendingMutation {
  id: string;
  phase: "pending" | "server-committed";
  createdAt: string;
  operations: number;
}

export interface CutoverRecoveryResult {
  id: string;
  phase: "pending" | "server-committed";
  /** True when a pending batch was resent and the server confirmed it. */
  replayed: boolean;
  operations: number;
}

export interface CutoverTransport extends WorkspaceTransport {
  readonly kind: "http";
  /** Mutate atomically, optionally cancelling the wait without losing the journal. */
  mutate<T>(
    updater: (db: ResearchDatabase) => T,
    options?: CutoverMutationOptions,
  ): Promise<T>;
  stats(): CutoverWriteStats;
  idMap(): CutoverIdMap;
  reconcile(): Promise<ReconcileResult>;
  /** Replay or finish an interrupted mutation. Returns null when none exists. */
  recover(): Promise<CutoverRecoveryResult | null>;
  /** Describe the journal entry blocking full recovery, if any. */
  pending(): CutoverPendingMutation | null;
  mode(): "server";
}

function cloneDatabase(db: ResearchDatabase): ResearchDatabase {
  if (typeof structuredClone === "function") return structuredClone(db);
  return JSON.parse(JSON.stringify(db)) as ResearchDatabase;
}

function cloneMap(map: CutoverIdMap): CutoverIdMap {
  if (typeof structuredClone === "function") return structuredClone(map);
  return JSON.parse(JSON.stringify(map)) as CutoverIdMap;
}

function specFor(
  collection: string,
  specs: readonly CutoverSpec[],
): CutoverSpec {
  const spec = specs.find((item) => item.collection === collection);
  if (!spec) throw new Error(`No cutover spec for ${collection}.`);
  return spec;
}

/** One stable, unique reference per changed local row. */
function refOf(collection: string, localId: string): string {
  return `${collection}:${localId}`;
}

function splitRef(ref: string): { collection: string; localId: string } | null {
  const index = ref.indexOf(":");
  if (index <= 0 || index === ref.length - 1) return null;
  return { collection: ref.slice(0, index), localId: ref.slice(index + 1) };
}

function normalizeValue(
  spec: CutoverSpec,
  field: string,
  value: unknown,
  map: CutoverIdMap,
  plannedCreates: ReadonlyMap<string, string> | undefined,
): unknown {
  if (value === null || value === undefined) return value;
  if (spec.dateFields?.includes(field) && typeof value === "string") {
    return value.slice(0, 10);
  }
  const target = spec.references?.[field];
  if (target && typeof value === "string") {
    const planned = plannedCreates?.get(refOf(target, value));
    if (planned) return { $ref: planned };
    const mapped = map[target]?.[value];
    if (!mapped) {
      throw new CutoverMappingError(
        `No server identity for ${target} ${value} referenced by ${spec.collection}.${field}.`,
        [{ collection: spec.collection, localId: value, field }],
      );
    }
    return mapped.serverId;
  }
  return value;
}

function buildPayload(
  spec: CutoverSpec,
  record: Record<string, unknown>,
  kind: CutoverChange["kind"],
  map: CutoverIdMap,
  fields?: readonly string[],
  plannedCreates?: ReadonlyMap<string, string>,
): Record<string, unknown> {
  const createOnly = new Set(spec.createOnlyFields ?? []);
  const selected = (fields ?? spec.fields).filter(
    (field) => kind === "create" || !createOnly.has(field),
  );
  const payload: Record<string, unknown> = {};
  for (const field of selected) {
    const value = record[field];
    if (value === undefined) continue;
    if (value === null) {
      payload[field] = null;
      continue;
    }
    payload[field] = normalizeValue(spec, field, value, map, plannedCreates);
  }
  return payload;
}

/**
 * Pre-flight every planned change so a missing identity or a forward reference
 * aborts before the batch request. Rows created in the same batch count because
 * the server resolves `$ref` values against earlier create operations.
 */
function validatePlan(
  plan: CutoverPlan,
  map: CutoverIdMap,
  specs: readonly CutoverSpec[],
): void {
  const createIndex = new Map<string, number>();
  plan.changes.forEach((change, index) => {
    if (change.kind === "create") {
      createIndex.set(refOf(change.collection, change.localId), index);
    }
  });
  const missing: Array<{ collection: string; localId: string; field: string }> = [];

  plan.changes.forEach((change, index) => {
    const spec = specFor(change.collection, specs);
    if (change.kind !== "create" && !map[spec.collection]?.[change.localId]) {
      missing.push({
        collection: spec.collection,
        localId: change.localId,
        field: "id",
      });
    }
    const record = change.after ?? change.before;
    if (!record) return;
    for (const field of Object.keys(spec.references ?? {})) {
      const value = record[field];
      if (typeof value !== "string" || value === "") continue;
      const target = spec.references?.[field];
      if (!target) continue;
      if (map[target]?.[value]) continue;
      const plannedIndex = createIndex.get(refOf(target, value));
      if (plannedIndex !== undefined && plannedIndex < index) continue;
      missing.push({ collection: spec.collection, localId: change.localId, field });
    }
  });

  if (missing.length > 0) {
    const preview = missing
      .slice(0, 5)
      .map((entry) => `${entry.collection}.${entry.field}=${entry.localId}`)
      .join(", ");
    throw new CutoverMappingError(
      `Cutover stopped before writing: ${missing.length} local record(s) have no server identity (${preview}).`,
      missing,
    );
  }
}

interface PreparedBatch {
  operations: CutoverBatchOperation[];
  skipped: number;
}

function prepareBatch(
  plan: CutoverPlan,
  map: CutoverIdMap,
  specs: readonly CutoverSpec[],
): PreparedBatch {
  const plannedCreates = new Map<string, string>();
  for (const change of plan.changes) {
    if (change.kind === "create") {
      const ref = refOf(change.collection, change.localId);
      plannedCreates.set(ref, ref);
    }
  }

  const operations: CutoverBatchOperation[] = [];
  let skipped = 0;
  for (const change of plan.changes) {
    const spec = specFor(change.collection, specs);
    const clientRef = refOf(change.collection, change.localId);

    if (change.kind === "create" && change.after) {
      operations.push({
        op: "create",
        collection: spec.path,
        clientRef,
        data: buildPayload(spec, change.after, "create", map, undefined, plannedCreates),
      });
      continue;
    }

    const entry = map[spec.collection]?.[change.localId];
    if (!entry) {
      throw new CutoverMappingError(
        `No server identity for ${change.kind} ${spec.collection} ${change.localId}.`,
        [{ collection: spec.collection, localId: change.localId, field: "id" }],
      );
    }

    if (change.kind === "update" && change.after && change.before) {
      const fields = changedFields(spec, change.before, change.after);
      if (fields.length === 0) {
        skipped += 1;
        continue;
      }
      operations.push({
        op: "update",
        collection: spec.path,
        id: entry.serverId,
        clientRef,
        ifMatch: `"${entry.version}"`,
        data: buildPayload(spec, change.after, "update", map, fields, plannedCreates),
      });
      continue;
    }

    if (change.kind === "delete") {
      operations.push({
        op: "delete",
        collection: spec.path,
        id: entry.serverId,
        clientRef,
        ifMatch: `"${entry.version}"`,
      });
    }
  }

  return { operations, skipped };
}

function applyBatchResults(
  base: CutoverIdMap,
  operations: readonly CutoverBatchOperation[],
  results: readonly CutoverBatchResultItem[],
): CutoverIdMap {
  const next = cloneMap(base);
  for (const result of results) {
    const operation = operations[result.index];
    const ref = operation?.clientRef ?? result.clientRef ?? null;
    if (!ref) continue;
    const parts = splitRef(ref);
    if (!parts) continue;
    if (result.op === "delete") {
      delete next[parts.collection]?.[parts.localId];
      continue;
    }
    next[parts.collection] = {
      ...(next[parts.collection] ?? {}),
      [parts.localId]: { serverId: result.id, version: result.version },
    };
  }
  return next;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function errorCodeOf(body: unknown): string | null {
  if (!isRecord(body)) return null;
  const code = body.code;
  return typeof code === "string" && code.trim() !== "" ? code : null;
}

/** A 409 VERSION_CONFLICT carries the authoritative row and applies nothing. */
function isVersionConflict(error: unknown): error is CutoverHttpError {
  if (!(error instanceof CutoverHttpError) || error.status !== 409) return false;
  const code = errorCodeOf(error.body);
  if (code) return code === "VERSION_CONFLICT";
  // Test doubles may return the current row directly instead of a problem doc.
  return isRecord(error.body) && typeof error.body.id === "string";
}

function isCancelled(error: unknown): boolean {
  return error instanceof CutoverAbortedError || Boolean(error instanceof CutoverHttpError && error.aborted);
}

/**
 * A 4xx that proves the server did not apply this batch is final.
 *
 * Timeouts, aborts, circuit-open refusals, and network/5xx failures are never
 * definitive. `IDEMPOTENCY_KEY_REUSED` and an in-flight key conflict are also
 * retained: the same key may already have committed a different body.
 */
function isDefinitiveRejection(error: unknown): boolean {
  if (!(error instanceof CutoverHttpError)) return false;
  if (error.timedOut || error.aborted || error.circuitOpen) return false;
  const status = error.status;
  if (status < 400 || status >= 500) return false;
  if (status === 408 || status === 425 || status === 429) return false;
  const code = errorCodeOf(error.body);
  if (code === "IDEMPOTENCY_KEY_REUSED" || code === "CONFLICT") return false;
  return true;
}

function buildConflict(
  error: CutoverHttpError,
  entry: CutoverJournalEntry,
  specs: readonly CutoverSpec[],
  localDatabase: ResearchDatabase,
): CutoverConflictError {
  const body = isRecord(error.body) ? error.body : null;
  const current = body && isRecord(body.current) ? body.current : body;
  const serverRecord = isRecord(current) ? { ...current } : undefined;
  const serverId = typeof serverRecord?.id === "string" ? serverRecord.id : undefined;

  const operation =
    entry.operations.find((candidate) => candidate.id && candidate.id === serverId) ??
    entry.operations.find((candidate) => candidate.op !== "create");
  const parts = operation?.clientRef ? splitRef(operation.clientRef) : null;

  let localRecord: Record<string, unknown> | undefined;
  if (parts) {
    try {
      const record = specFor(parts.collection, specs)
        .records(localDatabase)
        .find((candidate) => String(candidate.id) === parts.localId);
      localRecord = record ? { ...record } : undefined;
    } catch {
      localRecord = undefined;
    }
  }

  return new CutoverConflictError(
    "This record changed on the server since you loaded it. Your unsaved changes were kept. " +
      "Reload the latest version and reapply them; nothing was overwritten.",
    {
      collection: operation?.collection,
      operation: operation?.op,
      serverId,
      localId: parts?.localId,
      serverRecord,
      attempted: operation?.data ? { ...operation.data } : undefined,
      localRecord,
    },
  );
}

function newJournalId(workspaceId: string): string {
  const cryptoObject = globalThis.crypto as Crypto | undefined;
  const suffix =
    cryptoObject && typeof cryptoObject.randomUUID === "function"
      ? cryptoObject.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  return `${workspaceId}:${suffix}`;
}

/** Matches the server-side whole-batch limit; never split a mutation. */
export const MAX_BATCH_OPERATIONS = 200;

/**
 * Server-authoritative write-through transport.
 *
 * Reads stay local and authoritative for the UI. A mutation runs against a
 * clone, the whole difference is sent as one atomic batch, and only then is the
 * clone committed to the local mirror. A durable journal makes every step
 * recoverable across a process restart; it is written before the request, so a
 * journal failure aborts with no server write.
 */
export function createCutoverTransport(options: CutoverTransportOptions): CutoverTransport {
  if (!options.config.enabled || !options.config.baseUrl || !options.config.workspaceId) {
    throw new Error("createCutoverTransport requires an enabled cutover configuration.");
  }
  const workspaceId = options.config.workspaceId;
  const specs = options.specs ?? WRITABLE_CUTOVER_SPECS;
  const store = options.idMapStore ?? createLocalStorageIdMapStore(workspaceId);
  const journal = options.journalStore ?? createLocalStorageJournalStore(workspaceId);
  const logger: CutoverLogger = options.logger ?? console;
  const wait = options.wait ?? (() => Promise.resolve());
  const now = options.now ?? (() => new Date());
  let map: CutoverIdMap | null = null;
  let lastReconcile: ReconcileResult | null = null;
  let skipped = 0;
  let recoveryAttempted = false;
  let recoveryInFlight: Promise<CutoverRecoveryResult | null> | null = null;
  let mutationInFlight = false;
  let queue: Promise<void> = Promise.resolve();

  async function ensureMap(): Promise<CutoverIdMap> {
    if (map) return map;
    if (options.hasSyncCheckpoint?.()) {
      // Synced mappings carry the same version as the mirror the user edited.
      // Re-reading the server by title here can replace that stale version,
      // bypassing the conflict check, or lose identity if its title changed.
      map = store.load();
      return map;
    }
    return reconcileMap();
  }

  async function reconcileMap(): Promise<CutoverIdMap> {
    const result = await reconcileIdMap(options.read(), options.client, specs);
    map = result.map;
    lastReconcile = result;
    store.save(map);
    if (result.ambiguous.length > 0) {
      logger.warn("cutover_idmap_ambiguous", {
        count: result.ambiguous.length,
        sample: result.ambiguous.slice(0, 5),
      });
    }
    return map;
  }

  function clearJournalQuietly(): void {
    try {
      journal.clear();
    } catch (error) {
      logger.warn("cutover_journal_clear_failed", { error: String(error) });
    }
  }

  /**
   * Persist the server-confirmed batch, then install the local snapshot.
   * The journal is only cleared after the local mirror is durable.
   */
  function finalize(
    entry: CutoverJournalEntry,
    response: CutoverBatchResponse,
  ): void {
    const nextMap = applyBatchResults(entry.idMap, entry.operations, response.results);
    store.save(nextMap);

    const committed: CutoverJournalEntry = {
      ...entry,
      phase: "server-committed",
      idMap: nextMap,
      results: response.results,
    };
    try {
      journal.save(committed);
    } catch (error) {
      // The pending entry is still enough for an idempotent replay, so this is
      // recoverable; surface it in logs instead of failing the write phase.
      logger.warn("cutover_journal_commit_mark_failed", { error: String(error) });
    }

    try {
      options.write(entry.targetDatabase);
    } catch (error) {
      throw new CutoverRecoveryPendingError(
        "The server committed this change, but the local mirror could not be saved. " +
          "It will be recovered from the mutation journal; no local change was applied.",
        error,
      );
    }
    map = nextMap;
    clearJournalQuietly();
  }

  async function recoverOnce(): Promise<CutoverRecoveryResult | null> {
    const entry = journal.load();
    if (!entry) return null;
    if (entry.workspaceId !== workspaceId) {
      throw new CutoverJournalScopeError(
        "The mutation journal belongs to a different workspace and was not applied.",
      );
    }
    if (!entry.idMap || typeof entry.idMap !== "object" || Array.isArray(entry.idMap)) {
      throw new PersistenceError(
        "The mutation journal has no usable id map. No automatic recovery was attempted.",
      );
    }

    if (entry.phase === "server-committed") {
      store.save(entry.idMap);
      try {
        options.write(entry.targetDatabase);
      } catch (error) {
        throw new CutoverRecoveryPendingError(
          "The server change is durable, but the local mirror is still not writable. " +
            "Recovery remains queued in the mutation journal.",
          error,
        );
      }
      map = entry.idMap;
      clearJournalQuietly();
      return {
        id: entry.id,
        phase: entry.phase,
        replayed: false,
        operations: entry.operations.length,
      };
    }

    let response: CutoverBatchResponse;
    try {
      response = await options.client.batch(entry.operations, entry.id);
    } catch (error) {
      if (isVersionConflict(error)) {
        clearJournalQuietly();
        throw buildConflict(error, entry, specs, options.read());
      }
      if (isDefinitiveRejection(error)) {
        // The server rejected the whole batch, so no server write survived.
        clearJournalQuietly();
      }
      throw error;
    }
    finalize(entry, response);
    return {
      id: entry.id,
      phase: "server-committed",
      replayed: true,
      operations: entry.operations.length,
    };
  }

  function recover(): Promise<CutoverRecoveryResult | null> {
    if (!recoveryInFlight) {
      recoveryInFlight = recoverOnce().finally(() => {
        recoveryInFlight = null;
      });
    }
    return recoveryInFlight;
  }

  async function ensureRecovered(): Promise<void> {
    if (recoveryAttempted) return;
    await recover();
    recoveryAttempted = true;
  }

  async function mutateOnce<T>(
    updater: (db: ResearchDatabase) => T,
    mutationOptions: CutoverMutationOptions,
  ): Promise<T> {
    if (mutationOptions.signal?.aborted) {
      throw new CutoverAbortedError(
        "The change was cancelled before it started. No server request was sent.",
        "mutation",
        false,
      );
    }
    mutationInFlight = true;
    try {
      await wait();
      await ensureRecovered();

      const before = options.read();
      const working = cloneDatabase(before);
      const result = updater(working);
      const plan = planChanges(before, working, specs);
      if (plan.restores.length > 0) {
        throw new CutoverUnsupportedError(
          `Restoring a soft-deleted record is not supported during cutover ` +
            `(${plan.restores.length} record(s) would need a server undelete).`,
        );
      }
      if (plan.changes.length === 0) {
        options.write(working);
        return result;
      }

      const current = await ensureMap();
      validatePlan(plan, current, specs);
      const prepared = prepareBatch(plan, current, specs);
      skipped += prepared.skipped;
      if (prepared.operations.length === 0) {
        options.write(working);
        return result;
      }
      if (prepared.operations.length > MAX_BATCH_OPERATIONS) {
        throw new CutoverUnsupportedError(
          `This change touches ${prepared.operations.length} server records, above the ` +
            `${MAX_BATCH_OPERATIONS}-operation atomic batch limit. Split the change into ` +
            "smaller saved mutations; no server write was attempted.",
        );
      }

      logger.info?.("cutover_write_plan", {
        changes: plan.changes.length,
        operations: prepared.operations.length,
        creates: prepared.operations.filter((operation) => operation.op === "create").length,
        updates: prepared.operations.filter((operation) => operation.op === "update").length,
        deletes: prepared.operations.filter((operation) => operation.op === "delete").length,
        atomic: true,
      });

      const entry: CutoverJournalEntry = {
        version: 1,
        id: newJournalId(workspaceId),
        workspaceId,
        createdAt: now().toISOString(),
        phase: "pending",
        operations: prepared.operations,
        idMap: cloneMap(current),
        targetDatabase: cloneDatabase(working),
      };

      // Synchronous and verified: a journal failure aborts before any request.
      journal.save(entry);

      let response: CutoverBatchResponse;
      try {
        response = await options.client.batch(prepared.operations, entry.id, {
          signal: mutationOptions.signal,
        });
      } catch (error) {
        if (error instanceof CutoverAbortedError && !error.requestSent) {
          // The request definitely never left the client, so nothing can have
          // committed and the journal entry is not needed.
          clearJournalQuietly();
          throw error;
        }
        if (isCancelled(error)) {
          // Cancellation stops waiting; it does not prove the server failed to
          // commit. Keep the journal so recovery replays the same key.
          throw new CutoverCancellationError(
            "The change was cancelled before a confirmed response. The server may have " +
              "committed it; the mutation journal will replay the same idempotent batch.",
            entry.id,
            error,
          );
        }
        if (isVersionConflict(error)) {
          clearJournalQuietly();
          throw buildConflict(error, entry, specs, before);
        }
        if (isDefinitiveRejection(error)) {
          // Whole-batch rejection: the server applied nothing for this attempt.
          clearJournalQuietly();
        }
        throw error;
      }

      finalize(entry, response);
      return result;
    } finally {
      mutationInFlight = false;
    }
  }

  function enqueue<T>(task: () => Promise<T>): Promise<T> {
    const run = queue.then(task, task);
    queue = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }

  return {
    kind: "http",
    apiVersion: "v1",

    async read<T>(selector: (db: ResearchDatabase) => T): Promise<T> {
      await wait();
      // Recover an interrupted mutation before serving local state, unless a
      // mutation is already in flight (it owns recovery and the journal).
      if (!mutationInFlight) await ensureRecovered();
      return selector(options.read());
    },

    mutate<T>(
      updater: (db: ResearchDatabase) => T,
      mutationOptions: CutoverMutationOptions = {},
    ): Promise<T> {
      return enqueue(() => mutateOnce(updater, mutationOptions));
    },

    stats(): CutoverWriteStats {
      return { ...options.client.stats(), skipped };
    },

    idMap(): CutoverIdMap {
      return map ?? store.load();
    },

    async reconcile(): Promise<ReconcileResult> {
      await ensureRecovered();
      map = null;
      lastReconcile = null;
      await reconcileMap();
      return lastReconcile ?? { map: map ?? {}, ambiguous: [] };
    },

    recover,

    pending(): CutoverPendingMutation | null {
      const entry = journal.load();
      if (!entry) return null;
      return {
        id: entry.id,
        phase: entry.phase,
        createdAt: entry.createdAt,
        operations: entry.operations.length,
      };
    },

    mode: () => "server" as const,
  };
}

/** Timestamp helper shared by the run report. */
export function cutoverTimestamp(now: () => Date = () => new Date()): string {
  return now().toISOString();
}
