import { CalendarClock, ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { PersonAvatar } from "@/components/shared/avatar-group";
import { formatDate, fromNow } from "@/lib/format";
import { cn } from "@/lib/utils";
import { reviewStatusMeta } from "../lib";
import type { ReviewRequest } from "@/types";

export function ReviewStatusBadge({ status }: { status: ReviewRequest["status"] }) {
  const meta = reviewStatusMeta[status];
  return (
    <Badge variant={meta.tone}>
      <span className="size-1.5 rounded-full bg-current opacity-80" aria-hidden="true" />
      {meta.label}
    </Badge>
  );
}

export function ReviewRow({
  review,
  projectName,
  onOpen,
  selected,
}: {
  review: ReviewRequest;
  projectName: string;
  onOpen: () => void;
  selected?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-current={selected ? "true" : undefined}
      className={cn(
        "group flex w-full flex-col gap-2 rounded-xl border border-border bg-card p-3.5 text-left shadow-subtle transition-colors hover:border-teal-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:hover:border-teal-500/40",
        selected && "border-teal-300 bg-teal-50/40 dark:border-teal-500/40 dark:bg-teal-500/5",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-[13.5px] font-semibold leading-snug group-hover:text-teal-800 dark:group-hover:text-teal-300">
            {review.artifactLabel}
          </p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10.5px] text-muted-foreground">
            <span className="capitalize">{review.artifactType}</span>
            <span aria-hidden="true">·</span>
            <span className="truncate">{projectName}</span>
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <ReviewStatusBadge status={review.status} />
          <ChevronRight className="size-3.5 text-muted-foreground" />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[10.5px] text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <PersonAvatar person={review.requester} className="size-4 border-0" />
          {review.requester.name}
          <span aria-hidden="true">→</span>
          <PersonAvatar person={review.reviewer} className="size-4 border-0" />
          {review.reviewer.name}
        </span>
        <span className="flex items-center gap-1">
          <CalendarClock className="size-3" />
          Requested {formatDate(review.createdAt, "MMM d")}
        </span>
        <span>Updated {fromNow(review.updatedAt)}</span>
        {review.dueDate && (
          <span className="rounded-full bg-muted px-1.5 py-0.5">
            Due {formatDate(review.dueDate, "MMM d")}
          </span>
        )}
      </div>
    </button>
  );
}
