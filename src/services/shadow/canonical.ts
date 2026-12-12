import type { ShadowFieldDifference, ShadowJson, ShadowRow } from "./types";

/**
 * Fields that are server-owned, remapped by the WP-10 ETL, or otherwise not
 * part of the v1 content contract. Any key ending in `Id`/`Ids` is also
 * excluded because the server allocates fresh UUIDs and keeps the legacy id in
 * `id_map`. The ETL already reconciled those aliases; WP-11 compares content.
 */
const IDENTITY_KEYS = new Set([
  "id",
  "workspaceId",
  "legacyId",
  "createdBy",
  "updatedBy",
  "version",
  "deletedAt",
  "deletedBy",
]);

const DATE_ONLY = /^(\d{4}-\d{2}-\d{2})$/;
const DATE_TIME =
  /^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})$/;

export function isIdentityKey(key: string): boolean {
  return IDENTITY_KEYS.has(key) || /Ids?$/.test(key);
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Remove identity/remapped keys recursively and turn `undefined` into `null`.
 * Scalars are left untouched; date equivalence is decided by `valuesEqual` so
 * a server `DATE` column can still match a local ISO timestamp.
 */
export function canonicalizeValue(value: unknown): ShadowJson {
  if (value === undefined || value === null) return null;
  if (Array.isArray(value)) return value.map(canonicalizeValue);
  if (isPlainObject(value)) {
    const result: Record<string, ShadowJson> = {};
    for (const [key, entry] of Object.entries(value)) {
      if (isIdentityKey(key)) continue;
      result[key] = canonicalizeValue(entry);
    }
    return result;
  }
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return value;
  }
  // Dates and other exotic values are compared through their JSON projection.
  return String(value);
}

export function canonicalizeRecord(record: ShadowRow): Record<string, ShadowJson> {
  return canonicalizeValue(record) as Record<string, ShadowJson>;
}

export function stableStringify(value: ShadowJson): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) {
    return `[${value.map(stableStringify).join(",")}]`;
  }
  const keys = Object.keys(value).sort();
  return `{${keys
    .map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`)
    .join(",")}}`;
}

interface DateInfo {
  date: string;
  hasTime: boolean;
  epoch: number | null;
}

export function parseDateLike(value: string): DateInfo | null {
  const dateOnly = DATE_ONLY.exec(value);
  if (dateOnly) {
    return { date: dateOnly[1], hasTime: false, epoch: null };
  }
  const dateTime = DATE_TIME.exec(value);
  if (!dateTime) return null;
  const epoch = Date.parse(value);
  if (Number.isNaN(epoch)) return null;
  return { date: dateTime[1], hasTime: true, epoch };
}

/**
 * Equality used by the shadow comparator.
 *
 * - `null` and `undefined` are both "absent".
 * - A server `DATE` value (`2026-08-19`) equals a local ISO timestamp on the
 *   same calendar day. The WP-10 ETL stores date-typed columns at day
 *   granularity, so comparing the time-of-day would be a false positive.
 * - Object arrays are order-insensitive; scalar arrays keep their order.
 * - Nested objects compare the keys both sides expose. Server-only optional
 *   fields (`url`, `provenance`, ...) do not create a diff.
 */
export function valuesEqual(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  const leftAbsent = left === null || left === undefined;
  const rightAbsent = right === null || right === undefined;
  if (leftAbsent || rightAbsent) return leftAbsent && rightAbsent;

  if (typeof left === "string" && typeof right === "string") {
    const leftDate = parseDateLike(left);
    const rightDate = parseDateLike(right);
    if (leftDate && rightDate) {
      if (!leftDate.hasTime || !rightDate.hasTime) return leftDate.date === rightDate.date;
      return leftDate.epoch === rightDate.epoch;
    }
    return left === right;
  }

  if (Array.isArray(left) && Array.isArray(right)) {
    if (left.length !== right.length) return false;
    if (left.some((entry) => typeof entry === "object" && entry !== null)) {
      const used = new Set<number>();
      for (const entry of left) {
        const index = right.findIndex(
          (candidate, candidateIndex) =>
            !used.has(candidateIndex) && valuesEqual(entry, candidate),
        );
        if (index < 0) return false;
        used.add(index);
      }
      return true;
    }
    return left.every((entry, index) => valuesEqual(entry, right[index]));
  }

  if (isPlainObject(left) && isPlainObject(right)) {
    const shared = Object.keys(left).filter((key) => key in right);
    if (shared.length === 0) {
      return Object.keys(left).length === 0 && Object.keys(right).length === 0;
    }
    return shared.every((key) => valuesEqual(left[key], right[key]));
  }

  return false;
}

/** Stronger equality used to pair whole records before natural-key matching. */
export function recordsEquivalent(
  left: Record<string, ShadowJson>,
  right: Record<string, ShadowJson>,
): boolean {
  const leftKeys = Object.keys(left);
  const rightKeys = Object.keys(right);
  if (leftKeys.length !== rightKeys.length) return false;
  if (leftKeys.some((key) => !(key in right))) return false;
  return leftKeys.every((key) => valuesEqual(left[key], right[key]));
}

/**
 * Collect field-level differences between two canonical records. Only keys
 * present on both sides are compared; `localOnlyKeys`/`serverOnlyKeys` are
 * reported separately as informational metadata by the comparator.
 */
export function collectFieldDifferences(
  local: Record<string, ShadowJson>,
  server: Record<string, ShadowJson>,
  recordKey: string,
): ShadowFieldDifference[] {
  const differences: ShadowFieldDifference[] = [];
  walk(local, server, "");
  return differences;

  function record(path: string, left: unknown, right: unknown) {
    differences.push({ recordKey, path, local: toJson(left), server: toJson(right) });
  }

  function walk(left: unknown, right: unknown, path: string) {
    if (isPlainObject(left) && isPlainObject(right)) {
      for (const key of Object.keys(left)) {
        if (!(key in right)) continue;
        walk(left[key], right[key], path ? `${path}.${key}` : key);
      }
      return;
    }
    if (Array.isArray(left) && Array.isArray(right)) {
      walkArray(left, right, path);
      return;
    }
    if (!valuesEqual(left, right)) record(path, left, right);
  }

  function walkArray(left: unknown[], right: unknown[], path: string) {
    if (left.length !== right.length) {
      record(path, left, right);
      return;
    }
    if (left.some((entry) => typeof entry === "object" && entry !== null)) {
      const used = new Set<number>();
      const unmatchedLeft: Array<{ value: unknown; index: number }> = [];
      left.forEach((value, index) => {
        const match = right.findIndex(
          (candidate, candidateIndex) =>
            !used.has(candidateIndex) && valuesEqual(value, candidate),
        );
        if (match < 0) unmatchedLeft.push({ value, index });
        else used.add(match);
      });
      const unmatchedRight = right
        .map((value, index) => ({ value, index }))
        .filter((entry) => !used.has(entry.index));
      const pairs = Math.min(unmatchedLeft.length, unmatchedRight.length);
      for (let index = 0; index < pairs; index += 1) {
        walk(
          unmatchedLeft[index].value,
          unmatchedRight[index].value,
          `${path}[${unmatchedLeft[index].index}]`,
        );
      }
      return;
    }
    left.forEach((value, index) => walk(value, right[index], `${path}[${index}]`));
  }
}

function toJson(value: unknown): ShadowJson {
  if (value === undefined || value === null) return null;
  if (Array.isArray(value)) return value.map(toJson);
  if (isPlainObject(value)) {
    const result: Record<string, ShadowJson> = {};
    for (const [key, entry] of Object.entries(value)) result[key] = toJson(entry);
    return result;
  }
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return value;
  }
  return String(value);
}
