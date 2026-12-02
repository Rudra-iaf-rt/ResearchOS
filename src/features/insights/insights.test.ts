import { describe, expect, it } from "vitest";
import type {
  ExperimentRun,
  Milestone,
  Notebook,
  Project,
  ResearchDatabase,
  ResearchLogEntry,
  ResearchMode,
  Task,
} from "@/types";
import { createSeedDatabase } from "@/services/mock/seed";
import {
  buildInsights,
  buildStalledProjects,
  resolveInsightsWindow,
  type InsightsFilters,
} from "./lib";

const NOW = new Date("2026-06-15T12:00:00.000Z");
const DAY = 86_400_000;

const seed = createSeedDatabase();

const iso = (daysAgo: number, hoursAgo = 0) =>
  new Date(NOW.getTime() - daysAgo * DAY - hoursAgo * 3_600_000).toISOString();

function project(id: string, status: Project["status"], createdAtDaysAgo = 120): Project {
  return {
    ...seed.projects[0],
    id,
    title: `Project ${id}`,
    status,
    createdAt: iso(createdAtDaysAgo),
    updatedAt: iso(createdAtDaysAgo),
  };
}

function log(
  id: string,
  projectId: string | null,
  mode: ResearchMode,
  minutes: number,
  occurredAt: string,
): ResearchLogEntry {
  return {
    id,
    workspaceId: "ws_northlight",
    actorId: seed.user.id,
    projectId,
    mode,
    title: id,
    durationMinutes: minutes,
    artifact: null,
    occurredAt,
    createdAt: occurredAt,
    updatedAt: occurredAt,
  };
}

function task(id: string, projectId: string, completedAt: string | null): Task {
  return {
    ...seed.tasks[0],
    id,
    projectId,
    status: completedAt ? "completed" : "todo",
    completedAt,
    updatedAt: completedAt ?? iso(1),
  };
}

function run(
  id: string,
  projectId: string,
  status: ExperimentRun["status"],
  endedAt: string | null,
): ExperimentRun {
  return {
    ...seed.experimentRuns[0],
    id,
    projectId,
    status,
    startedAt: endedAt,
    endedAt,
    createdAt: endedAt ?? iso(1),
    updatedAt: endedAt ?? iso(1),
  };
}

function notebook(id: string, projectId: string, createdAt: string): Notebook {
  return {
    ...seed.notebooks[0],
    id,
    projectId,
    updatedAt: createdAt,
    entries: [
      {
        ...seed.notebooks[0].entries[0],
        id: `${id}_entry`,
        createdAt,
        updatedAt: createdAt,
      },
    ],
  };
}

function milestone(
  id: string,
  projectId: string,
  status: Milestone["status"],
  dueDate: string,
): Milestone {
  return {
    ...seed.milestones[0],
    id,
    projectId,
    status,
    dueDate,
  };
}

function database(overrides: Partial<ResearchDatabase>): ResearchDatabase {
  return {
    ...seed,
    projects: [],
    tasks: [],
    researchLog: [],
    notebooks: [],
    experimentRuns: [],
    milestones: [],
    papers: [],
    snapshots: [],
    decisions: [],
    ...overrides,
  };
}

const filters = (patch: Partial<InsightsFilters> = {}): InsightsFilters => ({
  range: "30d",
  projectId: "all",
  startDate: "2026-05-17",
  endDate: "2026-06-15",
  ...patch,
});

describe("insight windows", () => {
  it("resolves the preset ranges", () => {
    expect(resolveInsightsWindow(filters({ range: "7d" }), NOW).days).toBe(7);
    expect(resolveInsightsWindow(filters({ range: "30d" }), NOW).days).toBe(30);
    expect(resolveInsightsWindow(filters({ range: "90d" }), NOW).days).toBe(90);
    expect(resolveInsightsWindow(filters({ range: "7d" }), NOW).label).toBe("Last 7 days");
  });

  it("accepts an inclusive custom range", () => {
    const window = resolveInsightsWindow(
      filters({ range: "custom", startDate: "2026-06-01", endDate: "2026-06-10" }),
      NOW,
    );
    expect(window.fellBack).toBe(false);
    expect(window.days).toBe(10);
    expect(window.label).toBe("Jun 1, 2026 – Jun 10, 2026");
  });

  it("falls back to the last 30 days when custom dates are invalid", () => {
    const window = resolveInsightsWindow(
      filters({ range: "custom", startDate: "2026-06-20", endDate: "2026-06-01" }),
      NOW,
    );
    expect(window.fellBack).toBe(true);
    expect(window.days).toBe(30);
    expect(window.label).toBe("Last 30 days");
  });

  it("falls back when a custom date cannot be parsed", () => {
    const window = resolveInsightsWindow(
      filters({ range: "custom", startDate: "", endDate: "not-a-date" }),
      NOW,
    );
    expect(window.fellBack).toBe(true);
    expect(window.days).toBe(30);
  });
});

describe("buildInsights", () => {
  it("calculates metrics, trends, mode balance, funnel, and run success", () => {
    const db = database({
      projects: [project("p1", "active")],
      researchLog: [
        log("l1", "p1", "analysis", 60, iso(1)),
        log("l2", "p1", "analysis", 120, iso(40)),
        log("bad", "p1", "writing", 999, "not-a-date"),
      ],
      tasks: [task("t1", "p1", iso(2)), task("t2", "p1", iso(35))],
      experimentRuns: [
        run("r1", "p1", "succeeded", iso(3)),
        run("r2", "p1", "failed", iso(4)),
        run("r3", "p1", "running", null),
      ],
      notebooks: [notebook("n1", "p1", iso(1))],
      papers: [
        { ...seed.papers[0], id: "paper_a", projectId: "p1", readStatus: "reading" },
        { ...seed.papers[1], id: "paper_b", projectId: "p1", readStatus: "read" },
      ],
    });

    const result = buildInsights(db, filters(), NOW);

    expect(result.hasData).toBe(true);
    expect(result.metrics.researchMinutes.value).toBe(60);
    expect(result.metrics.researchMinutes.previousValue).toBe(120);
    expect(result.metrics.researchMinutes.changePercent).toBe(-50);
    expect(result.metrics.completedTasks.value).toBe(1);
    expect(result.metrics.experimentRuns.value).toBe(3);
    expect(result.metrics.notebookEntries.value).toBe(1);
    expect(result.modeBalance).toHaveLength(1);
    expect(result.modeBalance[0]).toMatchObject({ mode: "analysis", minutes: 60, entries: 1 });
    expect(result.publicationFunnel.demo).toBe(true);
    expect(result.publicationFunnel.stages.map((stage) => stage.count)).toEqual([
      2, 1, 1, 0, 0, 0,
    ]);
    expect(result.runSuccess.succeeded).toBe(1);
    expect(result.runSuccess.failed).toBe(1);
    expect(result.runSuccess.rate).toBe(50);
  });

  it("reports zero data honestly instead of inventing trends", () => {
    const result = buildInsights(database({}), filters(), NOW);

    expect(result.hasData).toBe(false);
    expect(result.metrics.researchMinutes.value).toBe(0);
    expect(result.metrics.researchMinutes.changePercent).toBe(0);
    expect(result.metrics.completedTasks.value).toBe(0);
    expect(result.modeBalance).toEqual([]);
    expect(result.runSuccess.rate).toBeNull();
    expect(result.publicationFunnel.stages.every((stage) => stage.count === 0)).toBe(true);
  });

  it("filters every metric by project", () => {
    const db = database({
      projects: [project("p1", "active"), project("p2", "active")],
      researchLog: [
        log("l1", "p1", "reading", 30, iso(1)),
        log("l2", "p2", "writing", 90, iso(1)),
      ],
      tasks: [task("t1", "p1", iso(1)), task("t2", "p2", iso(1))],
    });

    const result = buildInsights(db, filters({ projectId: "p1" }), NOW);

    expect(result.metrics.researchMinutes.value).toBe(30);
    expect(result.metrics.completedTasks.value).toBe(1);
    expect(result.modeBalance.map((slice) => slice.mode)).toEqual(["reading"]);
  });

  it("counts milestone status as a current-state view", () => {
    const db = database({
      projects: [project("p1", "active")],
      milestones: [
        milestone("m1", "p1", "completed", iso(-5)),
        milestone("m2", "p1", "in-progress", iso(-10)),
      ],
    });

    const result = buildInsights(db, filters({ projectId: "p1" }), NOW);

    expect(result.milestones.open).toBe(1);
    expect(result.milestones.completed).toBe(1);
    expect(result.milestones.historical).toBe(false);
    expect(result.milestones.points).toHaveLength(8);
  });
});

describe("buildStalledProjects", () => {
  it("includes open projects without research activity for 14+ days", () => {
    const db = database({
      projects: [
        project("stalled", "active"),
        project("fresh", "active"),
        project("done", "completed"),
        project("taskonly", "planning", 40),
      ],
      researchLog: [
        log("l1", "stalled", "analysis", 30, iso(16)),
        log("l2", "fresh", "analysis", 30, iso(3)),
      ],
      tasks: [task("t1", "taskonly", null)],
    });

    const stalled = buildStalledProjects(db, "all", NOW);

    expect(stalled.map((item) => item.project.id)).toEqual(["taskonly", "stalled"]);
    expect(stalled.find((item) => item.project.id === "stalled")?.daysSinceActivity).toBe(16);
    expect(stalled.some((item) => item.project.id === "done")).toBe(false);
    expect(stalled.some((item) => item.project.id === "fresh")).toBe(false);
  });

  it("respects the project filter", () => {
    const db = database({
      projects: [project("p1", "active"), project("p2", "active")],
      researchLog: [
        log("l1", "p1", "analysis", 30, iso(20)),
        log("l2", "p2", "analysis", 30, iso(20)),
      ],
    });

    const stalled = buildStalledProjects(db, "p2", NOW);

    expect(stalled).toHaveLength(1);
    expect(stalled[0].project.id).toBe("p2");
  });
});
