import { describe, expect, it } from "vitest";
import { createSeedDatabase } from "@/services/mock/seed";
import {
  buildGettingStarted,
  computeGettingStarted,
  countsFromDatabase,
  type GettingStartedCounts,
} from "./lib";

const empty: GettingStartedCounts = {
  projects: 0,
  researchLog: 0,
  notebookEntries: 0,
  papers: 0,
  snapshots: 0,
};

describe("getting started checklist", () => {
  it("starts at zero when no records exist", () => {
    const state = computeGettingStarted(empty);
    expect(state.completed).toBe(0);
    expect(state.total).toBe(5);
    expect(state.percent).toBe(0);
    expect(state.allDone).toBe(false);
    expect(state.steps.every((step) => !step.completed)).toBe(true);
  });

  it("recalculates progress from real record counts", () => {
    const state = computeGettingStarted({
      projects: 1,
      researchLog: 2,
      notebookEntries: 3,
      papers: 0,
      snapshots: 0,
    });
    expect(state.completed).toBe(3);
    expect(state.percent).toBe(60);
    expect(state.steps.find((step) => step.id === "library")?.completed).toBe(false);
    expect(state.steps.find((step) => step.id === "project")?.completed).toBe(true);
  });

  it("marks every step complete when all records exist", () => {
    const state = computeGettingStarted({
      projects: 1,
      researchLog: 1,
      notebookEntries: 1,
      papers: 1,
      snapshots: 1,
    });
    expect(state.completed).toBe(5);
    expect(state.percent).toBe(100);
    expect(state.allDone).toBe(true);
  });

  it("preserves dismissal state without hiding completion", () => {
    const dismissedAt = "2026-06-01T10:00:00.000Z";
    const state = computeGettingStarted(
      { ...empty, projects: 1 },
      dismissedAt,
    );
    expect(state.dismissedAt).toBe(dismissedAt);
    expect(state.completed).toBe(1);
    expect(state.percent).toBe(20);
  });

  it("derives counts and state from the seeded database", () => {
    const db = createSeedDatabase();
    const counts = countsFromDatabase(db);
    const state = buildGettingStarted(db);

    expect(counts.projects).toBeGreaterThan(0);
    expect(counts.researchLog).toBeGreaterThan(0);
    expect(counts.notebookEntries).toBeGreaterThan(0);
    expect(counts.papers).toBeGreaterThan(0);
    expect(counts.snapshots).toBeGreaterThan(0);
    expect(state.allDone).toBe(true);
    expect(state.dismissedAt).toBeNull();
  });
});
