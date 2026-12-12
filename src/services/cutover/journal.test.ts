import { describe, expect, it } from "vitest";
import { PersistenceError, StorageQuotaError } from "@/lib/errors";
import { makeDatabase } from "./testing";
import {
  createLocalStorageJournalStore,
  createMemoryJournalStore,
  CUTOVER_JOURNAL_KEY_PREFIX,
  type CutoverJournalEntry,
} from "./journal";

function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => Array.from(data.keys())[index] ?? null,
    removeItem: (key) => {
      data.delete(key);
    },
    setItem: (key, value) => {
      data.set(key, value);
    },
  };
}

function entry(overrides: Partial<CutoverJournalEntry> = {}): CutoverJournalEntry {
  return {
    version: 1,
    id: "ws-test:batch-1",
    workspaceId: "ws-test",
    createdAt: "2026-12-11T00:00:00.000Z",
    phase: "pending",
    operations: [
      { op: "create", collection: "projects", clientRef: "projects:p1", data: { title: "A" } },
    ],
    idMap: {},
    targetDatabase: makeDatabase({ projects: [{ id: "p1", title: "A" }] }),
    ...overrides,
  };
}

describe("cutover mutation journal", () => {
  it("round-trips and clones entries in the memory store", () => {
    const store = createMemoryJournalStore();
    expect(store.load()).toBeNull();

    const saved = entry();
    store.save(saved);
    const loaded = store.load();
    expect(loaded).toMatchObject({ id: saved.id, phase: "pending" });

    // The caller mutating the returned object must not change stored state.
    (loaded as CutoverJournalEntry).phase = "server-committed";
    expect(store.load()?.phase).toBe("pending");

    store.clear();
    expect(store.load()).toBeNull();
  });

  it("round-trips entries and scopes the key by workspace", () => {
    const storage = memoryStorage();
    const first = createLocalStorageJournalStore("ws-a", storage);
    const second = createLocalStorageJournalStore("ws-b", storage);

    first.save(entry());
    expect(first.load()).toMatchObject({ id: "ws-test:batch-1" });
    expect(second.load()).toBeNull();
    expect(
      storage.getItem(`${CUTOVER_JOURNAL_KEY_PREFIX}:ws-a`),
    ).not.toBeNull();

    first.clear();
    expect(first.load()).toBeNull();
  });

  it("reports a quota failure instead of pretending the entry was saved", () => {
    const storage = memoryStorage();
    storage.setItem = () => {
      throw Object.assign(new Error("full"), { name: "QuotaExceededError" });
    };
    const store = createLocalStorageJournalStore("ws-a", storage);

    expect(() => store.save(entry())).toThrow(StorageQuotaError);
  });

  it("reports an unreadable journal instead of silently dropping it", () => {
    const storage = memoryStorage();
    const store = createLocalStorageJournalStore("ws-a", storage);
    storage.setItem(`${CUTOVER_JOURNAL_KEY_PREFIX}:ws-a`, "{not json");

    expect(() => store.load()).toThrow(PersistenceError);
  });

  it("rejects an entry with an unsupported shape", () => {
    const storage = memoryStorage();
    const store = createLocalStorageJournalStore("ws-a", storage);
    storage.setItem(
      `${CUTOVER_JOURNAL_KEY_PREFIX}:ws-a`,
      JSON.stringify({ version: 1, id: "x" }),
    );

    expect(() => store.load()).toThrow(PersistenceError);
  });

  it("detects a storage backend that drops the write", () => {
    const storage = memoryStorage();
    const original = storage.setItem.bind(storage);
    storage.setItem = (key, value) => {
      original(key, value);
      storage.removeItem(key);
    };
    const store = createLocalStorageJournalStore("ws-a", storage);

    expect(() => store.save(entry())).toThrow(PersistenceError);
  });
});
