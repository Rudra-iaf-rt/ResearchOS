import type { ResearchDatabase } from "@/types";

export type GettingStartedStepId =
  | "project"
  | "research-log"
  | "notebook"
  | "library"
  | "snapshot";

export interface GettingStartedStep {
  id: GettingStartedStepId;
  label: string;
  description: string;
  href: string;
  completed: boolean;
}

export interface GettingStartedCounts {
  projects: number;
  researchLog: number;
  notebookEntries: number;
  papers: number;
  snapshots: number;
}

export interface GettingStartedState {
  steps: GettingStartedStep[];
  completed: number;
  total: number;
  percent: number;
  allDone: boolean;
  dismissedAt: string | null;
}

/**
 * Five onboarding steps, each derived from a real record in the workspace.
 * Nothing is marked complete optimistically; completion is recalculated from
 * the database every time the dashboard loads.
 */
export function computeGettingStarted(
  counts: GettingStartedCounts,
  dismissedAt: string | null = null,
): GettingStartedState {
  const steps: GettingStartedStep[] = [
    {
      id: "project",
      label: "Create a research project",
      description: "Give a question a home with objectives and a timeline.",
      href: "/app/projects",
      completed: counts.projects > 0,
    },
    {
      id: "research-log",
      label: "Log a research session",
      description: "Record what you worked on and for how long.",
      href: "/app/log",
      completed: counts.researchLog > 0,
    },
    {
      id: "notebook",
      label: "Write a notebook entry",
      description: "Capture notes, methods, or a running analysis log.",
      href: "/app/notebooks",
      completed: counts.notebookEntries > 0,
    },
    {
      id: "library",
      label: "Add a paper to the library",
      description: "Keep the literature behind the project close at hand.",
      href: "/app/library",
      completed: counts.papers > 0,
    },
    {
      id: "snapshot",
      label: "Capture a research snapshot",
      description: "Freeze the current state so you can compare later.",
      href: "/app/snapshots",
      completed: counts.snapshots > 0,
    },
  ];

  const completed = steps.filter((step) => step.completed).length;
  const total = steps.length;

  return {
    steps,
    completed,
    total,
    percent: total === 0 ? 0 : Math.round((completed / total) * 100),
    allDone: completed === total,
    dismissedAt,
  };
}

export function countsFromDatabase(db: ResearchDatabase): GettingStartedCounts {
  return {
    projects: db.projects.length,
    researchLog: db.researchLog.length,
    notebookEntries: db.notebooks.reduce(
      (sum, notebook) => sum + notebook.entries.length,
      0,
    ),
    papers: db.papers.length,
    snapshots: db.snapshots.length,
  };
}

export function buildGettingStarted(db: ResearchDatabase): GettingStartedState {
  return computeGettingStarted(
    countsFromDatabase(db),
    db.preferences.gettingStartedDismissedAt ?? null,
  );
}
