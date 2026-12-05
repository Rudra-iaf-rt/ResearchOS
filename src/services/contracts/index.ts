import type { ResearchDatabase } from "@/types";

/**
 * Versioned transport contract.
 *
 * Feature services depend on this interface instead of the local storage
 * adapter. Phase 7 ships the local adapter; a future `/api/v1` HTTP transport
 * can implement the same methods without touching feature components.
 */
export const API_V1_PREFIX = "/api/v1" as const;

export type TransportKind = "local" | "http";

export interface WorkspaceTransport {
  /** Active adapter implementation. */
  readonly kind: TransportKind;
  /** Contract version used for the future HTTP namespace. */
  readonly apiVersion: "v1";
  read<T>(selector: (db: ResearchDatabase) => T): Promise<T>;
  mutate<T>(updater: (db: ResearchDatabase) => T): Promise<T>;
}

/**
 * Domain-facing error envelope shared by local and future HTTP transports.
 * The human-readable message is safe to show in the UI.
 */
export interface TransportErrorBody {
  code: string;
  message: string;
  issues?: string[];
}

/**
 * Optimistic-concurrency contract for Phase 8. The local demo does not expose
 * a mutable `version` column yet; the HTTP adapter will require an `If-Match`
 * header derived from `version` and return 409 CONFLICT on a stale write.
 */
export interface VersionedRecord {
  id: string;
  version: number;
  updatedAt: string;
}

/** Request-scoped idempotency header name for future mutating endpoints. */
export const IDEMPOTENCY_KEY_HEADER = "Idempotency-Key" as const;
export const IF_MATCH_HEADER = "If-Match" as const;

export type {
  ListFilterValue,
  ListQuery,
  ListQueryOptions,
  NormalizedListQuery,
  PaginatedResponse,
  SortOrder,
} from "./list-query";
export {
  DEFAULT_PAGE_SIZE,
  MAX_PAGE_SIZE,
  filterAndSort,
  normalizeListQuery,
  paginate,
} from "./list-query";
