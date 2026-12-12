import { describe, expect, it } from "vitest";
import {
  canonicalizeRecord,
  collectFieldDifferences,
  isIdentityKey,
  parseDateLike,
  recordsEquivalent,
  stableStringify,
  valuesEqual,
} from "./canonical";

describe("shadow canonicalization", () => {
  it("removes server-owned and ETL-remapped keys recursively", () => {
    const record = {
      id: "proj_local",
      workspaceId: "ws_local",
      projectId: "proj_local",
      createdBy: "person_maya",
      updatedBy: "person_maya",
      version: 3,
      title: "Cortical dynamics",
      owner: { id: "person_maya", name: "Dr. Maya Chen", initials: "MC" },
      artifactRefs: [{ type: "file", id: "file_1", label: "dataset.zip" }],
    };

    expect(canonicalizeRecord(record)).toEqual({
      title: "Cortical dynamics",
      owner: { name: "Dr. Maya Chen", initials: "MC" },
      artifactRefs: [{ type: "file", label: "dataset.zip" }],
    });
  });

  it("recognises identity keys without touching content identifiers", () => {
    expect(isIdentityKey("id")).toBe(true);
    expect(isIdentityKey("projectId")).toBe(true);
    expect(isIdentityKey("artifactIds")).toBe(true);
    expect(isIdentityKey("workspaceId")).toBe(true);
    expect(isIdentityKey("doi")).toBe(false);
    expect(isIdentityKey("runNumber")).toBe(false);
  });

  it("treats a DATE column and a local ISO timestamp on the same day as equal", () => {
    expect(valuesEqual("2026-08-19", "2026-08-19T05:19:36.987Z")).toBe(true);
    expect(valuesEqual("2026-08-19", "2026-08-20T05:19:36.987Z")).toBe(false);
    expect(valuesEqual("2026-08-19T05:19:36.987Z", "2026-08-19T05:19:36.987+00:00")).toBe(
      true,
    );
  });

  it("parses date-like values strictly", () => {
    expect(parseDateLike("2026-08-19")).toEqual({
      date: "2026-08-19",
      hasTime: false,
      epoch: null,
    });
    expect(parseDateLike("not-a-date")).toBeNull();
    expect(parseDateLike("2026-08-19T05:19:36.987Z")?.hasTime).toBe(true);
  });

  it("compares object arrays order-insensitively but scalar arrays in order", () => {
    expect(
      valuesEqual(
        [{ name: "A" }, { name: "B" }],
        [{ name: "B" }, { name: "A" }],
      ),
    ).toBe(true);
    expect(valuesEqual(["EEG", "Cognition"], ["Cognition", "EEG"])).toBe(false);
  });

  it("ignores server-only optional fields when comparing records", () => {
    expect(
      recordsEquivalent(
        { title: "Paper", tags: ["EEG"] },
        { title: "Paper", tags: ["EEG"] },
      ),
    ).toBe(true);
    expect(
      valuesEqual({ title: "Paper", url: null }, { title: "Paper" }),
    ).toBe(true);
  });

  it("reports field-level differences with a readable path", () => {
    const differences = collectFieldDifferences(
      { title: "Paper", year: 2025, tags: ["EEG"] },
      { title: "Paper", year: 2024, tags: ["EEG"] },
      "Paper",
    );
    expect(differences).toEqual([
      { recordKey: "Paper", path: "year", local: 2025, server: 2024 },
    ]);
  });

  it("does not report a nested difference when both sides expose the same data", () => {
    const differences = collectFieldDifferences(
      { manifest: [{ title: "Freeze", versionRef: "v2" }] },
      { manifest: [{ versionRef: "v2", title: "Freeze", projectId: "server" }] },
      "Freeze",
    );
    expect(differences).toEqual([]);
  });

  it("serialises stably regardless of key insertion order", () => {
    expect(stableStringify({ b: 1, a: [2, 3] })).toBe(stableStringify({ a: [2, 3], b: 1 }));
  });
});
