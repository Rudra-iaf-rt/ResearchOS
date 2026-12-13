import type { ResearchDatabase } from "@/types";
import type { WorkspaceTransport } from "@/services/contracts";
import {
  createCutoverClient,
  type CutoverClient,
  type CutoverClientOptions,
} from "./client";
import {
  createLocalStorageIdMapStore,
  type CutoverIdMapStore,
} from "./idmap";
import {
  createLocalStorageJournalStore,
  type CutoverJournalStore,
} from "./journal";
import {
  createCutoverSyncClient,
  createLocalStorageSyncCheckpointStore,
  type CutoverSyncCheckpointStore,
  type CutoverSyncClient,
} from "./sync";
import { createCutoverTransport, type CutoverTransport } from "./transport";
import type { CutoverConfig, CutoverLogger, CutoverSpec } from "./types";

/**
 * Phase 8.1 WP-5 workspace-scoped transport context.
 *
 * A context binds one workspace id to one client, id map, journal, checkpoint,
 * and sync client. Every store key includes the workspace id, so switching the
 * active workspace cannot read or write another workspace's identities,
 * recovery journal, or sync position. The registry only returns contexts for
 * explicitly allowed workspaces and rejects a factory that returns the wrong
 * id.
 */
export interface CutoverWorkspaceContextOptions {
  workspaceId: string;
  baseUrl: string;
  read: (workspaceId: string) => ResearchDatabase;
  write: (database: ResearchDatabase, workspaceId: string) => void;
  /** Inject a client (tests) or build one per workspace. */
  client?: CutoverClient;
  clientFactory?: (workspaceId: string) => CutoverClient;
  clientOptions?: Omit<CutoverClientOptions, "baseUrl" | "workspaceId">;
  specs?: readonly CutoverSpec[];
  storage?: Storage;
  storageScope?: string;
  logger?: CutoverLogger;
  wait?: () => Promise<void>;
  now?: () => Date;
  idMapStore?: CutoverIdMapStore;
  journalStore?: CutoverJournalStore;
  checkpointStore?: CutoverSyncCheckpointStore;
}

export interface CutoverWorkspaceContext {
  readonly workspaceId: string;
  readonly config: CutoverConfig;
  readonly client: CutoverClient;
  readonly transport: CutoverTransport;
  readonly sync: CutoverSyncClient;
  readonly idMapStore: CutoverIdMapStore;
  readonly journalStore: CutoverJournalStore;
  readonly checkpointStore: CutoverSyncCheckpointStore;
}

export const DEFAULT_CUTOVER_CLIENT_OPTIONS: Omit<
  CutoverClientOptions,
  "baseUrl" | "workspaceId"
> = {
  timeoutMs: 15_000,
  retry: { maxAttempts: 3, baseDelayMs: 250, maxDelayMs: 2_000 },
  circuit: { failureThreshold: 5, cooldownMs: 10_000 },
};

function normalizeWorkspaceId(workspaceId: string): string {
  const trimmed = workspaceId.trim();
  if (!trimmed) {
    throw new Error("A cutover workspace context requires a workspace id.");
  }
  return trimmed;
}

export function createCutoverWorkspaceContext(
  options: CutoverWorkspaceContextOptions,
): CutoverWorkspaceContext {
  const workspaceId = normalizeWorkspaceId(options.workspaceId);
  const baseUrl = options.baseUrl.trim().replace(/\/+$/, "");
  if (!baseUrl) {
    throw new Error("A cutover workspace context requires a base URL.");
  }
  const config: CutoverConfig = {
    enabled: true,
    baseUrl,
    workspaceId,
    reason: "workspace-scoped cutover context",
  };
  const client =
    options.client ??
    options.clientFactory?.(workspaceId) ??
    createCutoverClient({
      ...DEFAULT_CUTOVER_CLIENT_OPTIONS,
      ...options.clientOptions,
      baseUrl,
      workspaceId,
    });

  const idMapStore =
    options.idMapStore ??
    createLocalStorageIdMapStore(workspaceId, options.storage, options.storageScope);
  const journalStore =
    options.journalStore ??
    createLocalStorageJournalStore(workspaceId, options.storage, options.storageScope);
  const checkpointStore =
    options.checkpointStore ??
    createLocalStorageSyncCheckpointStore(
      workspaceId,
      options.storage,
      options.now,
    );

  const transport = createCutoverTransport({
    config,
    client,
    read: () => options.read(workspaceId),
    write: (database) => options.write(database, workspaceId),
    specs: options.specs,
    idMapStore,
    hasSyncCheckpoint: () => checkpointStore.load() !== null,
    journalStore,
    logger: options.logger,
    wait: options.wait,
    now: options.now,
  });

  const sync = createCutoverSyncClient({
    workspaceId,
    source: client,
    read: () => options.read(workspaceId),
    write: (database) => options.write(database, workspaceId),
    idMapStore,
    checkpointStore,
    specs: options.specs,
  });

  return {
    workspaceId,
    config,
    client,
    transport,
    sync,
    idMapStore,
    journalStore,
    checkpointStore,
  };
}

export interface CutoverWorkspaceRegistry {
  /** Return the cached context, creating it once if the workspace is allowed. */
  get(workspaceId: string): CutoverWorkspaceContext | null;
  /** Switch the active workspace. Unknown workspaces are rejected. */
  activate(workspaceId: string): CutoverWorkspaceContext;
  active(): CutoverWorkspaceContext | null;
  activeWorkspaceId(): string | null;
  /** Drop cached contexts without deleting any workspace storage. */
  clear(): void;
}

/**
 * Build a registry around a context factory. The factory is called at most once
 * per allowed workspace; a context that reports a different workspace id is a
 * programming error and is rejected before it can become active.
 */
export function createCutoverWorkspaceRegistry(
  create: (workspaceId: string) => CutoverWorkspaceContext | null,
  allowedWorkspaces?: readonly string[],
): CutoverWorkspaceRegistry {
  const allowed = allowedWorkspaces
    ? new Set(allowedWorkspaces.map(normalizeWorkspaceId))
    : null;
  const contexts = new Map<string, CutoverWorkspaceContext>();
  let activeId: string | null = null;

  function get(workspaceId: string): CutoverWorkspaceContext | null {
    const id = normalizeWorkspaceId(workspaceId);
    if (allowed && !allowed.has(id)) return null;
    const cached = contexts.get(id);
    if (cached) return cached;
    const created = create(id);
    if (!created) return null;
    if (created.workspaceId !== id) {
      throw new Error(
        `The context factory returned workspace "${created.workspaceId}" for "${id}".`,
      );
    }
    contexts.set(id, created);
    return created;
  }

  return {
    get,
    activate(workspaceId) {
      const id = normalizeWorkspaceId(workspaceId);
      if (allowed && !allowed.has(id)) {
        throw new Error(`Workspace "${id}" is not allowed in this cutover context.`);
      }
      const context = get(id);
      if (!context) {
        throw new Error(`No cutover context is available for workspace "${id}".`);
      }
      activeId = id;
      return context;
    },
    active: () => (activeId ? (contexts.get(activeId) ?? null) : null),
    activeWorkspaceId: () => activeId,
    clear: () => {
      contexts.clear();
      activeId = null;
    },
  };
}

/** Narrow a context to the generic transport boundary. */
export function contextTransport(
  context: CutoverWorkspaceContext,
): WorkspaceTransport {
  return context.transport;
}
