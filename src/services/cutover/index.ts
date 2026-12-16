import type { ResearchDatabase } from "@/types";
import { createWorkspaceMirror } from "@/services/mock/storage";
import { wait } from "@/services/mock/client";
import type { WorkspaceTransport } from "@/services/contracts";
import { readCutoverConfig } from "./config";
import {
  createCutoverWorkspaceContext,
  type CutoverWorkspaceContext,
} from "./context";
import { coverageSummary, type CoverageSummary } from "./coverage";
import type { CutoverConfig } from "./types";

export type CutoverMode = "local" | "server";

export interface CutoverStatus {
  mode: CutoverMode;
  config: CutoverConfig;
  /** WP-5: the cutover is deliberately partial, never full server authority. */
  authority: "partial";
  coverage: CoverageSummary;
}

/** Report the configured mode without creating a transport or any network I/O. */
export function cutoverStatus(): CutoverStatus {
  const config = readCutoverConfig();
  return {
    mode: config.enabled ? "server" : "local",
    config,
    authority: "partial",
    coverage: coverageSummary(),
  };
}

let defaultContext: { key: string; context: CutoverWorkspaceContext } | null =
  null;

/**
 * Resolve the default workspace-scoped cutover context.
 *
 * The context owns one client, id map, journal, checkpoint, and sync client.
 * Every store key is scoped by workspace, so a future workspace switch cannot
 * reuse another tenant's cache. Disabled is still the default.
 */
export function maybeCreateCutoverContext(): CutoverWorkspaceContext | null {
  const config = readCutoverConfig();
  if (!config.enabled || !config.baseUrl || !config.workspaceId) return null;

  const key = JSON.stringify([config.baseUrl, config.workspaceId]);
  if (defaultContext?.key === key) return defaultContext.context;

  const mirror = createWorkspaceMirror(key, config.workspaceId);
  const context = createCutoverWorkspaceContext({
    workspaceId: config.workspaceId,
    baseUrl: config.baseUrl,
    read: mirror.read,
    write: mirror.write,
    storageScope: key,
    wait,
  });
  defaultContext = { key, context };
  return context;
}

/**
 * Apply a server-confirmed change directly to the active workspace mirror.
 *
 * Document uploads already exist on the server; writing their metadata into the
 * mirror must not enqueue another cutover create. Returns `false` when cutover
 * is not configured so callers can fall back to the normal local transport.
 */
export function writeCutoverMirror(
  updater: (db: ResearchDatabase) => void,
): boolean {
  const config = readCutoverConfig();
  if (!config.enabled || !config.baseUrl || !config.workspaceId) return false;
  const key = JSON.stringify([config.baseUrl, config.workspaceId]);
  const mirror = createWorkspaceMirror(key, config.workspaceId);
  const database = mirror.read();
  updater(database);
  mirror.write(database);
  return true;
}

/**
 * Resolve the cutover transport, or `null` when the flag is off or incomplete.
 *
 * Disabled is the default. Returning `null` lets the transport boundary keep
 * the unchanged local adapter and guarantees a default install makes no
 * request.
 */
export function maybeCreateCutoverTransport(): WorkspaceTransport | null {
  return maybeCreateCutoverContext()?.transport ?? null;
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
export {
  COLLECTION_COVERAGE,
  SYNCED_COLLECTIONS,
  SYNCED_PATHS,
  assertCoverageComplete,
  coverageFor,
  coverageSummary,
} from "./coverage";
export type {
  CollectionCoverageEntry,
  CollectionDisposition,
  CollectionStorage,
  CoverageSummary,
} from "./coverage";
export {
  DEFAULT_CUTOVER_CLIENT_OPTIONS,
  contextTransport,
  createCutoverWorkspaceContext,
  createCutoverWorkspaceRegistry,
} from "./context";
export type {
  CutoverWorkspaceContext,
  CutoverWorkspaceContextOptions,
  CutoverWorkspaceRegistry,
} from "./context";
export {
  CUTOVER_SYNC_KEY_PREFIX,
  CutoverSyncCursorError,
  CutoverSyncProtocolError,
  applySyncChanges,
  applySyncSnapshot,
  createCutoverSyncClient,
  createLocalStorageSyncCheckpointStore,
  createMemorySyncCheckpointStore,
} from "./sync";
export type {
  ApplySyncResult,
  CutoverSyncCheckpointStore,
  CutoverSyncClient,
  CutoverSyncOptions,
  CutoverSyncPullResult,
  CutoverSyncResyncResult,
  CutoverSyncSource,
} from "./sync";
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
  CutoverSyncChange,
  CutoverSyncPage,
  CutoverSyncSnapshot,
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
