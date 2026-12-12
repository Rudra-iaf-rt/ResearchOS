/**
 * WP-11 dual-run shadow contract.
 *
 * The local database stays authoritative. A shadow read is a *read-only*
 * comparison: the client fetches the same collection from `/api/v1`, removes
 * server-owned identity/audit fields, and reports any unexplained difference.
 * Nothing in this module can write to the server.
 */

import type { ResearchDatabase } from "@/types";

export type ShadowJson =
  | null
  | boolean
  | number
  | string
  | ShadowJson[]
  | { [key: string]: ShadowJson };

export type ShadowRow = Record<string, unknown>;

/** One local collection paired with its v1 list endpoint. */
export interface ShadowReadPath {
  /** Local database key, also the stable name used in reports. */
  readonly collection: string;
  /** Path segment under `/workspaces/{workspaceId}`. */
  readonly path: string;
  /** Fields that make a human-readable record key. */
  readonly naturalKeys: readonly string[];
  /** Short explanation used in the report. */
  readonly description: string;
}

export interface ShadowListPage<T = ShadowRow> {
  items: T[];
  page: number;
  pageSize: number;
  totalItems: number;
  totalPages: number;
  hasNextPage: boolean;
  hasPreviousPage: boolean;
}

export interface ShadowRequestRecord {
  method: "GET";
  path: string;
  status: number;
  durationMs: number;
}

export interface ShadowRequestStats {
  /** Every HTTP request issued by the shadow client. */
  requests: number;
  /** Structurally always zero: the client exposes no write method. */
  writeRequests: number;
  totalDurationMs: number;
  byMethod: Record<string, number>;
}

export interface ShadowReadClient {
  readonly kind: "shadow-http";
  list(path: ShadowReadPath, options?: { pageSize?: number }): Promise<ShadowListPage>;
  stats(): ShadowRequestStats;
}

export interface ShadowFieldDifference {
  recordKey: string;
  path: string;
  local: ShadowJson;
  server: ShadowJson;
}

export interface ShadowCollectionReport {
  collection: string;
  path: string;
  status: "ok" | "mismatch" | "error";
  localCount: number;
  serverCount: number;
  comparedCount: number;
  knownExcludedCount: number;
  missingOnServer: string[];
  extraOnServer: string[];
  fieldDifferences: ShadowFieldDifference[];
  /** missing + extra + field differences. */
  differences: number;
  requests: number;
  durationMs: number;
  error?: string;
}

export interface ShadowWindow {
  startedAt: string;
  endedAt: string;
  durationMs: number;
  budgetMs: number;
  withinBudget: boolean;
  iterations: number;
}

export interface ShadowSummary {
  collections: number;
  localRecords: number;
  serverRecords: number;
  comparedRecords: number;
  knownExcluded: number;
  differences: number;
  errors: number;
  requests: number;
  writeRequests: number;
}

export interface ShadowReport {
  kind: "researchos.shadow_diff_report";
  version: 1;
  generatedAt: string;
  workspaceId: string;
  window: ShadowWindow;
  summary: ShadowSummary;
  collections: ShadowCollectionReport[];
  passed: boolean;
}

export interface ShadowLogger {
  warn(event: string, detail: Record<string, unknown>): void;
  info?(event: string, detail: Record<string, unknown>): void;
}

export interface ShadowRunOptions {
  /** Read the authoritative local snapshot. In the app this is `transport.read`. */
  readLocal: <T>(selector: (database: ResearchDatabase) => T) => Promise<T>;
  client: ShadowReadClient;
  workspaceId: string;
  paths?: readonly ShadowReadPath[];
  /** Local ids the ETL reported as deliberately quarantined (warnings). */
  knownExcluded?: Readonly<Record<string, readonly string[]>>;
  budgetMs?: number;
  iterations?: number;
  logger?: ShadowLogger;
  now?: () => Date;
  monotonicNow?: () => number;
}

export interface ShadowRuntimeConfig {
  enabled: boolean;
  baseUrl: string | null;
  workspaceId: string | null;
  budgetMs: number;
  iterations: number;
}
