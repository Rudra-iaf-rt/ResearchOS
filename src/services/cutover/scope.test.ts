import { describe, expect, it } from "vitest";
import {
  CUTOVER_SPECS,
  LOCAL_ONLY_COLLECTIONS,
  WRITABLE_CUTOVER_SPECS,
  cutoverSpecFor,
} from "./scope";

describe("cutover scope matrix", () => {
  it("lists the 20 writable streams plus read-only trash", () => {
    expect(CUTOVER_SPECS).toHaveLength(21);
    expect(WRITABLE_CUTOVER_SPECS).toHaveLength(20);
    expect(CUTOVER_SPECS.filter((spec) => spec.writable)).toHaveLength(20);
    expect(cutoverSpecFor("trash")?.writable).toBe(false);
  });

  it("uses unique collection names and execution orders", () => {
    const collections = CUTOVER_SPECS.map((spec) => spec.collection);
    const orders = CUTOVER_SPECS.map((spec) => spec.order);
    expect(new Set(collections).size).toBe(collections.length);
    expect(new Set(orders).size).toBe(orders.length);
  });

  it("models notebook entries as a synthetic stream", () => {
    const entries = cutoverSpecFor("notebookEntries");
    expect(entries).toBeDefined();
    expect(entries?.path).toBe("notebook-entries");
    expect(entries?.naturalKeys).toEqual(["notebookId", "title"]);
  });

  it("only references collections that are also in the matrix", () => {
    const known = new Set(CUTOVER_SPECS.map((spec) => spec.collection));
    for (const spec of CUTOVER_SPECS) {
      for (const target of Object.values(spec.references ?? {})) {
        expect(known.has(target), `${spec.collection} -> ${target}`).toBe(true);
      }
    }
  });

  it("documents the collections that stay local during the rehearsal", () => {
    expect(LOCAL_ONLY_COLLECTIONS).toContain("versions");
    expect(LOCAL_ONLY_COLLECTIONS).toContain("comments");
    expect(LOCAL_ONLY_COLLECTIONS).toContain("citations");
    for (const collection of LOCAL_ONLY_COLLECTIONS) {
      expect(CUTOVER_SPECS.some((spec) => spec.collection === collection)).toBe(false);
    }
  });
});
