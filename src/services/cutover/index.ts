import { loadDatabase, saveDatabase } from "@/services/mock/storage";
import { wait } from "@/services/mock/client";
import type { WorkspaceTransport } from "@/services/contracts";
import { createCutoverClient } from "./client";
import { readCutoverConfig } from "./config";
import { createLocalStorageIdMapStore } from "./idmap";
import { createLocalStorageJournalStore } from "./journal";
import { createCutoverTransport, type CutoverTransport } from "./transport";
import type { CutoverConfig } from "./types";

export type CutoverMode = "local" | "server";

export interface CutoverStatus {
  mode: CutoverMode;
  config: CutoverConfig;
}

/** Report the configured mode without creating a transport or any network I/O. */
export function cutoverStatus(): CutoverStatus {
  const config = readCutoverConfig();
  return { mode: config.enabled ? "server" : "local", config };
}

/**
 * Resolve the cutover transport, or `null` when the flag is off or incomplete.
 *
 * Disabled is the default. Returning `null` lets the transport boundary keep
 * the unchanged local adapter and guarantees a default install makes no
 * request.
 */
export function maybeCreateCutoverTransport(): CutoverTransport | null {
  const config = readCutoverConfig();
  if (!config.enabled || !config.baseUrl || !config.workspaceId) return null;

  const baseUrl = config.baseUrl;
  const workspaceId = config.workspaceId;
  const client = createCutoverClient({
    baseUrl,
    workspaceId,
    // Bounded per-attempt deadline. A timeout is an unknown outcome, so the
    // transport keeps the journal and replays the same idempotency key.
    timeoutMs: 15_000,
    // Retries stay within one batch key; 4xx validation/auth/conflicts never retry.
    retry: { maxAttempts: 3, baseDelayMs: 250, maxDelayMs: 2_000 },
    // Stop hammering a dead server without ever discarding a pending journal.
    circuit: { failureThreshold: 5, cooldownMs: 10_000 },
  });
  return createCutoverTransport({
    config,
    client,
    read: loadDatabase,
    write: saveDatabase,
    idMapStore: createLocalStorageIdMapStore(workspaceId),
    journalStore: createLocalStorageJournalStore(workspaceId),
    wait,
  });
}

/** Resolve a transport for the active mode. Always returns a usable adapter. */
export function selectTransport(local: WorkspaceTransport): WorkspaceTransport {
  return maybeCreateCutoverTransport() ?? local;
}

export {
  createCutoverClient,
  CutoverAbortedError,
  CutoverCircuitOpenError,
  CutoverHttpError,
  CutoverTimeoutError,
} from "./client";
export { readCutoverConfig } from "./config";
export { planChanges, changedFields, isSoftDeleted, stableStringify } from "./diff";
export {
  createLocalStorageIdMapStore,
  createMemoryIdMapStore,
  reconcileIdMap,
} from "./idmap";
export {
  createLocalStorageJournalStore,
  createMemoryJournalStore,
  CUTOVER_JOURNAL_KEY_PREFIX,
} from "./journal";
export type {
  CutoverJournalEntry,
  CutoverJournalPhase,
  CutoverJournalStore,
} from "./journal";
export { CUTOVER_SPECS, LOCAL_ONLY_COLLECTIONS, WRITABLE_CUTOVER_SPECS } from "./scope";
export {
  createCutoverTransport,
  CutoverCancellationError,
  CutoverConflictError,
  CutoverJournalScopeError,
  CutoverMappingError,
  CutoverRecoveryPendingError,
  CutoverUnsupportedError,
} from "./transport";
export type {
  CutoverChange,
  CutoverBatchOperation,
  CutoverBatchResponse,
  CutoverBatchResultItem,
  CutoverConfig,
  CutoverIdMap,
  CutoverIdMapEntry,
  CutoverRunReport,
  CutoverSpec,
  CutoverWriteStats,
  ServerRow,
} from "./types";
export type {
  CutoverConflictDetails,
  CutoverMutationOptions,
  CutoverPendingMutation,
  CutoverRecoveryResult,
  CutoverTransport,
} from "./transport";
