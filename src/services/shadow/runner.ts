import type { ResearchDatabase } from "@/types";
import { compareCollection } from "./compare";
import { SHADOW_READ_PATHS } from "./paths";
import type {
  ShadowCollectionReport,
  ShadowReport,
  ShadowRunOptions,
  ShadowRow,
} from "./types";

export const DEFAULT_SHADOW_BUDGET_MS = 5_000;
export const DEFAULT_SHADOW_ITERATIONS = 1;

function monotonicNow(): number {
  if (typeof performance !== "undefined" && typeof performance.now === "function") {
    return performance.now();
  }
  return Date.now();
}

/** Read a collection out of the authoritative local snapshot. */
export function rowsForCollection(
  database: ResearchDatabase,
  collection: string,
): ShadowRow[] {
  const value = (database as unknown as Record<string, unknown>)[collection];
  return Array.isArray(value) ? (value as ShadowRow[]) : [];
}

function unique(values: readonly string[]): string[] {
  return [...new Set(values)];
}

function differenceIdentity(difference: ShadowCollectionReport["fieldDifferences"][number]): string {
  return [
    difference.recordKey,
    difference.path,
    JSON.stringify(difference.local),
    JSON.stringify(difference.server),
  ].join("\u0000");
}

function mergeReports(
  previous: ShadowCollectionReport,
  next: ShadowCollectionReport,
): ShadowCollectionReport {
  const seen = new Set(previous.fieldDifferences.map(differenceIdentity));
  const fieldDifferences = [...previous.fieldDifferences];
  for (const difference of next.fieldDifferences) {
    const identity = differenceIdentity(difference);
    if (seen.has(identity)) continue;
    seen.add(identity);
    fieldDifferences.push(difference);
  }
  const missingOnServer = unique([...previous.missingOnServer, ...next.missingOnServer]).sort();
  const extraOnServer = unique([...previous.extraOnServer, ...next.extraOnServer]).sort();
  const differences =
    missingOnServer.length + extraOnServer.length + fieldDifferences.length;
  const status =
    previous.status === "error" || next.status === "error"
      ? "error"
      : differences === 0
        ? "ok"
        : "mismatch";
  return {
    collection: previous.collection,
    path: previous.path,
    status,
    localCount: previous.localCount + next.localCount,
    serverCount: previous.serverCount + next.serverCount,
    comparedCount: previous.comparedCount + next.comparedCount,
    knownExcludedCount: previous.knownExcludedCount + next.knownExcludedCount,
    missingOnServer,
    extraOnServer,
    fieldDifferences,
    differences,
    requests: previous.requests + next.requests,
    durationMs: previous.durationMs + next.durationMs,
    error: next.error ?? previous.error,
  };
}

/**
 * Run the dual-run shadow comparison.
 *
 * Local reads happen first and remain authoritative; the server is only read.
 * A server failure becomes an `error` entry in the report and never changes or
 * blocks local data. `iterations` lets an operator keep the shadow open for a
 * short defined window (each pass re-reads local and the server).
 */
export async function runShadowComparison(
  options: ShadowRunOptions,
): Promise<ShadowReport> {
  const paths = options.paths ?? SHADOW_READ_PATHS;
  const iterations = Math.max(
    1,
    Math.floor(options.iterations ?? DEFAULT_SHADOW_ITERATIONS),
  );
  const budgetMs = options.budgetMs ?? DEFAULT_SHADOW_BUDGET_MS;
  const clock = options.now ?? (() => new Date());
  const tick = options.monotonicNow ?? monotonicNow;
  const startedAt = clock();
  const startedTick = tick();
  const aggregate = new Map<string, ShadowCollectionReport>();

  for (let pass = 0; pass < iterations; pass += 1) {
    const database = await options.readLocal((current) => current);
    for (const path of paths) {
      const statsBefore = options.client.stats();
      const pathTick = tick();
      const localRows = rowsForCollection(database, path.collection);
      let report: ShadowCollectionReport;

      try {
        const page = await options.client.list(path);
        report = compareCollection(path, localRows, page.items, {
          knownExcluded: options.knownExcluded?.[path.collection],
        });
      } catch (error) {
        report = {
          collection: path.collection,
          path: path.path,
          status: "error",
          localCount: localRows.length,
          serverCount: 0,
          comparedCount: 0,
          knownExcludedCount: 0,
          missingOnServer: [],
          extraOnServer: [],
          fieldDifferences: [],
          differences: 0,
          requests: 0,
          durationMs: 0,
          error: error instanceof Error ? error.message : String(error),
        };
      }

      const statsAfter = options.client.stats();
      report.requests = statsAfter.requests - statsBefore.requests;
      report.durationMs = Math.max(0, tick() - pathTick);

      const previous = aggregate.get(path.collection);
      aggregate.set(
        path.collection,
        previous ? mergeReports(previous, report) : report,
      );

      if (report.status === "mismatch") {
        options.logger?.warn("shadow.read_mismatch", {
          collection: path.collection,
          differences: report.differences,
          missingOnServer: report.missingOnServer.slice(0, 5),
          extraOnServer: report.extraOnServer.slice(0, 5),
          fieldDifferences: report.fieldDifferences.slice(0, 5),
        });
      } else if (report.status === "error") {
        options.logger?.warn("shadow.read_error", {
          collection: path.collection,
          error: report.error,
        });
      }
    }
  }

  const collections = paths
    .map((path) => aggregate.get(path.collection))
    .filter((report): report is ShadowCollectionReport => Boolean(report));
  const endedAt = clock();
  const durationMs = Math.max(0, Math.round(tick() - startedTick));
  const stats = options.client.stats();
  const differences = collections.reduce(
    (total, report) => total + report.differences,
    0,
  );
  const errors = collections.filter((report) => report.status === "error").length;
  const withinBudget = durationMs <= budgetMs;

  return {
    kind: "researchos.shadow_diff_report",
    version: 1,
    generatedAt: endedAt.toISOString(),
    workspaceId: options.workspaceId,
    window: {
      startedAt: startedAt.toISOString(),
      endedAt: endedAt.toISOString(),
      durationMs,
      budgetMs,
      withinBudget,
      iterations,
    },
    summary: {
      collections: collections.length,
      localRecords: collections.reduce((total, report) => total + report.localCount, 0),
      serverRecords: collections.reduce((total, report) => total + report.serverCount, 0),
      comparedRecords: collections.reduce(
        (total, report) => total + report.comparedCount,
        0,
      ),
      knownExcluded: collections.reduce(
        (total, report) => total + report.knownExcludedCount,
        0,
      ),
      differences,
      errors,
      requests: stats.requests,
      writeRequests: stats.writeRequests,
    },
    collections,
    passed:
      differences === 0 &&
      errors === 0 &&
      withinBudget &&
      stats.writeRequests === 0,
  };
}
