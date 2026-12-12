import { describe, expect, it } from "vitest";
import { changedFields, isSoftDeleted, planChanges, stableStringify } from "./diff";
import { WRITABLE_CUTOVER_SPECS, cutoverSpecFor } from "./scope";
import { makeDatabase } from "./testing";
import type { CutoverSpec } from "./types";

describe("cutover diff", () => {
  it("serializes objects independent of key order", () => {
    expect(stableStringify({ a: 1, b: [2, 3] })).toBe(
      stableStringify({ b: [2, 3], a: 1 }),
    );
    expect(stableStringify(undefined)).toBe("undefined");
  });

  it("treats only a non-empty deletedAt as a soft delete", () => {
    expect(isSoftDeleted({ deletedAt: "2026-12-10T00:00:00.000Z" })).toBe(true);
    expect(isSoftDeleted({ deletedAt: "" })).toBe(false);
    expect(isSoftDeleted({})).toBe(false);
    expect(isSoftDeleted(undefined)).toBe(false);
  });

  it("orders creates parent-first", () => {
    const before = makeDatabase();
    const after = makeDatabase({
      projects: [{ id: "p1", title: "Alpha" }],
      tasks: [{ id: "t1", title: "Task", projectId: "p1" }],
    });
    const plan = planChanges(before, after, WRITABLE_CUTOVER_SPECS);
    expect(plan.restores).toEqual([]);
    expect(
      plan.changes.map((change) => `${change.kind}:${change.collection}:${change.localId}`),
    ).toEqual(["create:projects:p1", "create:tasks:t1"]);
  });

  it("ignores audit-only changes and detects content updates", () => {
    const before = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "old", updatedAt: "a" }],
    });
    const auditOnly = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "old", updatedAt: "b" }],
    });
    expect(planChanges(before, auditOnly, WRITABLE_CUTOVER_SPECS).changes).toEqual([]);

    const changed = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", description: "new", updatedAt: "b" }],
    });
    const plan = planChanges(before, changed, WRITABLE_CUTOVER_SPECS);
    expect(plan.changes).toHaveLength(1);
    expect(plan.changes[0]).toMatchObject({
      collection: "projects",
      kind: "update",
      localId: "p1",
    });
  });

  it("maps a soft delete and a hard removal to delete", () => {
    const before = makeDatabase({
      projects: [
        { id: "p1", title: "Alpha" },
        { id: "p2", title: "Beta" },
      ],
    });
    const after = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", deletedAt: "2026-12-10T00:00:00.000Z" }],
    });
    const plan = planChanges(before, after, WRITABLE_CUTOVER_SPECS);
    expect(
      plan.changes.map((change) => `${change.kind}:${change.collection}:${change.localId}`),
    ).toEqual(["delete:projects:p1", "delete:projects:p2"]);
    expect(plan.restores).toEqual([]);
  });

  it("reports a reversed soft delete as a restore, not a delete", () => {
    const before = makeDatabase({
      projects: [{ id: "p1", title: "Alpha", deletedAt: "2026-12-10T00:00:00.000Z" }],
    });
    const after = makeDatabase({ projects: [{ id: "p1", title: "Alpha" }] });
    const plan = planChanges(before, after, WRITABLE_CUTOVER_SPECS);
    expect(plan.changes).toEqual([]);
    expect(plan.restores).toEqual([{ collection: "projects", localId: "p1" }]);
  });

  it("excludes create-only fields from change detection", () => {
    const spec = cutoverSpecFor("projects") as CutoverSpec;
    const before = { id: "p1", title: "Alpha", description: "same" };
    const after = { id: "p1", title: "Alpha", description: "same" };
    expect(changedFields(spec, before, after)).toEqual([]);

    const renamed = { ...after, title: "Beta" };
    expect(changedFields(spec, before, renamed)).toEqual(["title"]);
  });
});
