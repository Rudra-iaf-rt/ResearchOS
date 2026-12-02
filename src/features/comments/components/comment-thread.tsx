import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CornerDownRight,
  Loader2,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/input";
import { PersonAvatar } from "@/components/shared/avatar-group";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { fromNow } from "@/lib/format";
import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { commentsApi } from "../api";
import { commentSchema } from "@/features/collaboration/schema";
import type { AnchorCheck, CommentThread as CommentThreadData } from "../lib";
import type { Comment } from "@/types";

interface CommentThreadProps {
  thread: CommentThreadData;
  currentUserId: string;
  canModerate?: boolean;
  anchorCheck?: AnchorCheck | null;
  className?: string;
}

export function CommentThread({
  thread,
  currentUserId,
  canModerate = false,
  anchorCheck,
  className,
}: CommentThreadProps) {
  const queryClient = useQueryClient();
  const [replying, setReplying] = useState(false);
  const [replyBody, setReplyBody] = useState("");
  const [replyError, setReplyError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Comment | null>(null);

  const root = thread.root;
  const resolved = root.resolved;
  const canDelete = (comment: Comment) =>
    canModerate || comment.author.id === currentUserId;

  const invalidate = () => {
    void queryClient.invalidateQueries({
      queryKey: queryKeys.comments(root.artifactType, root.artifactId),
    });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

  const replyMutation = useMutation({
    mutationFn: (body: string) => commentsApi.reply(root.id, body),
    onSuccess: () => {
      setReplyBody("");
      setReplying(false);
      setReplyError(null);
      toast.success("Reply posted");
      invalidate();
    },
    onError: (error: Error) => setReplyError(error.message),
  });

  const resolveMutation = useMutation({
    mutationFn: () => commentsApi.resolve(root.id),
    onSuccess: () => {
      toast.success("Thread resolved");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not resolve thread", { description: error.message }),
  });

  const reopenMutation = useMutation({
    mutationFn: () => commentsApi.reopen(root.id),
    onSuccess: () => {
      toast.success("Thread reopened");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not reopen thread", { description: error.message }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => commentsApi.remove(id),
    onSuccess: () => {
      setDeleting(null);
      toast.success("Comment deleted");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not delete comment", { description: error.message }),
  });

  const submitReply = () => {
    const parsed = commentSchema.safeParse({ body: replyBody });
    if (!parsed.success) {
      setReplyError(parsed.error.issues[0]?.message ?? "Write a reply.");
      return;
    }
    replyMutation.mutate(parsed.data.body);
  };

  return (
    <article
      className={cn(
        "rounded-xl border border-border bg-card p-3 shadow-subtle",
        resolved && "bg-muted/30",
        className,
      )}
      aria-label={`Comment thread by ${root.author.name}`}
    >
      <header className="flex items-start gap-2.5">
        <PersonAvatar person={root.author} className="size-7 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-[12.5px] font-semibold">{root.author.name}</span>
            <span className="text-[10.5px] text-muted-foreground">
              {fromNow(root.createdAt)}
            </span>
            {resolved && <Badge variant="success">Resolved</Badge>}
            {thread.replies.length > 0 && (
              <Badge variant="outline">
                {thread.replies.length}{" "}
                {thread.replies.length === 1 ? "reply" : "replies"}
              </Badge>
            )}
          </div>
          {root.anchor && (
            <div className="mt-1.5 rounded-md border-l-2 border-teal-400 bg-teal-50/60 px-2 py-1 dark:bg-teal-500/10">
              <p className="line-clamp-2 text-[11px] italic text-muted-foreground">
                “{root.anchor.quote}”
              </p>
            </div>
          )}
          {anchorCheck?.stale && (
            <p className="mt-1.5 flex items-start gap-1.5 rounded-md bg-amber-50 px-2 py-1 text-[10.5px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 size-3 shrink-0" />
              The original text changed. This comment is not reattached to
              different text.
            </p>
          )}
          <p className="mt-1.5 whitespace-pre-wrap text-[12.5px] leading-relaxed">
            {root.body}
          </p>
        </div>
      </header>

      {thread.replies.length > 0 && (
        <ol className="mt-2.5 space-y-2 border-l border-border pl-3">
          {thread.replies.map((reply) => (
            <li key={reply.id} className="flex items-start gap-2">
              <CornerDownRight
                className="mt-1 size-3 shrink-0 text-muted-foreground"
                aria-hidden="true"
              />
              <PersonAvatar person={reply.author} className="size-6 shrink-0" />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span className="text-[11.5px] font-semibold">
                    {reply.author.name}
                  </span>
                  <span className="text-[10px] text-muted-foreground">
                    {fromNow(reply.createdAt)}
                  </span>
                </div>
                <p className="whitespace-pre-wrap text-[12px] leading-relaxed text-foreground/90">
                  {reply.body}
                </p>
              </div>
              {canDelete(reply) && (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  className="size-6"
                  onClick={() => setDeleting(reply)}
                  aria-label={`Delete reply by ${reply.author.name}`}
                >
                  <Trash2 className="size-3" />
                </Button>
              )}
            </li>
          ))}
        </ol>
      )}

      {replying && (
        <div className="mt-2.5 space-y-1.5 pl-9">
          <Textarea
            value={replyBody}
            onChange={(event) => {
              setReplyBody(event.target.value);
              setReplyError(null);
            }}
            placeholder="Write a reply…"
            aria-label="Reply"
            className="min-h-[64px] text-[12px]"
            autoFocus
          />
          {replyError && (
            <p className="text-[11px] font-medium text-destructive">{replyError}</p>
          )}
          <div className="flex gap-2">
            <Button
              size="sm"
              onClick={submitReply}
              disabled={replyMutation.isPending}
            >
              {replyMutation.isPending && <Loader2 className="animate-spin" />}
              Reply
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setReplying(false);
                setReplyBody("");
                setReplyError(null);
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      <footer className="mt-2.5 flex flex-wrap items-center gap-1 border-t border-border pt-2">
        <Button
          variant="ghost"
          size="sm"
          className="h-7 text-[11px]"
          onClick={() => setReplying((value) => !value)}
        >
          Reply
        </Button>
        {resolved ? (
          <Button
            variant="ghost"
            size="sm"
            className="h-7 text-[11px]"
            onClick={() => reopenMutation.mutate()}
            disabled={reopenMutation.isPending}
          >
            <RotateCcw className="size-3" /> Reopen
          </Button>
        ) : (
          <Button
            variant="ghost"
            size="sm"
            className="h-7 text-[11px]"
            onClick={() => resolveMutation.mutate()}
            disabled={resolveMutation.isPending}
          >
            <Check className="size-3" /> Resolve
          </Button>
        )}
        {canDelete(root) && (
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto h-7 text-[11px] text-muted-foreground"
            onClick={() => setDeleting(root)}
          >
            <Trash2 className="size-3" /> Delete
          </Button>
        )}
      </footer>

      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(next) => {
          if (!next) setDeleting(null);
        }}
        title="Delete this comment?"
        description={
          deleting?.parentId
            ? "The reply will be removed permanently."
            : "The comment and its replies will be removed permanently."
        }
        confirmLabel="Delete comment"
        onConfirm={async () => {
          if (deleting) await deleteMutation.mutateAsync(deleting.id);
        }}
      />
    </article>
  );
}
