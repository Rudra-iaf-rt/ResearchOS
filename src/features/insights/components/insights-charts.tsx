import {
  Area,
  AreaChart,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { formatNumber } from "@/lib/format";
import { formatDuration } from "@/features/research-log/lib";
import type {
  InsightsMetric,
  ModeBalanceSlice,
  MilestonePoint,
  PublicationStage,
  RunSuccessPoint,
} from "../lib";

const accentStyles = {
  teal: { icon: "bg-teal-50 text-teal-700 dark:bg-teal-500/10 dark:text-teal-300", line: "#0D9488" },
  indigo: {
    icon: "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300",
    line: "#6366F1",
  },
  amber: {
    icon: "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300",
    line: "#D97706",
  },
  rose: { icon: "bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-300", line: "#E11D48" },
};

export function Sparkline({
  points,
  color,
  label,
}: {
  points: InsightsMetric["sparkline"];
  color: string;
  label: string;
}) {
  const values = points.map((point) => point.value);
  const max = Math.max(...values, 1);
  const width = 132;
  const height = 38;
  const padding = 3;
  const step = points.length > 1 ? (width - padding * 2) / (points.length - 1) : 0;
  const coordinates = points.map((point, index) => {
    const x = padding + index * step;
    const y = height - padding - (point.value / max) * (height - padding * 2);
    return `${x},${y}`;
  });
  const line = coordinates.join(" ");
  const area =
    coordinates.length > 0
      ? `M ${padding},${height - padding} L ${coordinates.join(" L ")} L ${
          padding + (points.length - 1) * step
        },${height - padding} Z`
      : "";

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-9 w-full"
      role="img"
      aria-label={label}
      preserveAspectRatio="none"
    >
      <title>{label}</title>
      {area && <path d={area} fill={color} opacity={0.12} />}
      {line && (
        <polyline
          points={line}
          fill="none"
          stroke={color}
          strokeWidth={1.8}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      )}
    </svg>
  );
}

export function InsightStatCard({
  label,
  metric,
  icon: Icon,
  accent,
  hint,
  format = "number",
}: {
  label: string;
  metric: InsightsMetric;
  icon: LucideIcon;
  accent: keyof typeof accentStyles;
  hint?: string;
  format?: "number" | "duration";
}) {
  const styles = accentStyles[accent];
  const TrendIcon =
    metric.direction === "up"
      ? ArrowUpRight
      : metric.direction === "down"
        ? ArrowDownRight
        : Minus;
  const value =
    format === "duration" ? formatDuration(metric.value) : formatNumber(metric.value);
  const trendLabel =
    metric.changePercent === null
      ? metric.value > 0
        ? "New in this range"
        : "No change"
      : metric.changePercent === 0
        ? "No change"
        : `${metric.changePercent > 0 ? "+" : ""}${Math.round(metric.changePercent)}% vs prior period`;

  return (
    <article
      className="relative overflow-hidden rounded-xl border border-border bg-card p-5 shadow-subtle"
      aria-label={`${label}: ${value}. ${trendLabel}.`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
            {label}
          </p>
          <p className="mt-1.5 text-[26px] font-semibold leading-none tracking-[-0.03em] tabular-nums">
            {value}
          </p>
        </div>
        <span
          className={cn(
            "flex size-9 shrink-0 items-center justify-center rounded-lg",
            styles.icon,
          )}
          aria-hidden="true"
        >
          <Icon className="size-4" />
        </span>
      </div>

      <div className="mt-3 flex items-end justify-between gap-3">
        <div className="min-w-0">
          <span
            className={cn(
              "inline-flex items-center gap-1 text-[11px] font-medium",
              metric.direction === "up"
                ? "text-teal-700 dark:text-teal-300"
                : metric.direction === "down"
                  ? "text-rose-600 dark:text-rose-300"
                  : "text-muted-foreground",
            )}
          >
            <TrendIcon className="size-3" aria-hidden="true" />
            {trendLabel}
          </span>
          <p className="mt-1 truncate text-[10.5px] text-muted-foreground">
            {hint ?? `${formatNumber(metric.previousValue)} in the prior period`}
          </p>
        </div>
        <div className="w-[42%] min-w-[72px] max-w-[132px] shrink-0">
          <Sparkline
            points={metric.sparkline}
            color={styles.line}
            label={`${label} trend for the selected range`}
          />
        </div>
      </div>
    </article>
  );
}

export function ChartEmpty({
  description = "Not enough data yet for this range.",
}: {
  description?: string;
}) {
  return (
    <div className="flex min-h-[190px] flex-col items-center justify-center rounded-lg border border-dashed border-border bg-muted/20 px-5 py-8 text-center">
      <p className="text-[12.5px] font-medium">Not enough data yet for this range.</p>
      <p className="mt-1 max-w-xs text-[11.5px] leading-relaxed text-muted-foreground">
        {description}
      </p>
    </div>
  );
}

export function ModeBalanceChart({ slices }: { slices: ModeBalanceSlice[] }) {
  const total = slices.reduce((sum, slice) => sum + slice.minutes, 0);
  if (total === 0) {
    return (
      <ChartEmpty description="Log research time with a mode to see how your hours are balanced." />
    );
  }

  return (
    <div className="space-y-4">
      <div
        role="img"
        aria-label={`Mode balance: ${slices
          .map((slice) => `${slice.label} ${formatDuration(slice.minutes)}`)
          .join(", ")}`}
      >
        <div className="flex h-3.5 w-full overflow-hidden rounded-full bg-muted">
          {slices.map((slice) => (
            <span
              key={slice.mode}
              className="h-full first:rounded-l-full last:rounded-r-full"
              style={{
                width: `${(slice.minutes / total) * 100}%`,
                backgroundColor: slice.color,
              }}
              title={`${slice.label}: ${formatDuration(slice.minutes)}`}
            />
          ))}
        </div>
      </div>

      <ul className="grid gap-2 sm:grid-cols-2">
        {slices.map((slice) => (
          <li key={slice.mode} className="flex items-center gap-2.5 rounded-lg bg-muted/30 px-2.5 py-2">
            <span
              className="size-2.5 shrink-0 rounded-sm"
              style={{ backgroundColor: slice.color }}
              aria-hidden="true"
            />
            <span className="min-w-0 flex-1 truncate text-[12px] font-medium">
              {slice.label}
            </span>
            <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
              {formatDuration(slice.minutes)} · {slice.entries}{" "}
              {slice.entries === 1 ? "entry" : "entries"}
            </span>
          </li>
        ))}
      </ul>
      <p className="text-[11px] text-muted-foreground">
        Total logged time: <span className="font-medium text-foreground">{formatDuration(total)}</span>
      </p>
    </div>
  );
}

export function MilestoneChart({
  points,
  open,
  completed,
}: {
  points: MilestonePoint[];
  open: number;
  completed: number;
}) {
  if (open + completed === 0) {
    return (
      <ChartEmpty description="Add milestones to a project to see its current due-date position." />
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-[10.5px] text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-amber-500" aria-hidden="true" /> Open by due date
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-teal-500" aria-hidden="true" /> Completed by due date
        </span>
      </div>
      <div
        className="h-[220px] w-full"
        role="img"
        aria-label={`Current-state milestone position over the next eight weeks. ${open} open and ${completed} completed milestones.`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={points} margin={{ top: 10, right: 4, left: -26, bottom: 0 }}>
            <defs>
              <linearGradient id="insightOpenGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#D97706" stopOpacity={0.28} />
                <stop offset="100%" stopColor="#D97706" stopOpacity={0.02} />
              </linearGradient>
              <linearGradient id="insightDoneGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#0D9488" stopOpacity={0.28} />
                <stop offset="100%" stopColor="#0D9488" stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
            <XAxis
              dataKey="label"
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 10.5, fill: "hsl(var(--muted-foreground))" }}
              dy={6}
            />
            <YAxis
              allowDecimals={false}
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 10.5, fill: "hsl(var(--muted-foreground))" }}
              width={34}
            />
            <Tooltip
              contentStyle={{
                borderRadius: 10,
                border: "1px solid hsl(var(--border))",
                background: "hsl(var(--popover))",
                fontSize: 11.5,
                color: "hsl(var(--popover-foreground))",
              }}
            />
            <Area
              type="stepAfter"
              dataKey="open"
              name="Open by due date"
              stackId="milestones"
              stroke="#D97706"
              strokeWidth={2}
              fill="url(#insightOpenGradient)"
            />
            <Area
              type="stepAfter"
              dataKey="completed"
              name="Completed by due date"
              stackId="milestones"
              stroke="#0D9488"
              strokeWidth={2}
              fill="url(#insightDoneGradient)"
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function RunSuccessChart({
  points,
  succeeded,
  failed,
  rate,
}: {
  points: RunSuccessPoint[];
  succeeded: number;
  failed: number;
  rate: number | null;
}) {
  if (succeeded + failed === 0) {
    return (
      <ChartEmpty description="Finish an experiment run to see succeeded and failed outcomes." />
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-[10.5px] text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-teal-500" aria-hidden="true" /> Succeeded
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-rose-500" aria-hidden="true" /> Failed
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-indigo-400" aria-hidden="true" /> Success rate
        </span>
        <span className="ml-auto font-medium text-foreground">
          {rate === null ? "No terminal runs" : `${rate}% success`}
        </span>
      </div>
      <div
        className="h-[220px] w-full"
        role="img"
        aria-label={`Run success rate. ${succeeded} succeeded and ${failed} failed runs.`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ top: 10, right: 4, left: -26, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
            <XAxis
              dataKey="label"
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 10.5, fill: "hsl(var(--muted-foreground))" }}
              dy={6}
            />
            <YAxis
              yAxisId="left"
              allowDecimals={false}
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 10.5, fill: "hsl(var(--muted-foreground))" }}
              width={34}
            />
            <YAxis
              yAxisId="right"
              orientation="right"
              domain={[0, 100]}
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 10.5, fill: "hsl(var(--muted-foreground))" }}
              width={34}
              unit="%"
            />
            <Tooltip
              contentStyle={{
                borderRadius: 10,
                border: "1px solid hsl(var(--border))",
                background: "hsl(var(--popover))",
                fontSize: 11.5,
                color: "hsl(var(--popover-foreground))",
              }}
            />
            <Bar
              yAxisId="left"
              dataKey="succeeded"
              name="Succeeded"
              stackId="runs"
              fill="#0D9488"
              radius={[0, 0, 0, 0]}
              maxBarSize={26}
            />
            <Bar
              yAxisId="left"
              dataKey="failed"
              name="Failed"
              stackId="runs"
              fill="#E11D48"
              radius={[3, 3, 0, 0]}
              maxBarSize={26}
            />
            <Line
              yAxisId="right"
              type="monotone"
              dataKey="rate"
              name="Success rate"
              stroke="#6366F1"
              strokeWidth={2}
              dot={{ r: 2.5, fill: "#6366F1", strokeWidth: 0 }}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function PublicationFunnel({ stages }: { stages: PublicationStage[] }) {
  const saved = stages[0]?.count ?? 0;
  if (saved === 0) {
    return (
      <ChartEmpty description="Add papers to the library to see the demo publication mapping." />
    );
  }
  const max = Math.max(saved, 1);

  return (
    <div className="space-y-3">
      <ul className="space-y-2">
        {stages.map((stage, index) => {
          const width = Math.max((stage.count / max) * 100, stage.count > 0 ? 6 : 0);
          return (
            <li key={stage.stage}>
              <div className="mb-1 flex items-center justify-between gap-2 text-[11.5px]">
                <span className="font-medium">{stage.stage}</span>
                <span className="tabular-nums text-muted-foreground">{stage.count}</span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div
                  className={cn(
                    "h-full rounded-full",
                    index === stages.length - 1 ? "bg-slate-300 dark:bg-slate-600" : "bg-teal-500",
                  )}
                  style={{ width: `${width}%`, opacity: 1 - index * 0.1 }}
                />
              </div>
            </li>
          );
        })}
      </ul>
      <p className="rounded-md bg-amber-50/70 px-2.5 py-2 text-[10.5px] leading-relaxed text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
        Demo mapping of library reading status. Drafted, submitted, and published stay at 0 because
        this demo has no publication workflow records.
      </p>
    </div>
  );
}
