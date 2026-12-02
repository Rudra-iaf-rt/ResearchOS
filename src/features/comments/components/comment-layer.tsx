import { useMemo } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, MessageSquare, Send, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { useIdentity } from "@/services/identity/use-identity";
import { commentsApi } from "../api";
import {
  checkAnchor as defaultCheckAnchor,
  groupComments,
  unresolvedCount,
  type AnchorCheck,
} from "../lib";
import { CommentThread } from "./comment-thread";
import {
  commentSchema,
  type CommentValues,
} from "@/features/collaboration/schema";
import type { CommentAnchor, CommentArtifactType } from "@/types";

export interface CommentLayerProps {
  artifactType: CommentArtifactType;
  artifactId: string;
  title?: string;
  description?: string;
  className?: string;
  /** A newly selected notebook range waiting to be attached to a comment. */
  pendingAnchor?: CommentAnchor | null;
  onAnchorCleared?: () => void;
  /**
   * Return an anchor check, or null when the anchor cannot be validated in the
   * current view. Comments are never reattached to different text.
   */
  anchorValidator?: (anchor: CommentAnchor) => AnchorCheck | null;
  /** Document text used by the default validator when no editor is available. */
  entryId?: string;
  docText?: string;
  emptyDescription?: string;
  autoFocusComposer?: boolean;
}

export function CommentLayer({
  artifactType,
  artifactId,
  title = "Comments",
  description,
  className,
  pendingAnchor,
  onAnchorCleared,
  anchorValidator,
  entryId,
  docText,
  emptyDescription = "No comments yet. Start a discussion on this artifact.",
  autoFocusComposer = false,
}: CommentLayerProps) {
  const queryClient = useQueryClient();
  const { data: identity } = useIdentity();
  const currentUserId = identity?.user.id ?? "";
  const canModerate =
    identity?.role === "owner" || identity?.role === "admin";

  const commentsKey = queryKeys.comments(artifactType, artifactId);

  const {
    data: comments = [],
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: commentsKey,
    queryFn: () => commentsApi.listByArtifact(artifactType, artifactId),
  });

  const threads = useMemo(() => groupComments(comments), [comments]);
  const openThreads = unresolvedCount(comments);

  const form = useForm<CommentValues>({
    resolver: zodResolver(commentSchema),
    defaultValues: { body: "" },
  });

  const createMutation = useMutation({
    mutationFn: (values: CommentValues) =>
      commentsApi.create({
        artifactType,
        artifactId,
        body: values.body,
        anchor: pendingAnchor ?? null,
      }),
    onSuccess: () => {
      form.reset({ body: "" });
      onAnchorCleared?.();
      toast.success("Comment posted");
      void queryClient.invalidateQueries({ queryKey: commentsKey });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    },
    onError: (error: Error) => {
      toast.error("Could not post comment", { description: error.message });
    },
  });

  const resolveAnchor = (anchor: CommentAnchor): AnchorCheck | null => {
    if (anchorValidator) return anchorValidator(anchor);
    if (!docText || !entryId) return null;
    return defaultCheckAnchor(anchor, entryId, docText);
  };

  return (
    <section
      className={cn("space-y-3", className)}
      aria-label={title}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="flex items-center gap-1.5 text-[13px] font-semibold">
            <MessageSquare className="size-3.5 text-muted-foreground" />
            {title}
          </h3>
          {description && (
            <p className="mt-0.5 text-[11.5px] text-muted-foreground">
              {description}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {openThreads > 0 && <Badge variant="warning">{openThreads} open</Badge>}
          <Badge variant="outline">{comments.length}</Badge>
        </div>
      </div>

      <form
        onSubmit={form.handleSubmit((values) => createMutation.mutate(values))}
        className="rounded-xl border border-border bg-muted/20 p-2.5"
        aria-label="Add a comment"
      >
        {pendingAnchor && (
          <div className="mb-2 flex items-start gap-2 rounded-md border border-teal-200 bg-teal-50/70 px-2 py-1.5 dark:border-teal-500/30 dark:bg-teal-500/10">
            <p className="line-clamp-2 min-w-0 flex-1 text-[10.5px] italic text-muted-foreground">
              Commenting on “{pendingAnchor.quote}”
            </p>
            <button
              type="button"
              onClick={onAnchorCleared}
              className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
              aria-label="Clear selected text anchor"
            >
              <X className="size-3" />
            </button>
          </div>
        )}
        <Textarea
          {...form.register("body")}
          placeholder={
            pendingAnchor
              ? "Comment on the selected text…"
              : "Add a comment or ask a question…"
          }
          aria-label="Comment"
          className="min-h-[70px] border-0 bg-transparent px-1 py-1 text-[12.5px] shadow-none focus-visible:ring-0"
          autoFocus={autoFocusComposer || Boolean(pendingAnchor)}
        />
        {form.formState.errors.body && (
          <p className="px-1 text-[11px] font-medium text-destructive">
            {form.formState.errors.body.message}
          </p>
        )}
        <div className="mt-1.5 flex items-center justify-between gap-2 px-1">
          <p className="text-[10px] text-muted-foreground">
            Local demo · visible only in this browser
          </p>
          <Button
            type="submit"
            size="sm"
            className="h-7 text-[11.5px]"
            disabled={createMutation.isPending}
          >
            {createMutation.isPending ? (
              <Loader2 className="animate-spin" />
            ) : (
              <Send className="size-3" />
            )}
            Comment
          </Button>
        </div>
      </form>

      {isLoading ? (
        <div className="space-y-2">
          {[0, 1].map((index) => (
            <Skeleton key={index} className="h-24 w-full rounded-xl" />
          ))}
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-3 py-4 text-center">
          <p className="text-[12px] font-medium text-destructive">
            Comments could not be loaded.
          </p>
          <Button
            variant="outline"
            size="sm"
            className="mt-2"
            onClick={() => void refetch()}
          >
            Retry
          </Button>
        </div>
      ) : threads.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
          {emptyDescription}
        </p>
      ) : (
        <ol className="space-y-2.5">
          {threads.map((thread) => (
            <li key={thread.root.id}>
              <CommentThread
                thread={thread}
                currentUserId={currentUserId}
                canModerate={canModerate}
                anchorCheck={
                  thread.root.anchor ? resolveAnchor(thread.root.anchor) : null
                }
              />
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
