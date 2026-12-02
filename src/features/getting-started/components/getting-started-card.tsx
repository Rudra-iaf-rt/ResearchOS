import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Check,
  Circle,
  RotateCcw,
  Sparkles,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { queryKeys } from "@/lib/query-keys";
import { settingsApi } from "@/features/settings/api";
import { cn } from "@/lib/utils";
import type { GettingStartedState } from "../lib";

function ProgressRing({ percent }: { percent: number }) {
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (percent / 100) * circumference;

  return (
    <div
      className="relative size-[68px] shrink-0"
      role="progressbar"
      aria-valuenow={percent}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={`Getting started progress: ${percent}%`}
    >
      <svg viewBox="0 0 68 68" className="size-full -rotate-90" aria-hidden="true">
        <circle
          cx="34"
          cy="34"
          r={radius}
          fill="none"
          stroke="hsl(var(--border))"
          strokeWidth="5"
        />
        <circle
          cx="34"
          cy="34"
          r={radius}
          fill="none"
          stroke="#0D9488"
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          className="transition-[stroke-dashoffset] duration-500 motion-reduce:transition-none"
        />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[13px] font-semibold tabular-nums">
        {percent}%
      </span>
    </div>
  );
}

export function GettingStartedCard({ state }: { state: GettingStartedState }) {
  const queryClient = useQueryClient();

  const update = useMutation({
    mutationFn: (dismissedAt: string | null) =>
      settingsApi.updatePreferences({ gettingStartedDismissedAt: dismissedAt }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
    },
    onError: () => toast.error("Could not update the getting started checklist"),
  });

  if (state.dismissedAt) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-muted/30 px-4 py-2.5">
        <p className="text-[11.5px] text-muted-foreground">
          Getting started checklist hidden.
        </p>
        <Button
          size="sm"
          variant="ghost"
          className="h-7 gap-1.5 px-2 text-[11.5px]"
          onClick={() => update.mutate(null)}
          disabled={update.isPending}
        >
          <RotateCcw className="size-3" /> Restore checklist
        </Button>
      </div>
    );
  }

  return (
    <section
      className="rounded-xl border border-border bg-card p-5 shadow-subtle"
      aria-labelledby="getting-started-title"
    >
      <div className="flex items-start gap-4">
        <ProgressRing percent={state.percent} />
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h2
                id="getting-started-title"
                className="flex items-center gap-1.5 text-[14px] font-semibold tracking-[-0.01em]"
              >
                <Sparkles className="size-4 text-teal-600 dark:text-teal-300" aria-hidden="true" />
                Getting started
              </h2>
              <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                {state.allDone
                  ? "Every step is complete. This checklist is derived from your real workspace records."
                  : `${state.completed} of ${state.total} steps complete. Each step checks a real record in this workspace.`}
              </p>
            </div>
            <Button
              type="button"
              size="icon"
              variant="ghost"
              className="size-7 shrink-0 text-muted-foreground"
              aria-label="Dismiss getting started checklist"
              onClick={() => update.mutate(new Date().toISOString())}
              disabled={update.isPending}
            >
              <X className="size-3.5" />
            </Button>
          </div>

          <ul className="mt-3 grid gap-1.5 sm:grid-cols-2 xl:grid-cols-1">
            {state.steps.map((step) => (
              <li key={step.id}>
                <Link
                  to={step.href}
                  className={cn(
                    "group flex items-start gap-2 rounded-lg px-2 py-1.5 transition-colors",
                    step.completed
                      ? "text-muted-foreground hover:bg-muted/40"
                      : "hover:bg-muted/50",
                  )}
                >
                  <span
                    className={cn(
                      "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border",
                      step.completed
                        ? "border-teal-500 bg-teal-500 text-white dark:border-teal-400 dark:bg-teal-400 dark:text-slate-900"
                        : "border-border text-transparent",
                    )}
                    aria-hidden="true"
                  >
                    {step.completed ? (
                      <Check className="size-2.5" strokeWidth={3} />
                    ) : (
                      <Circle className="size-2.5" />
                    )}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span
                      className={cn(
                        "block text-[12px] font-medium leading-snug",
                        step.completed && "line-through decoration-border",
                      )}
                    >
                      {step.label}
                    </span>
                    <span className="mt-0.5 block text-[10.5px] leading-snug text-muted-foreground">
                      {step.description}
                    </span>
                  </span>
                  <span className="sr-only">
                    {step.completed ? "Completed" : "Not completed"}
                  </span>
                  {!step.completed && (
                    <ArrowRight className="mt-0.5 size-3 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
                  )}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
