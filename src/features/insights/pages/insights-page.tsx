import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  CheckSquare,
  Clock,
  FlaskConical,
  FolderKanban,
  NotebookPen,
  RefreshCw,
  RotateCcw,
  TrendingUp,
} from "lucide-react";
import { PageHeader } from "@/components/shared/page-header";
import { SectionCard } from "@/components/shared/section-card";
import { ProjectStatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { PageHeaderSkeleton, StatGridSkeleton } from "@/components/shared/skeletons";
import { Skeleton } from "@/components/ui/skeleton";
import { queryKeys } from "@/lib/query-keys";
import { formatDate, formatNumber, fromNow } from "@/lib/format";
import { projectsApi } from "@/features/projects/api";
import { insightsApi } from "../api";
import {
  defaultInsightsFilters,
  type InsightsFilters,
  type InsightsRange,
} from "../lib";
import {
  InsightStatCard,
  MilestoneChart,
  ModeBalanceChart,
  PublicationFunnel,
  RunSuccessChart,
} from "../components/insights-charts";

const ranges: Array<{ value: InsightsRange; label: string }> = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
  { value: "custom", label: "Custom" },
];

export function InsightsPage() {
  const [filters, setFilters] = useState<InsightsFilters>(defaultInsightsFilters);
  const { data: projects = [] } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectsApi.list,
  });
  const { data, isLoading, isError, refetch, isFetching } = useQuery({
    queryKey: [
      ...queryKeys.insights,
      filters.range,
      filters.projectId,
      filters.startDate,
      filters.endDate,
    ],
    queryFn: () => insightsApi.get(filters),
  });

  const update = (patch: Partial<InsightsFilters>) =>
    setFilters((previous) => ({ ...previous, ...patch }));

  const reset = () => setFilters(defaultInsightsFilters());

  const projectName =
    filters.projectId === "all"
      ? "All projects"
      : projects.find((project) => project.id === filters.projectId)?.title ??
        "Selected project";

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Research insights"
        description="Trends calculated from this workspace's records. Nothing here is estimated or simulated except the clearly marked publication demo."
        actions={
          <Button variant="outline" onClick={reset}>
            <RotateCcw className="size-4" /> Reset filters
          </Button>
        }
      />

      <section
        className="rounded-xl border border-border bg-card p-4 shadow-subtle sm:p-5"
        aria-label="Insight filters"
      >
        <div className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <fieldset className="min-w-0">
              <legend className="mb-1.5 text-[10.5px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
                Date range
              </legend>
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="Date range">
                {ranges.map((range) => (
                  <Button
                    key={range.value}
                    type="button"
                    size="sm"
                    variant={filters.range === range.value ? "default" : "outline"}
                    aria-pressed={filters.range === range.value}
                    onClick={() => update({ range: range.value })}
                  >
                    {range.label}
                  </Button>
                ))}
              </div>
            </fieldset>

            <div className="min-w-0 sm:w-56">
              <label
                htmlFor="insights-project"
                className="mb-1.5 block text-[10.5px] font-medium uppercase tracking-[0.08em] text-muted-foreground"
              >
                Project
              </label>
              <Select
                value={filters.projectId}
                onValueChange={(value) => update({ projectId: value })}
              >
                <SelectTrigger id="insights-project" aria-label="Filter insights by project">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All projects</SelectItem>
                  {projects.map((project) => (
                    <SelectItem key={project.id} value={project.id}>
                      {project.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {filters.range === "custom" && (
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div>
                <label
                  htmlFor="insights-start"
                  className="mb-1.5 block text-[10.5px] font-medium uppercase tracking-[0.08em] text-muted-foreground"
                >
                  Start date
                </label>
                <Input
                  id="insights-start"
                  type="date"
                  value={filters.startDate}
                  max={filters.endDate}
                  onChange={(event) => update({ startDate: event.target.value })}
                  className="w-full sm:w-40"
                />
              </div>
              <div>
                <label
                  htmlFor="insights-end"
                  className="mb-1.5 block text-[10.5px] font-medium uppercase tracking-[0.08em] text-muted-foreground"
                >
                  End date
                </label>
                <Input
                  id="insights-end"
                  type="date"
                  value={filters.endDate}
                  min={filters.startDate}
                  onChange={(event) => update({ endDate: event.target.value })}
                  className="w-full sm:w-40"
                />
              </div>
            </div>
          )}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
          <span className="flex items-center gap-1.5">
            <TrendingUp className="size-3" aria-hidden="true" />
            {data?.window.label ?? "Last 30 days"}
          </span>
          <span aria-hidden="true">·</span>
          <span>{projectName}</span>
          {data?.window.fellBack && (
            <>
              <span aria-hidden="true">·</span>
              <span className="text-amber-700 dark:text-amber-300">
                The custom dates were invalid, so the last 30 days are shown.
              </span>
            </>
          )}
          {isFetching && !isLoading && (
            <>
              <span aria-hidden="true">·</span>
              <span>Refreshing…</span>
            </>
          )}
        </div>
      </section>

      {isLoading || !data ? (
        <div className="space-y-5" aria-busy="true" aria-label="Loading insights">
          <PageHeaderSkeleton />
          <StatGridSkeleton />
          <div className="grid gap-5 xl:grid-cols-3">
            <Skeleton className="h-72 rounded-xl xl:col-span-2" />
            <Skeleton className="h-72 rounded-xl" />
          </div>
        </div>
      ) : isError ? (
        <SectionCard title="Insights could not load">
          <div className="flex flex-col items-center justify-center py-10 text-center">
            <p className="text-[13px] font-medium">Something went wrong reading this workspace.</p>
            <p className="mt-1 max-w-sm text-[12px] text-muted-foreground">
              The demo database is stored in this browser. Try again, or reset the demo data from
              Settings if the problem persists.
            </p>
            <Button className="mt-3" onClick={() => void refetch()}>
              <RefreshCw className="size-4" /> Try again
            </Button>
          </div>
        </SectionCard>
      ) : (
        <>
          {!data.hasData && (
            <div
              role="status"
              className="rounded-xl border border-dashed border-border bg-muted/30 px-5 py-4"
            >
              <p className="text-[13px] font-medium">Not enough data yet for this range.</p>
              <p className="mt-1 text-[12px] text-muted-foreground">
                Try a wider date range, a different project, or log some research time.
              </p>
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <InsightStatCard
              label="Research time"
              metric={data.metrics.researchMinutes}
              icon={Clock}
              accent="teal"
              format="duration"
            />
            <InsightStatCard
              label="Tasks completed"
              metric={data.metrics.completedTasks}
              icon={CheckSquare}
              accent="indigo"
            />
            <InsightStatCard
              label="Experiment runs"
              metric={data.metrics.experimentRuns}
              icon={FlaskConical}
              accent="amber"
            />
            <InsightStatCard
              label="Notebook entries"
              metric={data.metrics.notebookEntries}
              icon={NotebookPen}
              accent="rose"
            />
          </div>

          <div className="grid gap-5 xl:grid-cols-3">
            <SectionCard
              className="xl:col-span-2"
              title="Milestone position"
              description="Current-state view by due date over the next eight weeks. ResearchOS does not record milestone history, so this is not a historical burn-down."
              action={
                <Badge variant="neutral" className="font-normal">
                  Current state
                </Badge>
              }
            >
              <MilestoneChart
                points={data.milestones.points}
                open={data.milestones.open}
                completed={data.milestones.completed}
              />
            </SectionCard>

            <SectionCard
              title="Mode balance"
              description="Logged research time by activity mode in the selected range."
            >
              <ModeBalanceChart slices={data.modeBalance} />
            </SectionCard>
          </div>

          <div className="grid gap-5 xl:grid-cols-3">
            <SectionCard
              className="xl:col-span-2"
              title="Run success rate"
              description="Terminal experiment runs in the selected range. Queued and running work is excluded."
            >
              <RunSuccessChart
                points={data.runSuccess.points}
                succeeded={data.runSuccess.succeeded}
                failed={data.runSuccess.failed}
                rate={data.runSuccess.rate}
              />
            </SectionCard>

            <SectionCard
              title="Publication funnel"
              description="A demo mapping of library reading status."
              action={
                <Badge variant="warning" className="font-normal">
                  Demo
                </Badge>
              }
            >
              <PublicationFunnel stages={data.publicationFunnel.stages} />
            </SectionCard>
          </div>

          <SectionCard
            title="Stalled projects"
            description="Open projects with no recorded research activity for at least 14 days."
            action={
              <Badge variant={data.stalledProjects.length > 0 ? "warning" : "neutral"} className="font-normal">
                {data.stalledProjects.length}
              </Badge>
            }
          >
            {data.stalledProjects.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-center">
                <FolderKanban className="mb-2 size-5 text-muted-foreground" aria-hidden="true" />
                <p className="text-[12.5px] font-medium">No stalled projects.</p>
                <p className="mt-1 text-[11.5px] text-muted-foreground">
                  Every open project has research activity within the last 14 days.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] border-collapse text-left">
                  <caption className="sr-only">
                    Projects with no recorded research activity for at least 14 days.
                  </caption>
                  <thead>
                    <tr className="border-b border-border text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
                      <th scope="col" className="py-2 pr-4 font-medium">Project</th>
                      <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                      <th scope="col" className="py-2 pr-4 font-medium">Last research activity</th>
                      <th scope="col" className="py-2 pr-4 text-right font-medium">Days stalled</th>
                      <th scope="col" className="py-2 text-right font-medium">Open tasks</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.stalledProjects.map((item) => (
                      <tr key={item.project.id} className="border-b border-border/60 last:border-0">
                        <td className="py-2.5 pr-4">
                          <Link
                            to={`/app/projects/${item.project.id}`}
                            className="text-[12.5px] font-medium hover:text-teal-700 hover:underline dark:hover:text-teal-300"
                          >
                            {item.project.title}
                          </Link>
                        </td>
                        <td className="py-2.5 pr-4">
                          <ProjectStatusBadge status={item.project.status} />
                        </td>
                        <td className="py-2.5 pr-4 text-[11.5px] text-muted-foreground">
                          {item.lastActivityAt ? (
                            <span title={formatDate(item.lastActivityAt)}>
                              {fromNow(item.lastActivityAt)}
                            </span>
                          ) : (
                            "No research activity recorded"
                          )}
                        </td>
                        <td className="py-2.5 pr-4 text-right text-[12px] font-semibold tabular-nums">
                          {item.daysSinceActivity}
                        </td>
                        <td className="py-2.5 text-right text-[12px] tabular-nums text-muted-foreground">
                          {formatNumber(item.openTasks)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </SectionCard>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/20 px-4 py-3 text-[11px] text-muted-foreground">
            <span>
              {formatNumber(data.totals.researchMinutes)} minutes logged ·{" "}
              {formatNumber(data.totals.completedTasks)} tasks completed ·{" "}
              {formatNumber(data.totals.runs)} runs ·{" "}
              {formatNumber(data.totals.notebookEntries)} notebook entries
            </span>
            <span>
              Trends compare with the {data.window.days}-day period immediately before this range.
            </span>
          </div>
        </>
      )}
    </div>
  );
}
