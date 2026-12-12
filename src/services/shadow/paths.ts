import type { ShadowReadPath } from "./types";

/**
 * The WP-11 read-path matrix.
 *
 * These are the twenty workspace-scoped collections served by the generic v1
 * list routes (`backend/app/api/resources.py`). `notebook-entries` is not a
 * separate local collection: entries live inside `notebooks` and are compared
 * as part of that payload.
 *
 * Dedicated read routes added by WP-7/WP-8/WP-9 (shares, comments, reviews,
 * members, import/export jobs, integrations) are intentionally outside this
 * matrix and are reported as not-run in the WP-11 evidence.
 */
export const SHADOW_READ_PATHS: readonly ShadowReadPath[] = [
  {
    collection: "projects",
    path: "projects",
    naturalKeys: ["title"],
    description: "Project headers, owner, and member snapshots.",
  },
  {
    collection: "tasks",
    path: "tasks",
    naturalKeys: ["title"],
    description: "Task content, status, assignee snapshot, and dates.",
  },
  {
    collection: "milestones",
    path: "milestones",
    naturalKeys: ["title"],
    description: "Milestone headings, dates, status, and progress.",
  },
  {
    collection: "notebooks",
    path: "notebooks",
    naturalKeys: ["title"],
    description: "Notebook metadata plus nested entries.",
  },
  {
    collection: "papers",
    path: "papers",
    naturalKeys: ["title"],
    description: "Library papers and citation metadata.",
  },
  {
    collection: "files",
    path: "files",
    naturalKeys: ["name"],
    description: "File metadata and uploader snapshot.",
  },
  {
    collection: "folders",
    path: "folders",
    naturalKeys: ["name"],
    description: "Folder hierarchy labels.",
  },
  {
    collection: "experiments",
    path: "experiments",
    naturalKeys: ["title"],
    description: "Experiment definitions, parameters, and artifact refs.",
  },
  {
    collection: "experimentRuns",
    path: "experiment-runs",
    naturalKeys: ["label", "runNumber"],
    description: "Run labels, logs, timings, and artifact refs.",
  },
  {
    collection: "hypotheses",
    path: "hypotheses",
    naturalKeys: ["statement"],
    description: "Research questions, statements, and status.",
  },
  {
    collection: "evidence",
    path: "evidence",
    naturalKeys: ["description"],
    description: "Hypothesis evidence rows and their artifact pointer.",
  },
  {
    collection: "decisions",
    path: "decisions",
    naturalKeys: ["title"],
    description: "Decision context, alternatives, and artifact refs.",
  },
  {
    collection: "snapshots",
    path: "snapshots",
    naturalKeys: ["label"],
    description: "Snapshot labels and manifest entries.",
  },
  {
    collection: "graphNodes",
    path: "graph-nodes",
    naturalKeys: ["label"],
    description: "Graph node labels, types, status, and metadata.",
  },
  {
    collection: "graphEdges",
    path: "graph-edges",
    naturalKeys: ["type"],
    description: "Graph edge types (endpoints are remapped by the ETL).",
  },
  {
    collection: "activity",
    path: "activity",
    naturalKeys: ["action", "target"],
    description: "Activity feed text and actor snapshots.",
  },
  {
    collection: "researchLog",
    path: "research-log",
    naturalKeys: ["title", "occurredAt"],
    description: "Research log entries, durations, and artifact pointers.",
  },
  {
    collection: "notifications",
    path: "notifications",
    naturalKeys: ["title"],
    description: "Notification text, kind, and read state.",
  },
  {
    collection: "templates",
    path: "templates",
    naturalKeys: ["name"],
    description: "Workspace templates and definitions.",
  },
  {
    collection: "trash",
    path: "trash",
    naturalKeys: ["label"],
    description: "Trash labels and preserved artifact snapshots.",
  },
];

export function shadowPathFor(collection: string): ShadowReadPath | undefined {
  return SHADOW_READ_PATHS.find((path) => path.collection === collection);
}
