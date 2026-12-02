import type { Comment, CommentAnchor } from "@/types";

export interface CommentThread {
  root: Comment;
  replies: Comment[];
}

export function groupComments(comments: Comment[]): CommentThread[] {
  const roots = comments
    .filter((comment) => !comment.parentId)
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt));
  const replies = comments.filter((comment) => comment.parentId);
  return roots.map((root) => ({
    root,
    replies: replies
      .filter((reply) => reply.parentId === root.id)
      .sort((a, b) => a.createdAt.localeCompare(b.createdAt)),
  }));
}

export function normalizeWhitespace(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

export interface AnchorCheck {
  stale: boolean;
  reason?: "different-entry" | "out-of-range" | "text-changed";
}

/**
 * Validate a stored TipTap anchor against the current entry. A mismatch is
 * reported as stale; the comment is never silently reattached elsewhere.
 */
export function checkAnchor(
  anchor: CommentAnchor,
  entryId: string | undefined,
  docText: string,
): AnchorCheck {
  if (!entryId || anchor.entryId !== entryId) {
    return { stale: true, reason: "different-entry" };
  }
  if (anchor.from < 0 || anchor.to > docText.length || anchor.to <= anchor.from) {
    return { stale: true, reason: "out-of-range" };
  }
  const current = normalizeWhitespace(docText.slice(anchor.from, anchor.to));
  if (current !== normalizeWhitespace(anchor.quote)) {
    return { stale: true, reason: "text-changed" };
  }
  return { stale: false };
}

export function anchorFromSelection(
  entryId: string,
  from: number,
  to: number,
  quote: string,
): CommentAnchor {
  return {
    entryId,
    from,
    to,
    quote: normalizeWhitespace(quote),
  };
}

export function threadResolved(thread: CommentThread): boolean {
  return thread.root.resolved;
}

export function unresolvedCount(comments: Comment[]): number {
  return comments.filter((comment) => !comment.parentId && !comment.resolved).length;
}
