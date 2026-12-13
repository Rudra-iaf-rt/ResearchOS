/**
 * WP-12 cutover contract.
 *
 * The local database stays the read source and the durable mirror. When the
 * cutover flag is on, a mutation is computed locally, diffed against the
 * previous document, and pushed to the server as one atomic batch (Phase 8.1
 * WP-1) before the mirror is committed. A durable journal makes an interrupted
 * batch replayable or finishable after a restart. A failed server write leaves
 * the mirror untouched, so flipping the flag back to local mode always restores
 * a complete local database.
 *
 * The module is inert by default: `readCutoverConfig` returns `enabled: false`
 * unless a flag, a base URL, and a workspace id are all present.
 */

import type { ResearchDatabase } from "@/types";

export type CutoverJson =
  | null
  | boolean
  | number
  | string
  | CutoverJson[]
  | { [key: string]: CutoverJson };

/** One row as returned by a v1 list/create/update response. */
export type ServerRow = Record<string, unknown>;

export interface CutoverIdMapEntry {
  serverId: string;
  version: number;
}

/**
 * `collection -> localId -> server identity`.
 *
 * Collections use the local database key (`experimentRuns`, `researchLog`,
 * plus the synthetic `notebookEntries` stream flattened from `notebooks`).
 */
export type CutoverIdMap = Record<string, Record<string, CutoverIdMapEntry>>;

export interface CutoverConfig {
  enabled: boolean;
  baseUrl: string | null;
  workspaceId: string | null;
  /** Why the transport resolved to this mode, shown in logs and the runbook. */
  reason: string;
}

/**
 * One local collection and its v1 endpoint.
 *
 * `records` abstracts collections stored inside another document (notebook
 * entries) so the diff and the transport can treat every stream uniformly.
 */
export interface CutoverSpec {
  /** Local stream name used in the id map and reports. */
  readonly collection: string;
  /** Path segment under `/workspaces/{workspaceId}`. */
  readonly path: string;
  /** Fields accepted by both the create and update DTOs (camelCase). */
  readonly fields: readonly string[];
  /** Fields accepted only by the create DTO. */
  readonly createOnlyFields?: readonly string[];
  /** Fields the server types as `date`; values are truncated to `YYYY-MM-DD`. */
  readonly dateFields?: readonly string[];
  /** Local foreign-key field -> referenced collection stream. */
  readonly references?: Readonly<Record<string, string>>;
  /** Create order; lower values are created first and deleted last. */
  readonly order: number;
  /** False for collections the server derives (trash) or does not own. */
  readonly writable: boolean;
  /** Natural fields used to pair a local row with a server row. */
  readonly naturalKeys: readonly string[];
  /** Extract the stream from a document. */
  readonly records: (db: ResearchDatabase) => readonly Record<string, unknown>[];
}

export type CutoverChangeKind = "create" | "update" | "delete";

/** One operation inside an atomic batch request (server wire shape). */
export interface CutoverBatchOperation {
  op: CutoverChangeKind;
  /** Server path segment, e.g. `projects` or `notebook-entries`. */
  collection: string;
  /** Required for update and delete. */
  id?: string;
  /** Unique within the batch; creates can be referenced with `{ "$ref": ref }`. */
  clientRef?: string;
  data?: Record<string, unknown>;
  /** Current version for update/delete, formatted as a quoted integer. */
  ifMatch?: string;
}

export interface CutoverBatchResultItem {
  index: number;
  op: CutoverChangeKind;
  collection: string;
  id: string;
  version: number;
  clientRef?: string | null;
}

export interface CutoverBatchResponse {
  results: CutoverBatchResultItem[];
}

/** One server-side change returned by the cursor sync feed (Phase 8.1 WP-5). */
export interface CutoverSyncChange {
  /** v1 resource path, e.g. `projects` or `notebook-entries`. */
  collection: string;
  /** Server identity; the client maps it to a local id where possible. */
  id: string;
  operation: "upsert" | "delete";
  version: number;
  /** Current authoritative row for an upsert; absent for a delete. */
  record?: ServerRow;
}

export interface CutoverSyncPage {
  changes: CutoverSyncChange[];
  /** Opaque cursor to send with the next pull. Persist only after applying. */
  cursor: string;
  hasMore: boolean;
}

export interface CutoverSyncSnapshot {
  /** v1 resource path -> live rows captured at the cursor. */
  collections: Record<string, ServerRow[]>;
  /** Capture position; later writes replay through the normal change feed. */
  cursor: string;
}


export interface CutoverChange {
  collection: string;
  path: string;
  kind: CutoverChangeKind;
  localId: string;
  /** Record before the mutation (absent for create). */
  before?: Record<string, unknown>;
  /** Record after the mutation (absent for delete). */
  after?: Record<string, unknown>;
}

export interface CutoverWriteStats {
  /** Every HTTP request issued by the cutover client. */
  requests: number;
  /** POST + PATCH + DELETE requests. */
  writes: number;
  creates: number;
  updates: number;
  deletes: number;
  /** Server 409 responses. */
  conflicts: number;
  errors: number;
  /** Safe retries performed with the same request and idempotency key. */
  retries: number;
  /** Records whose changed fields did not map to a server field. */
  skipped: number;
  totalDurationMs: number;
}

export interface CutoverLogger {
  warn(event: string, detail: Record<string, unknown>): void;
  info?(event: string, detail: Record<string, unknown>): void;
}

export interface CutoverRunReport {
  kind: "researchos.cutover_run_report";
  version: 1;
  generatedAt: string;
  mode: "server";
  baseUrl: string;
  workspaceId: string;
  changes: number;
  stats: CutoverWriteStats;
  committed: boolean;
  error?: string;
}
