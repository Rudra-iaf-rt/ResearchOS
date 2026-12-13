import { CUTOVER_SPECS, LOCAL_ONLY_COLLECTIONS } from "./scope";

/**
 * Phase 8.1 WP-5 collection coverage matrix.
 *
 * Every key in ``ResearchDatabase`` is classified exactly once. The cutover is
 * deliberately partial: 20 writable streams are written through and synced, the
 * server-owned Trash mirror is read-only, and everything else remains local.
 * No UI or report may describe the cutover as "full server authority".
 */
export type CollectionDisposition = "writable" | "read-only" | "local-only";
export type CollectionStorage = "array" | "embedded" | "document";

export interface CollectionCoverageEntry {
  /** Local stream name, including the synthetic ``notebookEntries`` stream. */
  readonly collection: string;
  /** Name of the v1 route when the collection is covered. */
  readonly path?: string;
  readonly disposition: CollectionDisposition;
  readonly storage: CollectionStorage;
  readonly reason: string;
}

/** Singleton documents that are not collections and never sync. */
export const LOCAL_ONLY_DOCUMENTS = [
  "version",
  "user",
  "workspace",
  "preferences",
] as const;

/** Locally derived projections that are recomputed from the local mirror. */
export const DERIVED_COLLECTIONS = ["analytics"] as const;

/** Collections stored inside another document. */
export const EMBEDDED_COLLECTIONS = ["notebookEntries"] as const;

const LOCAL_ONLY_REASONS: Record<string, string> = {
  versions: "Artifact history is client-only; no /versions route is cut over.",
  citations:
    "Citation links remain client-only; the dedicated citation cutover is deferred.",
  shares: "Collaboration remains client-only; share routes are not cut over.",
  shareLinks: "Collaboration remains client-only; share links are not cut over.",
  shareInvitations:
    "Collaboration remains client-only; share invitations are not cut over.",
  reviews: "Collaboration remains client-only; reviews are not cut over.",
  comments: "Collaboration remains client-only; comments are not cut over.",
  members: "Workspace membership is managed outside the cutover rehearsal.",
  memberInvitations:
    "Member invitations are managed outside the cutover rehearsal.",
  integrations:
    "Provider integrations are deferred; connection records stay local.",
  apiKeys: "Demo API keys are local-only and are never mirrored.",
  webhooks: "Webhook configuration is local-only.",
  importJobs: "Import jobs are local-only; execution cutover is deferred.",
  integrationSyncJobs:
    "Integration sync jobs are local-only; execution cutover is deferred.",
  integrationExternalRecords:
    "Provider-native records are local-only; integration cutover is deferred.",
  exportJobs: "Export jobs are local-only; execution cutover is deferred.",
  backupManifests:
    "Backup manifests are local-only; backup execution cutover is deferred.",
  webhookDeliveries:
    "Webhook delivery history is local-only; delivery cutover is deferred.",
  analytics:
    "Analytics is a local projection recomputed from the mirror; it is never synced.",
};

function localOnlyReason(collection: string): string {
  return (
    LOCAL_ONLY_REASONS[collection] ??
    "This collection is explicitly deferred and remains local-only."
  );
}

function buildCoverage(): readonly CollectionCoverageEntry[] {
  const entries: CollectionCoverageEntry[] = [];
  for (const spec of CUTOVER_SPECS) {
    entries.push({
      collection: spec.collection,
      path: spec.path,
      disposition: spec.writable ? "writable" : "read-only",
      storage:
        spec.collection === "notebookEntries" ? "embedded" : "array",
      reason: spec.writable
        ? "Writable cutover stream: local writes are pushed through the atomic batch transport."
        : "The server derives Trash rows from soft deletes; only the read stream is mirrored.",
    });
  }
  for (const collection of LOCAL_ONLY_COLLECTIONS) {
    entries.push({
      collection,
      disposition: "local-only",
      storage: "array",
      reason: localOnlyReason(collection),
    });
  }
  for (const collection of DERIVED_COLLECTIONS) {
    entries.push({
      collection,
      disposition: "local-only",
      storage: "array",
      reason: localOnlyReason(collection),
    });
  }
  for (const collection of LOCAL_ONLY_DOCUMENTS) {
    entries.push({
      collection,
      disposition: "local-only",
      storage: "document",
      reason:
        "Workspace, profile, and preference documents are not a synced collection.",
    });
  }
  return entries;
}

export const COLLECTION_COVERAGE: readonly CollectionCoverageEntry[] =
  buildCoverage();

const COVERAGE_BY_COLLECTION = new Map(
  COLLECTION_COVERAGE.map((entry) => [entry.collection, entry]),
);

export function coverageFor(
  collection: string,
): CollectionCoverageEntry | undefined {
  return COVERAGE_BY_COLLECTION.get(collection);
}

export interface CoverageSummary {
  authority: "partial";
  writable: number;
  readOnly: number;
  localOnly: number;
  total: number;
  writableCollections: readonly string[];
  readOnlyCollections: readonly string[];
  localOnlyCollections: readonly string[];
}

export function coverageSummary(): CoverageSummary {
  const writable = COLLECTION_COVERAGE.filter(
    (entry) => entry.disposition === "writable",
  );
  const readOnly = COLLECTION_COVERAGE.filter(
    (entry) => entry.disposition === "read-only",
  );
  const localOnly = COLLECTION_COVERAGE.filter(
    (entry) => entry.disposition === "local-only",
  );
  return {
    authority: "partial",
    writable: writable.length,
    readOnly: readOnly.length,
    localOnly: localOnly.length,
    total: COLLECTION_COVERAGE.length,
    writableCollections: writable.map((entry) => entry.collection),
    readOnlyCollections: readOnly.map((entry) => entry.collection),
    localOnlyCollections: localOnly.map((entry) => entry.collection),
  };
}

/**
 * Fail loudly when a database key is unclassified, duplicated, or unknown.
 * The coverage test passes every ``ResearchDatabase`` key plus the synthetic
 * embedded stream; drift between the type and this matrix becomes a test
 * failure instead of an undocumented local collection.
 */
export function assertCoverageComplete(keys: readonly string[]): void {
  const expected = new Set([...keys, ...EMBEDDED_COLLECTIONS]);
  const seen = new Set<string>();
  const duplicates = new Set<string>();
  for (const entry of COLLECTION_COVERAGE) {
    if (seen.has(entry.collection)) duplicates.add(entry.collection);
    seen.add(entry.collection);
  }
  const missing = [...expected].filter((key) => !seen.has(key));
  const unknown = [...seen].filter((key) => !expected.has(key));
  if (duplicates.size > 0 || missing.length > 0 || unknown.length > 0) {
    throw new Error(
      [
        duplicates.size > 0
          ? `duplicate classification: ${[...duplicates].sort().join(", ")}`
          : null,
        missing.length > 0
          ? `unclassified collection: ${missing.sort().join(", ")}`
          : null,
        unknown.length > 0
          ? `unknown collection: ${unknown.sort().join(", ")}`
          : null,
      ]
        .filter(Boolean)
        .join("; "),
    );
  }
}

/** The local stream names that participate in the cursor sync feed. */
export const SYNCED_COLLECTIONS = CUTOVER_SPECS.filter(
  (spec) => spec.writable,
).map((spec) => spec.collection);

/** The v1 paths that participate in the cursor sync feed. */
export const SYNCED_PATHS = CUTOVER_SPECS.filter((spec) => spec.writable).map(
  (spec) => spec.path,
);
