import {
  canonicalizeRecord,
  collectFieldDifferences,
  parseDateLike,
  recordsEquivalent,
} from "./canonical";
import type {
  ShadowCollectionReport,
  ShadowFieldDifference,
  ShadowJson,
  ShadowReadPath,
  ShadowRow,
} from "./types";

interface Entry {
  index: number;
  record: Record<string, ShadowJson>;
  raw: ShadowRow;
}

/** Human-readable key used in mismatch reports. */
export function recordKey(path: ShadowReadPath, row: ShadowRow): string {
  return path.naturalKeys
    .map((key) => row[key])
    .filter((value) => value !== null && value !== undefined && value !== "")
    .map((value) => keyPart(value))
    .join(" | ");
}

/**
 * Natural-key parts normalize timestamps to their epoch so a server value with
 * microsecond precision (`...990000Z`) matches the local millisecond value
 * (`...990Z`). Date-only columns keep their calendar day.
 */
function keyPart(value: unknown): string {
  if (typeof value === "string") {
    const parsed = parseDateLike(value);
    if (parsed) {
      return parsed.hasTime && parsed.epoch !== null ? String(parsed.epoch) : parsed.date;
    }
  }
  return String(value);
}

function toEntries(rows: readonly ShadowRow[]): Entry[] {
  return rows.map((raw, index) => ({ index, raw, record: canonicalizeRecord(raw) }));
}

function excludedIds(ids: readonly string[] | undefined): Set<string> {
  return new Set((ids ?? []).map((id) => String(id)));
}

/**
 * Compare one collection. Identity/remapped fields are removed first, whole
 * records are paired (exact content, then natural key), and each pair is
 * diffed field by field. Unpaired rows are reported as missing/extra.
 */
export function compareCollection(
  path: ShadowReadPath,
  localRows: readonly ShadowRow[],
  serverRows: readonly ShadowRow[],
  options: { knownExcluded?: readonly string[] } = {},
): ShadowCollectionReport {
  const excluded = excludedIds(options.knownExcluded);
  const includedLocal = localRows.filter(
    (row) => row.id === undefined || !excluded.has(String(row.id)),
  );
  const knownExcludedCount = localRows.length - includedLocal.length;

  const local = toEntries(includedLocal);
  const server = toEntries(serverRows);

  const matchedLocal = new Set<number>();
  const matchedServer = new Set<number>();
  const pairs: Array<[Entry, Entry]> = [];

  for (const entry of local) {
    const match = server.find(
      (candidate) =>
        !matchedServer.has(candidate.index) &&
        recordsEquivalent(entry.record, candidate.record),
    );
    if (match) {
      pairs.push([entry, match]);
      matchedLocal.add(entry.index);
      matchedServer.add(match.index);
    }
  }

  const missingOnServer: string[] = [];
  for (const entry of local) {
    if (matchedLocal.has(entry.index)) continue;
    const key = recordKey(path, entry.raw);
    const match = server.find(
      (candidate) =>
        !matchedServer.has(candidate.index) &&
        key !== "" &&
        recordKey(path, candidate.raw) === key,
    );
    if (match) {
      pairs.push([entry, match]);
      matchedLocal.add(entry.index);
      matchedServer.add(match.index);
    } else {
      missingOnServer.push(key || `#${entry.index}`);
    }
  }

  const extraOnServer = server
    .filter((entry) => !matchedServer.has(entry.index))
    .map((entry) => recordKey(path, entry.raw) || `#${entry.index}`);

  const fieldDifferences: ShadowFieldDifference[] = [];
  for (const [localEntry, serverEntry] of pairs) {
    fieldDifferences.push(
      ...collectFieldDifferences(
        localEntry.record,
        serverEntry.record,
        recordKey(path, serverEntry.raw) || recordKey(path, localEntry.raw),
      ),
    );
  }

  missingOnServer.sort();
  extraOnServer.sort();

  const differences =
    missingOnServer.length + extraOnServer.length + fieldDifferences.length;

  return {
    collection: path.collection,
    path: path.path,
    status: differences === 0 ? "ok" : "mismatch",
    localCount: localRows.length,
    serverCount: serverRows.length,
    comparedCount: pairs.length,
    knownExcludedCount,
    missingOnServer,
    extraOnServer,
    fieldDifferences,
    differences,
    requests: 0,
    durationMs: 0,
  };
}
