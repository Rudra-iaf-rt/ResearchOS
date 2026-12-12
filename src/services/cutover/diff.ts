import type { ResearchDatabase } from "@/types";
import type { CutoverChange, CutoverSpec } from "./types";

export interface CutoverRestore {
  collection: string;
  localId: string;
}

export interface CutoverPlan {
  /** Ordered for execution: creates, then updates, then deletes. */
  changes: CutoverChange[];
  /** Local records whose soft delete was reversed; the server has no undelete. */
  restores: CutoverRestore[];
}

/** Stable serialization so object key order never looks like a change. */
export function stableStringify(value: unknown): string {
  if (value === undefined) return "undefined";
  if (value === null || typeof value !== "object") return JSON.stringify(value) ?? "undefined";
  if (Array.isArray(value)) {
    return `[${value.map((item) => stableStringify(item)).join(",")}]`;
  }
  const record = value as Record<string, unknown>;
  const keys = Object.keys(record).sort();
  return `{${keys
    .map((key) => `${JSON.stringify(key)}:${stableStringify(record[key])}`)
    .join(",")}}`;
}

export function isSoftDeleted(record: Record<string, unknown> | undefined): boolean {
  if (!record) return false;
  return typeof record.deletedAt === "string" && record.deletedAt.length > 0;
}

/** Writable fields whose value differs between the two versions. */
export function changedFields(
  spec: CutoverSpec,
  before: Record<string, unknown>,
  after: Record<string, unknown>,
): string[] {
  const createOnly = new Set(spec.createOnlyFields ?? []);
  return spec.fields.filter(
    (field) =>
      !createOnly.has(field) &&
      stableStringify(before[field]) !== stableStringify(after[field]),
  );
}

function indexById(
  rows: readonly Record<string, unknown>[],
): Map<string, Record<string, unknown>> {
  const index = new Map<string, Record<string, unknown>>();
  for (const row of rows) {
    if (typeof row.id === "string" && row.id !== "") index.set(row.id, row);
  }
  return index;
}

/**
 * Compute the server-bound changes between two document versions.
 *
 * Soft deletes (`deletedAt` set) become `delete`, hard removals become
 * `delete`, new rows become `create`, and rows whose writable content changed
 * become `update`. Reversing a soft delete is reported separately because the
 * server has no undelete endpoint in this work package.
 */
export function planChanges(
  before: ResearchDatabase,
  after: ResearchDatabase,
  specs: readonly CutoverSpec[],
): CutoverPlan {
  const creates: CutoverChange[] = [];
  const updates: CutoverChange[] = [];
  const deletes: CutoverChange[] = [];
  const restores: CutoverRestore[] = [];

  for (const spec of specs) {
    const beforeRows = indexById(spec.records(before));
    const afterRows = indexById(spec.records(after));

    for (const [localId, record] of afterRows) {
      const previous = beforeRows.get(localId);
      if (!previous) {
        creates.push({
          collection: spec.collection,
          path: spec.path,
          kind: "create",
          localId,
          after: record,
        });
        continue;
      }
      const wasDeleted = isSoftDeleted(previous);
      const isDeleted = isSoftDeleted(record);
      if (!wasDeleted && isDeleted) {
        deletes.push({
          collection: spec.collection,
          path: spec.path,
          kind: "delete",
          localId,
          before: previous,
          after: record,
        });
        continue;
      }
      if (wasDeleted && !isDeleted) {
        restores.push({ collection: spec.collection, localId });
        continue;
      }
      if (wasDeleted && isDeleted) continue;
      if (changedFields(spec, previous, record).length > 0) {
        updates.push({
          collection: spec.collection,
          path: spec.path,
          kind: "update",
          localId,
          before: previous,
          after: record,
        });
      }
    }

    for (const [localId, previous] of beforeRows) {
      if (afterRows.has(localId)) continue;
      deletes.push({
        collection: spec.collection,
        path: spec.path,
        kind: "delete",
        localId,
        before: previous,
      });
    }
  }

  const orderOf = (collection: string): number =>
    specs.find((spec) => spec.collection === collection)?.order ?? 0;
  const byOrder = (left: CutoverChange, right: CutoverChange): number =>
    orderOf(left.collection) - orderOf(right.collection);

  creates.sort(byOrder);
  updates.sort(byOrder);
  deletes.sort((left, right) => byOrder(right, left));

  return { changes: [...creates, ...updates, ...deletes], restores };
}
