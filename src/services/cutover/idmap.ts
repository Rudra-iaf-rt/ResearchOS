import type { ResearchDatabase } from "@/types";
import { canonicalizeRecord, recordsEquivalent } from "@/services/shadow/canonical";
import { recordKey } from "@/services/shadow/compare";
import type { ShadowReadPath } from "@/services/shadow/types";
import type { CutoverClient } from "./client";
import type { CutoverIdMap, CutoverIdMapEntry, CutoverSpec, ServerRow } from "./types";

export interface CutoverIdMapStore {
  load(): CutoverIdMap;
  save(map: CutoverIdMap): void;
}

export function createMemoryIdMapStore(initial: CutoverIdMap = {}): CutoverIdMapStore {
  let current: CutoverIdMap = structuredClone(initial);
  return {
    load: () => structuredClone(current),
    save: (map) => {
      current = structuredClone(map);
    },
  };
}

export const CUTOVER_ID_MAP_KEY_PREFIX = "researchos.cutover.idmap.v1";

function isEntry(value: unknown): value is CutoverIdMapEntry {
  return (
    Boolean(value) &&
    typeof value === "object" &&
    typeof (value as CutoverIdMapEntry).serverId === "string" &&
    typeof (value as CutoverIdMapEntry).version === "number"
  );
}

function isIdMap(value: unknown): value is CutoverIdMap {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  return Object.values(value as Record<string, unknown>).every(
    (collection) =>
      Boolean(collection) &&
      typeof collection === "object" &&
      !Array.isArray(collection) &&
      Object.values(collection as Record<string, unknown>).every(isEntry),
  );
}

function storageOrNull(storage?: Storage): Storage | null {
  if (storage) return storage;
  if (typeof window !== "undefined" && window.localStorage) return window.localStorage;
  return null;
}

/**
 * Persist the id map next to the local database.
 *
 * The key is scoped by workspace so flipping between workspaces never reuses
 * another workspace's server identities.
 */
export function createLocalStorageIdMapStore(
  workspaceId: string,
  storage?: Storage,
  storageScope = workspaceId,
): CutoverIdMapStore {
  const key = `${CUTOVER_ID_MAP_KEY_PREFIX}:${storageScope}`;
  return {
    load: () => {
      const target = storageOrNull(storage);
      if (!target) return {};
      try {
        const raw = target.getItem(key);
        if (!raw) return {};
        const parsed: unknown = JSON.parse(raw);
        return isIdMap(parsed) ? parsed : {};
      } catch {
        return {};
      }
    },
    save: (map) => {
      const target = storageOrNull(storage);
      if (!target) return;
      try {
        target.setItem(key, JSON.stringify(map));
      } catch {
        // A full or blocked localStorage must not fail a completed server write.
      }
    },
  };
}

function shadowPathForSpec(spec: CutoverSpec): ShadowReadPath {
  return {
    collection: spec.collection,
    path: spec.path,
    naturalKeys: spec.naturalKeys,
    description: spec.collection,
  };
}

function localKey(spec: CutoverSpec, row: Record<string, unknown>): string {
  if (spec.collection === "notebookEntries") {
    return `${String(row.notebookId)}::${String(row.title)}`;
  }
  return recordKey(shadowPathForSpec(spec), row);
}

function serverKey(
  spec: CutoverSpec,
  row: ServerRow,
  notebookReverse: ReadonlyMap<string, string>,
): string | null {
  if (spec.collection === "notebookEntries") {
    const localNotebook = notebookReverse.get(String(row.notebookId));
    if (!localNotebook) return null;
    return `${localNotebook}::${String(row.title)}`;
  }
  return recordKey(shadowPathForSpec(spec), row);
}

function sameContent(
  local: Record<string, unknown>,
  server: ServerRow,
): boolean {
  return recordsEquivalent(canonicalizeRecord(local), canonicalizeRecord(server));
}

function usableServerRows(spec: CutoverSpec, rows: ServerRow[]): ServerRow[] {
  if (spec.collection !== "templates") return rows;
  return rows.filter((row) => row.system !== true && Boolean(row.workspaceId));
}

export interface ReconcileResult {
  map: CutoverIdMap;
  /** Local ids that share a natural key with multiple server rows. */
  ambiguous: Array<{ collection: string; localId: string; key: string }>;
}

/**
 * Pair every local row with its server row by natural key, falling back to
 * canonical content when a key is not unique. Unpaired rows stay unmapped; a
 * write that needs them fails before any request is sent.
 */
export async function reconcileIdMap(
  db: ResearchDatabase,
  client: CutoverClient,
  specs: readonly CutoverSpec[],
): Promise<ReconcileResult> {
  const ordered = [...specs].filter((spec) => spec.writable).sort(
    (left, right) => left.order - right.order,
  );
  const map: CutoverIdMap = {};
  const ambiguous: ReconcileResult["ambiguous"] = [];
  const notebookReverse = new Map<string, string>();

  for (const spec of ordered) {
    const serverRows = usableServerRows(spec, await client.list(spec.path));
    const localRows = spec.records(db);
    const used = new Set<string>();
    const groups = new Map<string, ServerRow[]>();
    for (const row of serverRows) {
      const key = serverKey(spec, row, notebookReverse);
      if (key === null) continue;
      const group = groups.get(key) ?? [];
      group.push(row);
      groups.set(key, group);
    }

    const collectionMap: Record<string, CutoverIdMapEntry> = {};
    for (const local of localRows) {
      const localId = typeof local.id === "string" ? local.id : "";
      if (!localId) continue;
      const key = localKey(spec, local);
      const candidates = (groups.get(key) ?? []).filter(
        (row) => typeof row.id === "string" && !used.has(row.id as string),
      );
      let match: ServerRow | undefined;
      if (candidates.length === 1) {
        match = candidates[0];
      } else if (candidates.length > 1) {
        const equivalent = candidates.filter((row) => sameContent(local, row));
        if (equivalent.length === 1) match = equivalent[0];
      }
      if (!match || typeof match.id !== "string") {
        if (candidates.length > 1) {
          ambiguous.push({ collection: spec.collection, localId, key });
        }
        continue;
      }
      used.add(match.id);
      collectionMap[localId] = {
        serverId: match.id,
        version: typeof match.version === "number" ? match.version : 1,
      };
    }
    map[spec.collection] = collectionMap;

    if (spec.collection === "notebooks") {
      for (const [localId, entry] of Object.entries(collectionMap)) {
        notebookReverse.set(entry.serverId, localId);
      }
    }
  }

  return { map, ambiguous };
}
