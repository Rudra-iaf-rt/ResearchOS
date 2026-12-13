import { describe, expect, it } from "vitest";
import {
  COLLECTION_COVERAGE,
  DERIVED_COLLECTIONS,
  EMBEDDED_COLLECTIONS,
  LOCAL_ONLY_DOCUMENTS,
  SYNCED_COLLECTIONS,
  SYNCED_PATHS,
  assertCoverageComplete,
  coverageFor,
  coverageSummary,
} from "./coverage";
import { CUTOVER_SPECS } from "./scope";
import { makeDatabase } from "./testing";

describe("collection coverage matrix (WP-5 A-7/A-8)", () => {
  it("classifies every ResearchDatabase key exactly once", () => {
    const keys = Object.keys(makeDatabase());
    expect(() => assertCoverageComplete(keys)).not.toThrow();
    expect(COLLECTION_COVERAGE).toHaveLength(keys.length + EMBEDDED_COLLECTIONS.length);
  });

  it("classifies 20 writable streams, one read-only mirror, and explicit local-only work", () => {
    const summary = coverageSummary();
    expect(summary.authority).toBe("partial");
    expect(summary.writable).toBe(20);
    expect(summary.readOnly).toBe(1);
    expect(summary.localOnly).toBe(23);
    expect(summary.total).toBe(44);
    expect(SYNCED_COLLECTIONS).toHaveLength(20);
    expect(SYNCED_PATHS).toHaveLength(20);
    expect(coverageFor("trash")?.disposition).toBe("read-only");
    expect(coverageFor("notebookEntries")?.storage).toBe("embedded");
    expect(coverageFor("notebookEntries")?.disposition).toBe("writable");
  });

  it("keeps every local-only collection out of the writable matrix", () => {
    const writable = new Set(CUTOVER_SPECS.filter((spec) => spec.writable).map((spec) => spec.collection));
    for (const entry of COLLECTION_COVERAGE) {
      if (entry.disposition === "writable") {
        expect(writable.has(entry.collection), entry.collection).toBe(true);
      } else {
        expect(writable.has(entry.collection), entry.collection).toBe(false);
      }
    }
    for (const collection of [
      "versions",
      "citations",
      "shares",
      "comments",
      "reviews",
      "members",
      "integrations",
      "importJobs",
      "integrationSyncJobs",
      "exportJobs",
      "backupManifests",
      "webhookDeliveries",
      ...DERIVED_COLLECTIONS,
      ...LOCAL_ONLY_DOCUMENTS,
    ]) {
      expect(coverageFor(collection)?.disposition, collection).toBe("local-only");
    }
  });

  it("fails when a database key is unclassified or unknown", () => {
    expect(() => assertCoverageComplete(["projects", "newCollection"])).toThrow(
      /unclassified collection: newCollection/,
    );
    expect(() => assertCoverageComplete([])).toThrow(/unknown collection/);
  });
});
