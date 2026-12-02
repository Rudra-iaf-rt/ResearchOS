import {
  addDays,
  differenceInCalendarDays,
  endOfDay,
  format,
  isValid,
  startOfDay,
  subDays,
} from "date-fns";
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
import { researchModeMeta, researchModes } from "@/lib/constants";

export type InsightsRange = "7d" | "30d" | "90d" | "custom";

export interface InsightsFilters {
  range: InsightsRange;
  /** "all" or a project id. */
  projectId: string;
  startDate: string;
  endDate: string;
}

export interface InsightsWindow {
  start: Date;
  end: Date;
  days: number;
  label: string;
  /** True when a custom range was invalid and the 30-day window was used. */
  fellBack: boolean;
}

export interface InsightsTrendPoint {
  label: string;
  value: number;
}

export interface InsightsMetric {
  value: number;
  previousValue: number;
  changePercent: number | null;
  direction: "up" | "down" | "flat";
  sparkline: InsightsTrendPoint[];
  unit: "minutes" | "count";
}

export interface ModeBalanceSlice {
  mode: ResearchMode;
  label: string;
  color: string;
  minutes: number;
  entries: number;
}

export interface MilestonePoint {
  label: string;
  open: number;
  completed: number;
}

export interface StalledProject {
  project: Project;
  lastActivityAt: string | null;
  daysSinceActivity: number;
  openTasks: number;
}

export interface PublicationStage {
  stage: string;
  count: number;
}

export interface RunSuccessPoint {
  label: string;
  succeeded: number;
  failed: number;
  rate: number;
}

export interface InsightsResult {
  filters: InsightsFilters;
  window: {
    start: string;
    end: string;
    days: number;
    label: string;
    fellBack: boolean;
  };
  hasData: boolean;
  metrics: {
    researchMinutes: InsightsMetric;
    completedTasks: InsightsMetric;
    experimentRuns: InsightsMetric;
    notebookEntries: InsightsMetric;
  };
  modeBalance: ModeBalanceSlice[];
  milestones: {
    points: MilestonePoint[];
    open: number;
    completed: number;
    /** Current-state only: ResearchOS does not persist milestone history. */
    historical: false;
  };
  stalledProjects: StalledProject[];
  publicationFunnel: {
    stages: PublicationStage[];
    demo: true;
  };
  runSuccess: {
    points: RunSuccessPoint[];
    succeeded: number;
    failed: number;
    rate: number | null;
  };
  totals: {
    researchMinutes: number;
    completedTasks: number;
    runs: number;
    notebookEntries: number;
  };
}

const DAY_MS = 86_400_000;
const STALLED_THRESHOLD_DAYS = 14;

function parseDate(value: string): Date | null {
  if (!value) return null;
  const parsed = new Date(`${value}T00:00:00`);
  return isValid(parsed) ? parsed : null;
}

function presetDays(range: Exclude<InsightsRange, "custom">) {
  if (range === "7d") return 7;
  if (range === "90d") return 90;
  return 30;
}

/** Resolve the selected filters into a concrete, half-open calendar window. */
export function resolveInsightsWindow(
  filters: InsightsFilters,
  now: Date = new Date(),
): InsightsWindow {
  if (filters.range === "custom") {
    const start = parseDate(filters.startDate);
    const end = parseDate(filters.endDate);
    if (start && end && start <= end) {
      const days = differenceInCalendarDays(end, start) + 1;
      return {
        start: startOfDay(start),
        end: endOfDay(end),
        days,
        label: `${format(start, "MMM d, yyyy")} – ${format(end, "MMM d, yyyy")}`,
        fellBack: false,
      };
    }
    const fallbackEnd = endOfDay(now);
    const fallbackStart = startOfDay(subDays(fallbackEnd, 29));
    return {
      start: fallbackStart,
      end: fallbackEnd,
      days: 30,
      label: "Last 30 days",
      fellBack: true,
    };
  }

  const days = presetDays(filters.range);
  const end = endOfDay(now);
  const start = startOfDay(subDays(end, days - 1));
  return {
    start,
    end,
    days,
    label: `Last ${days} days`,
    fellBack: false,
  };
}

export function defaultInsightsFilters(): InsightsFilters {
  return {
    range: "30d",
    projectId: "all",
    startDate: format(subDays(new Date(), 29), "yyyy-MM-dd"),
    endDate: format(new Date(), "yyyy-MM-dd"),
  };
}

function inWindow(value: string | null | undefined, start: Date, end: Date) {
  if (!value) return false;
  const date = new Date(value);
  if (!isValid(date)) return false;
  return date >= start && date <= end;
}

function previousWindow(window: InsightsWindow): { start: Date; end: Date } {
  const end = endOfDay(subDays(window.start, 1));
  const start = startOfDay(subDays(end, window.days - 1));
  return { start, end };
}

function matchesProject(projectId: string | null | undefined, filter: string) {
  return filter === "all" || projectId === filter;
}

function buildBuckets(start: Date, end: Date, maxBuckets = 14) {
  const days = differenceInCalendarDays(end, start) + 1;
  const size = Math.max(1, Math.ceil(days / maxBuckets));
  const buckets: Array<{ start: Date; end: Date; label: string }> = [];
  for (let offset = 0; offset < days; offset += size) {
    const bucketStart = startOfDay(addDays(start, offset));
    const bucketEnd = endOfDay(addDays(start, Math.min(offset + size - 1, days - 1)));
    buckets.push({
      start: bucketStart,
      end: bucketEnd,
      label: format(bucketStart, "MMM d"),
    });
  }
  return buckets;
}

function makeMetric(
  current: number,
  previous: number,
  sparkline: InsightsTrendPoint[],
  unit: InsightsMetric["unit"],
): InsightsMetric {
  const changePercent =
    previous === 0 ? (current === 0 ? 0 : null) : ((current - previous) / previous) * 100;
  const direction: InsightsMetric["direction"] =
    current === previous ? "flat" : current > previous ? "up" : "down";
  return { value: current, previousValue: previous, changePercent, direction, sparkline, unit };
}

function countInBuckets<T>(
  items: T[],
  buckets: Array<{ start: Date; end: Date; label: string }>,
  dateOf: (item: T) => string | null | undefined,
) {
  return buckets.map((bucket) => ({
    label: bucket.label,
    value: items.filter((item) => inWindow(dateOf(item), bucket.start, bucket.end)).length,
  }));
}

function sumInBuckets<T>(
  items: T[],
  buckets: Array<{ start: Date; end: Date; label: string }>,
  dateOf: (item: T) => string | null | undefined,
  valueOf: (item: T) => number,
) {
  return buckets.map((bucket) => ({
    label: bucket.label,
    value: items
      .filter((item) => inWindow(dateOf(item), bucket.start, bucket.end))
      .reduce((sum, item) => sum + valueOf(item), 0),
  }));
}

function filterLog(db: ResearchDatabase, projectId: string) {
  return db.researchLog.filter((entry) => matchesProject(entry.projectId, projectId));
}

function filterTasks(db: ResearchDatabase, projectId: string) {
  return db.tasks.filter((task) => matchesProject(task.projectId, projectId));
}

function filterRuns(db: ResearchDatabase, projectId: string) {
  return db.experimentRuns.filter((run) => matchesProject(run.projectId, projectId));
}

function filterNotebooks(db: ResearchDatabase, projectId: string): Notebook[] {
  return db.notebooks.filter((notebook) => matchesProject(notebook.projectId, projectId));
}

function notebookEntries(notebooks: Notebook[]) {
  return notebooks.flatMap((notebook) =>
    notebook.entries.map((entry) => ({
      ...entry,
      projectId: notebook.projectId,
      notebookId: notebook.id,
    })),
  );
}

function sumMinutes(entries: ResearchLogEntry[], start: Date, end: Date) {
  return entries
    .filter((entry) => inWindow(entry.occurredAt, start, end))
    .reduce((sum, entry) => sum + entry.durationMinutes, 0);
}

function countCompleted(tasks: Task[], start: Date, end: Date) {
  return tasks.filter((task) => inWindow(task.completedAt, start, end)).length;
}

function countRuns(runs: ExperimentRun[], start: Date, end: Date) {
  return runs.filter((run) => inWindow(run.createdAt, start, end)).length;
}

function countEntries(
  entries: ReturnType<typeof notebookEntries>,
  start: Date,
  end: Date,
) {
  return entries.filter((entry) => inWindow(entry.createdAt, start, end)).length;
}

/** Build the complete, serializable insights payload for a database snapshot. */
export function buildInsights(
  db: ResearchDatabase,
  filters: InsightsFilters,
  now: Date = new Date(),
): InsightsResult {
  const window = resolveInsightsWindow(filters, now);
  const previous = previousWindow(window);
  const buckets = buildBuckets(window.start, window.end);

  const log = filterLog(db, filters.projectId);
  const tasks = filterTasks(db, filters.projectId);
  const runs = filterRuns(db, filters.projectId);
  const notebooks = filterNotebooks(db, filters.projectId);
  const entries = notebookEntries(notebooks);

  const researchMinutes = sumMinutes(log, window.start, window.end);
  const previousMinutes = sumMinutes(log, previous.start, previous.end);
  const completedTasks = countCompleted(tasks, window.start, window.end);
  const previousTasks = countCompleted(tasks, previous.start, previous.end);
  const currentRuns = countRuns(runs, window.start, window.end);
  const previousRuns = countRuns(runs, previous.start, previous.end);
  const currentEntries = countEntries(entries, window.start, window.end);
  const previousEntries = countEntries(entries, previous.start, previous.end);

  const modeBalance: ModeBalanceSlice[] = researchModes
    .map((mode) => {
      const matching = log.filter(
        (entry) =>
          entry.mode === mode && inWindow(entry.occurredAt, window.start, window.end),
      );
      return {
        mode,
        label: researchModeMeta[mode].label,
        color: researchModeMeta[mode].chartColor,
        minutes: matching.reduce((sum, entry) => sum + entry.durationMinutes, 0),
        entries: matching.length,
      };
    })
    .filter((slice) => slice.minutes > 0);

  const projectMilestones = db.milestones.filter((milestone) =>
    matchesProject(milestone.projectId, filters.projectId),
  );
  const milestonePoints = buildMilestoneCurrentState(projectMilestones, now);
  const milestoneOpen = projectMilestones.filter(
    (milestone) => milestone.status !== "completed",
  ).length;
  const milestoneCompleted = projectMilestones.length - milestoneOpen;

  const stalledProjects = buildStalledProjects(db, filters.projectId, now);

  const papers = db.papers.filter((paper) => matchesProject(paper.projectId, filters.projectId));
  const publicationFunnel: PublicationStage[] = [
    { stage: "Saved", count: papers.length },
    { stage: "Reading", count: papers.filter((paper) => paper.readStatus === "reading").length },
    { stage: "Read", count: papers.filter((paper) => paper.readStatus === "read").length },
    { stage: "Drafted", count: 0 },
    { stage: "Submitted", count: 0 },
    { stage: "Published", count: 0 },
  ];

  const terminalRuns = runs.filter(
    (run) =>
      (run.status === "succeeded" || run.status === "failed") &&
      inWindow(run.endedAt ?? run.createdAt, window.start, window.end),
  );
  const runBuckets = buildBuckets(window.start, window.end);
  const runPoints: RunSuccessPoint[] = runBuckets.map((bucket) => {
    const inBucket = terminalRuns.filter((run) =>
      inWindow(run.endedAt ?? run.createdAt, bucket.start, bucket.end),
    );
    const succeeded = inBucket.filter((run) => run.status === "succeeded").length;
    const failed = inBucket.filter((run) => run.status === "failed").length;
    const total = succeeded + failed;
    return {
      label: bucket.label,
      succeeded,
      failed,
      rate: total === 0 ? 0 : Math.round((succeeded / total) * 100),
    };
  });
  const succeeded = terminalRuns.filter((run) => run.status === "succeeded").length;
  const failed = terminalRuns.filter((run) => run.status === "failed").length;
  const terminalTotal = succeeded + failed;

  const hasData =
    researchMinutes > 0 || completedTasks > 0 || currentRuns > 0 || currentEntries > 0;

  return {
    filters,
    window: {
      start: window.start.toISOString(),
      end: window.end.toISOString(),
      days: window.days,
      label: window.label,
      fellBack: window.fellBack,
    },
    hasData,
    metrics: {
      researchMinutes: makeMetric(
        researchMinutes,
        previousMinutes,
        sumInBuckets(log, buckets, (entry) => entry.occurredAt, (entry) => entry.durationMinutes),
        "minutes",
      ),
      completedTasks: makeMetric(
        completedTasks,
        previousTasks,
        countInBuckets(tasks, buckets, (task) => task.completedAt),
        "count",
      ),
      experimentRuns: makeMetric(
        currentRuns,
        previousRuns,
        countInBuckets(runs, buckets, (run) => run.createdAt),
        "count",
      ),
      notebookEntries: makeMetric(
        currentEntries,
        previousEntries,
        countInBuckets(entries, buckets, (entry) => entry.createdAt),
        "count",
      ),
    },
    modeBalance,
    milestones: {
      points: milestonePoints,
      open: milestoneOpen,
      completed: milestoneCompleted,
      historical: false,
    },
    stalledProjects,
    publicationFunnel: { stages: publicationFunnel, demo: true },
    runSuccess: {
      points: runPoints,
      succeeded,
      failed,
      rate: terminalTotal === 0 ? null : Math.round((succeeded / terminalTotal) * 100),
    },
    totals: {
      researchMinutes,
      completedTasks,
      runs: currentRuns,
      notebookEntries: currentEntries,
    },
  };
}

/**
 * A current-state view of milestone due dates for the next eight weeks. It is
 * deliberately not presented as a historical burn-down: the demo database does
 * not record milestone progress over time.
 */
function buildMilestoneCurrentState(
  milestones: Milestone[],
  now: Date,
): MilestonePoint[] {
  const start = startOfDay(now);
  const points: MilestonePoint[] = [];
  for (let week = 1; week <= 8; week += 1) {
    const cutoff = endOfDay(addDays(start, week * 7));
    const due = milestones.filter((milestone) => {
      const dueDate = new Date(milestone.dueDate);
      return isValid(dueDate) && dueDate <= cutoff;
    });
    const completed = due.filter((milestone) => milestone.status === "completed").length;
    points.push({
      label: format(addDays(start, week * 7), "MMM d"),
      open: due.length - completed,
      completed,
    });
  }
  return points;
}

/** Projects with no recorded research activity for at least 14 days. */
export function buildStalledProjects(
  db: ResearchDatabase,
  projectId: string,
  now: Date = new Date(),
): StalledProject[] {
  const candidates = db.projects.filter(
    (project) =>
      project.status !== "completed" && matchesProject(project.id, projectId),
  );

  return candidates
    .map((project) => {
      const timestamps: string[] = [];

      db.researchLog
        .filter((entry) => entry.projectId === project.id)
        .forEach((entry) => timestamps.push(entry.occurredAt));
      db.experimentRuns
        .filter((run) => run.projectId === project.id)
        .forEach((run) => timestamps.push(run.endedAt ?? run.startedAt ?? run.createdAt));
      db.notebooks
        .filter((notebook) => notebook.projectId === project.id)
        .forEach((notebook) => timestamps.push(notebook.updatedAt));
      db.snapshots
        .filter((snapshot) => snapshot.projectId === project.id)
        .forEach((snapshot) => timestamps.push(snapshot.createdAt));
      db.decisions
        .filter((decision) => decision.projectId === project.id)
        .forEach((decision) => timestamps.push(decision.updatedAt));

      const latest = timestamps
        .map((value) => new Date(value))
        .filter((date) => isValid(date))
        .sort((a, b) => b.getTime() - a.getTime())[0];

      const daysSinceActivity = latest
        ? Math.max(0, Math.floor((now.getTime() - latest.getTime()) / DAY_MS))
        : Math.max(
            0,
            Math.floor((now.getTime() - new Date(project.createdAt).getTime()) / DAY_MS),
          );

      return {
        project,
        lastActivityAt: latest ? latest.toISOString() : null,
        daysSinceActivity,
        openTasks: db.tasks.filter(
          (task) => task.projectId === project.id && task.status !== "completed",
        ).length,
      };
    })
    .filter((item) => item.daysSinceActivity >= STALLED_THRESHOLD_DAYS)
    .sort((a, b) => b.daysSinceActivity - a.daysSinceActivity);
}

export function formatTrend(metric: InsightsMetric): string {
  if (metric.changePercent === null) {
    return metric.value > 0 ? "New in this range" : "No change";
  }
  if (metric.changePercent === 0) return "No change";
  const sign = metric.changePercent > 0 ? "+" : "";
  return `${sign}${Math.round(metric.changePercent)}% vs prior period`;
}

export { STALLED_THRESHOLD_DAYS };
