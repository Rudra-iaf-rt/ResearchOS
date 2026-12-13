/**
 * Durable mutation journal for the cutover transport (Phase 8.1 WP-1).
 *
 * One mutation may touch several server records. Before the batch request is
 * sent, the exact operations, the id-map baseline, and the complete target
 * local database are written to this journal. The journal is the recovery
 * source of truth across a process restart:
 *
 *  - `pending` means the server may or may not have committed. Recovery resends
 *    the same operations with the same Idempotency-Key; the server either
 *    applies them once or replays its stored response.
 *  - `server-committed` means the server confirmed the batch but the local
 *    mirror has not been written yet. Recovery writes the stored snapshot
 *    without contacting the server.
 *
 * A journal write is synchronous and must throw on failure so the transport can
 * abort before any server write. Nothing here mutates the demo database, and
 * the journal key is scoped by workspace.
 */

import {
  PersistenceError,
  SerializationError,
  StorageQuotaError,
  StorageUnavailableError,
} from "@/lib/errors";
import type { ResearchDatabase } from "@/types";
import type {
  CutoverBatchOperation,
  CutoverBatchResultItem,
  CutoverIdMap,
} from "./types";

export const CUTOVER_JOURNAL_KEY_PREFIX = "researchos.cutover.journal.v1";

export type CutoverJournalPhase = "pending" | "server-committed";

export interface CutoverJournalEntry {
  version: 1;
  /** Whole-batch idempotency key; stable across retries and restarts. */
  id: string;
  workspaceId: string;
  createdAt: string;
  phase: CutoverJournalPhase;
  operations: CutoverBatchOperation[];
  /** Baseline id map, merged with the server results on commit. */
  idMap: CutoverIdMap;
  /** Complete local document to install after the server commits. */
  targetDatabase: ResearchDatabase;
  /** Present once the server has confirmed the batch. */
  results?: CutoverBatchResultItem[];
}

export interface CutoverJournalStore {
  load(): CutoverJournalEntry | null;
  /** Must throw when the entry could not be persisted. */
  save(entry: CutoverJournalEntry): void;
  clear(): void;
}

function clone<T>(value: T): T {
  if (typeof structuredClone === "function") return structuredClone(value);
  return JSON.parse(JSON.stringify(value)) as T;
}

export function createMemoryJournalStore(
  initial: CutoverJournalEntry | null = null,
): CutoverJournalStore {
  let current = initial ? clone(initial) : null;
  return {
    load: () => (current ? clone(current) : null),
    save: (entry) => {
      current = clone(entry);
    },
    clear: () => {
      current = null;
    },
  };
}

function isQuotaError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const name = (error as { name?: string }).name;
  const code = (error as { code?: number }).code;
  return (
    name === "QuotaExceededError" ||
    name === "NS_ERROR_DOM_QUOTA_REACHED" ||
    code === 22 ||
    code === 1014
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function isEntry(value: unknown): value is CutoverJournalEntry {
  if (!isRecord(value)) return false;
  if (value.version !== 1) return false;
  if (typeof value.id !== "string" || value.id === "") return false;
  if (typeof value.workspaceId !== "string" || value.workspaceId === "") return false;
  if (typeof value.createdAt !== "string") return false;
  if (value.phase !== "pending" && value.phase !== "server-committed") return false;
  if (!Array.isArray(value.operations) || value.operations.length === 0) return false;
  if (!isRecord(value.targetDatabase)) return false;
  if (!isRecord(value.idMap)) return false;
  return true;
}

/**
 * localStorage-backed journal, scoped to one workspace.
 *
 * `save` verifies the write so a browser that silently drops it cannot make the
 * transport believe recovery is available.
 */
export function createLocalStorageJournalStore(
  workspaceId: string,
  storage?: Storage,
  storageScope = workspaceId,
): CutoverJournalStore {
  const key = `${CUTOVER_JOURNAL_KEY_PREFIX}:${storageScope}`;

  function target(): Storage | null {
    if (storage) return storage;
    if (typeof window !== "undefined" && window.localStorage) return window.localStorage;
    return null;
  }

  return {
    load: () => {
      const store = target();
      if (!store) return null;
      let raw: string | null;
      try {
        raw = store.getItem(key);
      } catch (error) {
        throw new StorageUnavailableError(
          "The cutover journal could not be read. No automatic recovery is possible.",
          { cause: error },
        );
      }
      if (!raw) return null;
      let parsed: unknown;
      try {
        parsed = JSON.parse(raw);
      } catch (error) {
        throw new PersistenceError(
          "The cutover journal is unreadable. No server or local change was applied automatically.",
          { cause: error },
        );
      }
      if (!isEntry(parsed)) {
        throw new PersistenceError(
          "The cutover journal has an unsupported shape. No server or local change was applied automatically.",
        );
      }
      return parsed;
    },
    save: (entry) => {
      const store = target();
      if (!store) {
        throw new StorageUnavailableError(
          "Browser storage is unavailable, so an atomic change cannot be started.",
        );
      }
      let serialized: string;
      try {
        serialized = JSON.stringify(entry);
      } catch (error) {
        throw new SerializationError(
          "The mutation journal could not be serialized. No server write was attempted.",
          { cause: error },
        );
      }
      try {
        store.setItem(key, serialized);
      } catch (error) {
        if (isQuotaError(error)) {
          throw new StorageQuotaError(
            "Browser storage is full. The atomic change was not sent to the server.",
            { cause: error },
          );
        }
        throw new StorageUnavailableError(
          "Browser storage rejected the journal write. The atomic change was not sent to the server.",
          { cause: error },
        );
      }
      let stored: string | null = null;
      try {
        stored = store.getItem(key);
      } catch (error) {
        throw new PersistenceError(
          "The mutation journal write could not be verified. The atomic change was not sent.",
          { cause: error },
        );
      }
      if (stored !== serialized) {
        throw new PersistenceError(
          "The mutation journal write could not be verified. The atomic change was not sent.",
        );
      }
    },
    clear: () => {
      const store = target();
      if (!store) return;
      try {
        store.removeItem(key);
      } catch (error) {
        throw new PersistenceError(
          "The mutation journal could not be cleared after a completed change.",
          { cause: error },
        );
      }
    },
  };
}
