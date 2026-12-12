import { describe, expect, it, vi } from "vitest";
import type { ResearchDatabase } from "@/types";
import { runShadowComparison } from "./runner";
import type { ShadowReadClient, ShadowReadPath, ShadowRow } from "./types";

const tasks: ShadowReadPath = {
  collection: "tasks",
  path: "tasks",
  naturalKeys: ["title"],
  description: "test",
};

function database(rows: Record<string, ShadowRow[]>): ResearchDatabase {
  return rows as unknown as ResearchDatabase;
}

function fakeClient(options: {
  rows: Record<string, ShadowRow[] | Error>;
  writeRequests?: number;
}): ShadowReadClient {
  let requests = 0;
  const writeRequests = options.writeRequests ?? 0;
  return {
    kind: "shadow-http",
    async list(path) {
      requests += 1;
      const value = options.rows[path.collection];
      if (value instanceof Error) throw value;
      const items = value ?? [];
      return {
        items,
        page: 1,
        pageSize: 200,
        totalItems: items.length,
        totalPages: 1,
        hasNextPage: false,
        hasPreviousPage: false,
      };
    },
    stats() {
      return {
        requests,
        writeRequests,
        totalDurationMs: 0,
        byMethod: { GET: requests },
      };
    },
  };
}

describe("shadow runner", () => {
  it("passes when local and server content match", async () => {
    let reads = 0;
    const readLocal = <T,>(selector: (db: ResearchDatabase) => T): Promise<T> => {
      reads += 1;
      return Promise.resolve(
        selector(database({ tasks: [{ id: "task_1", title: "A", status: "todo" }] })),
      );
    };
    const report = await runShadowComparison({
      readLocal,
      client: fakeClient({ rows: { tasks: [{ id: "srv_1", title: "A", status: "todo" }] } }),
      workspaceId: "ws-server",
      paths: [tasks],
    });

    expect(reads).toBe(1);
    expect(report.passed).toBe(true);
    expect(report.summary.differences).toBe(0);
    expect(report.summary.writeRequests).toBe(0);
    expect(report.window.withinBudget).toBe(true);
  });

  it("keeps local reads authoritative when the server read fails", async () => {
    let reads = 0;
    const readLocal = <T,>(selector: (db: ResearchDatabase) => T): Promise<T> => {
      reads += 1;
      return Promise.resolve(
        selector(database({ tasks: [{ id: "task_1", title: "A" }] })),
      );
    };
    const report = await runShadowComparison({
      readLocal,
      client: fakeClient({ rows: { tasks: new Error("server unavailable") } }),
      workspaceId: "ws-server",
      paths: [tasks],
    });

    expect(reads).toBe(1);
    expect(report.passed).toBe(false);
    expect(report.summary.errors).toBe(1);
    expect(report.collections[0].status).toBe("error");
    expect(report.collections[0].error).toContain("server unavailable");
  });

  it("logs mismatches through the injected sink without blocking local data", async () => {
    const warn = vi.fn();
    const report = await runShadowComparison({
      readLocal: async (selector) =>
        selector(database({ tasks: [{ id: "task_1", title: "A", status: "todo" }] })),
      client: fakeClient({ rows: { tasks: [{ id: "srv_1", title: "A", status: "completed" }] } }),
      workspaceId: "ws-server",
      paths: [tasks],
      logger: { warn },
    });

    expect(report.passed).toBe(false);
    expect(warn).toHaveBeenCalledWith(
      "shadow.read_mismatch",
      expect.objectContaining({ collection: "tasks", differences: 1 }),
    );
  });

  it("fails the window when the performance budget is exceeded", async () => {
    let clock = 0;
    const report = await runShadowComparison({
      readLocal: async (selector) => selector(database({ tasks: [] })),
      client: fakeClient({ rows: { tasks: [] } }),
      workspaceId: "ws-server",
      paths: [tasks],
      budgetMs: 1,
      monotonicNow: () => {
        clock += 10;
        return clock;
      },
    });

    expect(report.window.withinBudget).toBe(false);
    expect(report.passed).toBe(false);
  });

  it("deduplicates the same difference across multiple window iterations", async () => {
    const report = await runShadowComparison({
      readLocal: async (selector) =>
        selector(database({ tasks: [{ id: "task_1", title: "A", status: "todo" }] })),
      client: fakeClient({ rows: { tasks: [{ id: "srv_1", title: "A", status: "completed" }] } }),
      workspaceId: "ws-server",
      paths: [tasks],
      iterations: 3,
    });

    expect(report.window.iterations).toBe(3);
    expect(report.summary.requests).toBe(3);
    expect(report.collections[0].localCount).toBe(3);
    expect(report.summary.differences).toBe(1);
  });

  it("cannot pass if anything reports server write traffic", async () => {
    const report = await runShadowComparison({
      readLocal: async (selector) => selector(database({ tasks: [] })),
      client: fakeClient({ rows: { tasks: [] }, writeRequests: 1 }),
      workspaceId: "ws-server",
      paths: [tasks],
    });

    expect(report.summary.differences).toBe(0);
    expect(report.passed).toBe(false);
  });

  it("honours known ETL exclusions", async () => {
    const report = await runShadowComparison({
      readLocal: async (selector) =>
        selector(database({ tasks: [{ id: "ge_bad", title: "Quarantined" }] })),
      client: fakeClient({ rows: { tasks: [] } }),
      workspaceId: "ws-server",
      paths: [tasks],
      knownExcluded: { tasks: ["ge_bad"] },
    });

    expect(report.summary.knownExcluded).toBe(1);
    expect(report.summary.differences).toBe(0);
    expect(report.passed).toBe(true);
  });
});
