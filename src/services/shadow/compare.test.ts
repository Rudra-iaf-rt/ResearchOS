import { describe, expect, it } from "vitest";
import { compareCollection, recordKey } from "./compare";
import type { ShadowReadPath, ShadowRow } from "./types";

const tasks: ShadowReadPath = {
  collection: "tasks",
  path: "tasks",
  naturalKeys: ["title"],
  description: "test",
};

describe("shadow comparator", () => {
  it("passes identical local and server payloads after dropping server audit fields", () => {
    const local: ShadowRow[] = [
      { id: "task_1", title: "Preprocess EEG", status: "todo", tags: ["EEG"] },
    ];
    const server: ShadowRow[] = [
      {
        id: "0192f5c0-1111-7000-8000-000000000001",
        workspaceId: "0192f5c0-2222-7000-8000-000000000002",
        title: "Preprocess EEG",
        status: "todo",
        tags: ["EEG"],
        version: 1,
        createdAt: "2026-12-09T00:00:00Z",
      },
    ];

    const report = compareCollection(tasks, local, server);
    expect(report.status).toBe("ok");
    expect(report.differences).toBe(0);
    expect(report.comparedCount).toBe(1);
  });

  it("matches records by natural key when ids and order differ", () => {
    const local: ShadowRow[] = [
      { id: "task_1", title: "A" },
      { id: "task_2", title: "B" },
    ];
    const server: ShadowRow[] = [
      { id: "srv_2", title: "B" },
      { id: "srv_1", title: "A" },
    ];
    expect(compareCollection(tasks, local, server).differences).toBe(0);
  });

  it("reports missing and extra records", () => {
    const local: ShadowRow[] = [
      { id: "task_1", title: "A" },
      { id: "task_2", title: "Missing" },
    ];
    const server: ShadowRow[] = [
      { id: "srv_1", title: "A" },
      { id: "srv_2", title: "Extra" },
    ];
    const report = compareCollection(tasks, local, server);
    expect(report.missingOnServer).toEqual(["Missing"]);
    expect(report.extraOnServer).toEqual(["Extra"]);
    expect(report.differences).toBe(2);
  });

  it("reports a field difference when the natural key still matches", () => {
    const local: ShadowRow[] = [{ id: "task_1", title: "A", status: "todo" }];
    const server: ShadowRow[] = [{ id: "srv_1", title: "A", status: "completed" }];
    const report = compareCollection(tasks, local, server);
    expect(report.fieldDifferences).toEqual([
      { recordKey: "A", path: "status", local: "todo", server: "completed" },
    ]);
    expect(report.differences).toBe(1);
  });

  it("excludes records the ETL reported as known quarantined warnings", () => {
    const local: ShadowRow[] = [
      { id: "task_1", title: "A" },
      { id: "ge_bad", title: "Quarantined edge" },
    ];
    const server: ShadowRow[] = [{ id: "srv_1", title: "A" }];
    const report = compareCollection(tasks, local, server, {
      knownExcluded: ["ge_bad"],
    });
    expect(report.knownExcludedCount).toBe(1);
    expect(report.localCount).toBe(2);
    expect(report.differences).toBe(0);
  });

  it("treats a server DATE value as equal to a same-day local timestamp", () => {
    const local: ShadowRow[] = [
      { id: "task_1", title: "A", dueDate: "2026-08-19T05:19:36.987Z" },
    ];
    const server: ShadowRow[] = [{ id: "srv_1", title: "A", dueDate: "2026-08-19" }];
    expect(compareCollection(tasks, local, server).differences).toBe(0);
  });

  it("builds a stable record key from natural fields", () => {
    expect(recordKey(tasks, { title: "A" })).toBe("A");
    expect(
      recordKey(
        {
          collection: "runs",
          path: "experiment-runs",
          naturalKeys: ["label", "runNumber"],
          description: "test",
        },
        { label: "cohort-a", runNumber: 2 },
      ),
    ).toBe("cohort-a | 2");
  });

  it("normalizes a timestamp natural key so microsecond and millisecond values match", () => {
    const researchLog: ShadowReadPath = {
      collection: "researchLog",
      path: "research-log",
      naturalKeys: ["title", "occurredAt"],
      description: "test",
    };
    const local = recordKey(researchLog, {
      title: "Pipeline freeze",
      occurredAt: "2026-12-09T02:19:36.990Z",
    });
    const server = recordKey(researchLog, {
      title: "Pipeline freeze",
      occurredAt: "2026-12-09T02:19:36.990000Z",
    });
    expect(server).toBe(local);
    expect(
      compareCollection(
        researchLog,
        [{ id: "log_1", title: "Pipeline freeze", occurredAt: "2026-12-09T02:19:36.990Z" }],
        [{ id: "srv_1", title: "Pipeline freeze", occurredAt: "2026-12-09T02:19:36.990000Z" }],
      ).differences,
    ).toBe(0);
  });
});
