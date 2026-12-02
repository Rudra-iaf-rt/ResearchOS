import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  ExternalLink,
  FileText,
  Loader2,
  MessageSquare,
  RotateCcw,
  ShieldCheck,
  X,
} from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { PersonAvatar } from "@/components/shared/avatar-group";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { formatDate, fromNow } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { reviewsApi } from "../api";
import { canActOnReview, reviewStatusMeta } from "../lib";
import { ReviewStatusBadge } from "./review-row";
import { CommentLayer } from "@/features/comments/components/comment-layer";
import type { ReviewRequest } from "@/types";
import { useState } from "react";

type ConfirmedAction = "approve" | "changes" | "reopen" | null;

const actionCopy: Record<
  Exclude<ConfirmedAction, null>,
  { title: string; description: string; confirmLabel: string; destructive: boolean }
> = {
  approve: {
    title: "Approve this artifact?",
    description:
      "Approving marks the review complete and records an activity event and notification.",
    confirmLabel: "Approve",
    destructive: false,
  },
  changes: {
    title: "Request changes?",
    description:
      "The requester will see that changes are required. You can reopen the review later.",
    confirmLabel: "Request changes",
    destructive: true,
  },
  reopen: {
    title: "Reopen this review?",
    description:
      "The review returns to In review so it can be discussed and decided again.",
    confirmLabel: "Reopen review",
    destructive: false,
  },
};

export function ReviewSidePanel({
  review,
  open,
  onOpenChange,
  currentUserId,
  isWorkspaceOwner,
  projectName,
}: {
  review: ReviewRequest | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  currentUserId: string;
  isWorkspaceOwner: boolean;
  projectName: string;
}) {
  const queryClient = useQueryClient();
  const [confirmed, setConfirmed] = useState<ConfirmedAction>(null);

  const { data: preview, isLoading: previewLoading } = useQuery({
    queryKey: [...queryKeys.review(review?.id ?? "none"), "preview"],
    queryFn: () => reviewsApi.preview(review!.id),
    enabled: Boolean(review && open),
  });

  const transition = useMutation({
    mutationFn: ({
      id,
      action,
    }: {
      id: string;
      action: "start" | "approve" | "changes" | "reopen";
    }) => {
      if (action === "start") return reviewsApi.start(id);
      if (action === "approve") return reviewsApi.approve(id);
      if (action === "changes") return reviewsApi.requestChanges(id);
      return reviewsApi.reopen(id);
    },
    onSuccess: (updated) => {
      setConfirmed(null);
      toast.success(
        `Review ${reviewStatusMeta[updated.status].label.toLowerCase()}`,
        { description: updated.artifactLabel },
      );
      void queryClient.invalidateQueries({ queryKey: queryKeys.reviews });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    },
    onError: (error: Error) => {
      toast.error("Could not update review", { description: error.message });
    },
  });

  if (!review) return null;

  const canAct = canActOnReview(review, currentUserId, isWorkspaceOwner);
  const copy = confirmed ? actionCopy[confirmed] : null;

  return (
    <>
      <Sheet open={open} onOpenChange={onOpenChange}>
        <SheetContent className="flex w-full flex-col overflow-y-auto sm:max-w-lg">
          <SheetHeader>
            <div className="flex items-center gap-2">
              <Badge variant="outline" className="capitalize">
                {review.artifactType}
              </Badge>
              <ReviewStatusBadge status={review.status} />
            </div>
            <SheetTitle className="pr-6 leading-snug">
              {review.artifactLabel}
            </SheetTitle>
            <SheetDescription>
              {projectName} · requested {formatDate(review.createdAt)} · updated{" "}
              {fromNow(review.updatedAt)}
            </SheetDescription>
          </SheetHeader>

          <div className="mt-5 space-y-5">
            <section aria-label="Participants" className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-lg border border-border p-2.5">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Requester
                </p>
                <div className="mt-1.5 flex items-center gap-2">
                  <PersonAvatar person={review.requester} className="size-7" />
                  <div className="min-w-0">
                    <p className="truncate text-[12px] font-medium">
                      {review.requester.name}
                    </p>
                    <p className="truncate text-[10.5px] text-muted-foreground">
                      {review.requester.role}
                    </p>
                  </div>
                </div>
              </div>
              <div className="rounded-lg border border-border p-2.5">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Reviewer
                </p>
                <div className="mt-1.5 flex items-center gap-2">
                  <PersonAvatar person={review.reviewer} className="size-7" />
                  <div className="min-w-0">
                    <p className="truncate text-[12px] font-medium">
                      {review.reviewer.name}
                    </p>
                    <p className="truncate text-[10.5px] text-muted-foreground">
                      {review.reviewer.role}
                    </p>
                  </div>
                </div>
              </div>
            </section>

            <section aria-label="Request message">
              <h3 className="text-[12px] font-semibold">Request message</h3>
              <p className="mt-1 whitespace-pre-wrap rounded-lg bg-muted/40 px-3 py-2 text-[12.5px] leading-relaxed">
                {review.message}
              </p>
              {review.dueDate && (
                <p className="mt-1.5 text-[11px] text-muted-foreground">
                  Due {formatDate(review.dueDate, "MMM d, yyyy")} · local reminder
                  only
                </p>
              )}
            </section>

            <section aria-label="Artifact preview">
              <div className="mb-1 flex items-center justify-between">
                <h3 className="flex items-center gap-1.5 text-[12px] font-semibold">
                  <FileText className="size-3.5 text-muted-foreground" />
                  Read-only preview
                </h3>
                <Button variant="link" size="sm" className="h-6 px-0 text-[11px]" asChild>
                  <Link
                    to={
                      review.artifactType === "project"
                        ? `/app/projects/${review.artifactId}`
                        : review.artifactType === "notebook"
                          ? `/app/notebooks/${review.artifactId}`
                          : review.artifactType === "experiment"
                            ? `/app/experiments/${review.artifactId}`
                            : `/app/decisions?focus=${review.artifactId}`
                    }
                  >
                    Open artifact <ExternalLink className="size-3" />
                  </Link>
                </Button>
              </div>
              {previewLoading ? (
                <div className="space-y-1.5">
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-3 w-11/12" />
                  <Skeleton className="h-3 w-9/12" />
                </div>
              ) : (
                <pre className="max-h-48 overflow-y-auto whitespace-pre-wrap rounded-lg border border-border bg-muted/20 px-3 py-2 font-sans text-[11.5px] leading-relaxed text-muted-foreground scrollbar-thin">
                  {preview || "No preview available."}
                </pre>
              )}
            </section>

            <section aria-label="Review actions">
              <h3 className="mb-2 text-[12px] font-semibold">Actions</h3>
              {!canAct ? (
                <p className="rounded-lg border border-border px-3 py-2 text-[11.5px] text-muted-foreground">
                  Only the reviewer, requester, or workspace owner can update
                  this review.
                </p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {review.status === "open" && (
                    <Button
                      size="sm"
                      onClick={() =>
                        transition.mutate({ id: review.id, action: "start" })
                      }
                      disabled={transition.isPending}
                    >
                      {transition.isPending ? (
                        <Loader2 className="animate-spin" />
                      ) : (
                        <MessageSquare />
                      )}
                      Start review
                    </Button>
                  )}
                  {review.status === "in_review" && (
                    <>
                      <Button
                        size="sm"
                        onClick={() => setConfirmed("approve")}
                      >
                        <Check /> Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setConfirmed("changes")}
                      >
                        <X /> Request changes
                      </Button>
                    </>
                  )}
                  {(review.status === "approved" ||
                    review.status === "changes_requested") && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setConfirmed("reopen")}
                    >
                      <RotateCcw /> Reopen review
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    asChild
                    className="ml-auto"
                  >
                    <a href="#review-comments">
                      <MessageSquare /> Comment
                    </a>
                  </Button>
                </div>
              )}
            </section>

            <section id="review-comments" aria-label="Review comments">
              <CommentLayer
                artifactType="review"
                artifactId={review.id}
                title="Review discussion"
                description="Threaded comments attached to this review."
                emptyDescription="No discussion yet. Add the first review comment."
              />
            </section>

            <p className="flex items-start gap-1.5 rounded-lg border border-border bg-muted/20 px-3 py-2 text-[10.5px] text-muted-foreground">
              <ShieldCheck className="mt-0.5 size-3 shrink-0" />
              Review decisions are local demo records. They do not represent
              simultaneous multi-user approvals.
            </p>
          </div>
        </SheetContent>
      </Sheet>

      <ConfirmDialog
        open={Boolean(confirmed)}
        onOpenChange={(next) => {
          if (!next) setConfirmed(null);
        }}
        title={copy?.title ?? "Confirm"}
        description={copy?.description ?? ""}
        confirmLabel={copy?.confirmLabel}
        destructive={copy?.destructive ?? false}
        onConfirm={async () => {
          if (confirmed) {
            await transition.mutateAsync({ id: review.id, action: confirmed });
          }
        }}
      />
    </>
  );
}
