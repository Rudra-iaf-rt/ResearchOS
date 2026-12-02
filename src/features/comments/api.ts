import type {
  Comment,
  CommentAnchor,
  CommentArtifactType,
  ResearchDatabase,
} from "@/types";
import { uid } from "@/lib/format";
import {
  currentPerson,
  logActivity,
  mutateDb,
  pushNotification,
  readDb,
} from "@/services/mock/client";
import {
  assertPermissionFor,
  assertWorkspace,
  commentArtifactExists,
  getCollaborationContext,
} from "@/features/collaboration/access";

export interface CommentInput {
  artifactType: CommentArtifactType;
  artifactId: string;
  body: string;
  anchor?: CommentAnchor | null;
}

function findComment(db: ResearchDatabase, id: string): Comment {
  const comment = db.comments.find((item) => item.id === id);
  if (!comment) throw new Error("Comment not found");
  assertWorkspace(db, comment.workspaceId);
  return comment;
}

function assertArtifact(
  db: ResearchDatabase,
  artifactType: CommentArtifactType,
  artifactId: string,
) {
  if (!commentArtifactExists(db, artifactType, artifactId)) {
    throw new Error("The commented artifact no longer exists");
  }
}

function validateAnchor(
  db: ResearchDatabase,
  artifactType: CommentArtifactType,
  artifactId: string,
  anchor: CommentAnchor | null | undefined,
): CommentAnchor | null {
  if (!anchor) return null;
  if (artifactType !== "notebook") {
    throw new Error("Text anchors are only supported on notebook entries");
  }
  const notebook = db.notebooks.find((item) => item.id === artifactId);
  if (!notebook) throw new Error("Notebook not found");
  if (!notebook.entries.some((entry) => entry.id === anchor.entryId)) {
    throw new Error("The anchored notebook entry no longer exists");
  }
  if (
    !Number.isFinite(anchor.from) ||
    !Number.isFinite(anchor.to) ||
    anchor.from < 0 ||
    anchor.to <= anchor.from
  ) {
    throw new Error("The selected text range is invalid");
  }
  const quote = anchor.quote.trim();
  if (!quote) throw new Error("The selected text is empty");
  return { ...anchor, quote };
}

function notify(
  db: ResearchDatabase,
  kind: "comment" | "mention",
  title: string,
  description: string,
  href?: string,
) {
  pushNotification(db, { kind, title, description, href });
}

export const commentsApi = {
  listByArtifact: (
    artifactType: CommentArtifactType,
    artifactId: string,
  ): Promise<Comment[]> =>
    readDb((db) =>
      db.comments
        .filter(
          (comment) =>
            comment.workspaceId === db.workspace.id &&
            comment.artifactType === artifactType &&
            comment.artifactId === artifactId,
        )
        .sort((a, b) => a.createdAt.localeCompare(b.createdAt)),
    ),

  get: (id: string): Promise<Comment> => readDb((db) => findComment(db, id)),

  create: async (input: CommentInput): Promise<Comment> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:read");
    const body = input.body.trim();
    if (!body) throw new Error("Write a comment before posting");
    return mutateDb((db) => {
      assertArtifact(db, input.artifactType, input.artifactId);
      const anchor = validateAnchor(
        db,
        input.artifactType,
        input.artifactId,
        input.anchor,
      );
      const now = new Date().toISOString();
      const comment: Comment = {
        id: uid("comment"),
        workspaceId: db.workspace.id,
        artifactType: input.artifactType,
        artifactId: input.artifactId,
        parentId: null,
        author: currentPerson(db),
        body,
        anchor,
        resolved: false,
        resolvedBy: null,
        resolvedAt: null,
        createdAt: now,
        updatedAt: now,
      };
      db.comments.push(comment);
      logActivity(db, {
        category: "comment",
        action: anchor ? "commented on selected text" : "added a comment",
        target:
          input.artifactType === "graph_node"
            ? "graph node"
            : input.artifactType === "review"
              ? "review discussion"
              : input.artifactType,
        detail: body.slice(0, 120),
      });
      notify(
        db,
        "comment",
        "New comment",
        `${actor.name} commented on ${input.artifactType.replace("_", " ")}: ${body.slice(0, 90)}`,
      );
      return comment;
    });
  },

  reply: async (parentId: string, bodyInput: string): Promise<Comment> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:read");
    const body = bodyInput.trim();
    if (!body) throw new Error("Write a reply before posting");
    return mutateDb((db) => {
      const parent = findComment(db, parentId);
      const root = parent.parentId
        ? db.comments.find((item) => item.id === parent.parentId) ?? parent
        : parent;
      assertArtifact(db, root.artifactType, root.artifactId);
      const now = new Date().toISOString();
      const reply: Comment = {
        id: uid("comment"),
        workspaceId: db.workspace.id,
        artifactType: root.artifactType,
        artifactId: root.artifactId,
        parentId: root.id,
        author: currentPerson(db),
        body,
        anchor: null,
        resolved: false,
        resolvedBy: null,
        resolvedAt: null,
        createdAt: now,
        updatedAt: now,
      };
      db.comments.push(reply);
      logActivity(db, {
        category: "comment",
        action: "replied to a comment",
        target: root.body.slice(0, 60),
        detail: body.slice(0, 120),
      });
      notify(
        db,
        "comment",
        "New reply",
        `${actor.name} replied: ${body.slice(0, 90)}`,
      );
      return reply;
    });
  },

  update: async (id: string, bodyInput: string): Promise<Comment> => {
    const { identity } = await getCollaborationContext();
    const body = bodyInput.trim();
    if (!body) throw new Error("Write a comment before saving");
    return mutateDb((db) => {
      const comment = findComment(db, id);
      if (identity.role !== "owner" && comment.author.id !== identity.user.id) {
        throw new Error("You can only edit your own comments");
      }
      comment.body = body;
      comment.updatedAt = new Date().toISOString();
      return comment;
    });
  },

  resolve: async (id: string): Promise<Comment> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:read");
    return mutateDb((db) => {
      const comment = findComment(db, id);
      if (comment.parentId) throw new Error("Resolve the thread, not an individual reply");
      if (comment.resolved) return comment;
      comment.resolved = true;
      comment.resolvedBy = identity.user.id;
      comment.resolvedAt = new Date().toISOString();
      comment.updatedAt = comment.resolvedAt;
      logActivity(db, {
        category: "comment",
        action: "resolved a comment thread",
        target: comment.body.slice(0, 60),
      });
      return comment;
    });
  },

  reopen: async (id: string): Promise<Comment> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:read");
    return mutateDb((db) => {
      const comment = findComment(db, id);
      if (comment.parentId) throw new Error("Reopen the thread, not an individual reply");
      if (!comment.resolved) return comment;
      comment.resolved = false;
      comment.resolvedBy = null;
      comment.resolvedAt = null;
      comment.updatedAt = new Date().toISOString();
      logActivity(db, {
        category: "comment",
        action: "reopened a comment thread",
        target: comment.body.slice(0, 60),
      });
      return comment;
    });
  },

  remove: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    return mutateDb((db) => {
      const comment = findComment(db, id);
      if (identity.role !== "owner" && comment.author.id !== identity.user.id) {
        throw new Error("You can only delete your own comments");
      }
      const ids = new Set<string>([id]);
      if (!comment.parentId) {
        db.comments
          .filter((item) => item.parentId === id)
          .forEach((reply) => ids.add(reply.id));
      }
      db.comments = db.comments.filter((item) => !ids.has(item.id));
      logActivity(db, {
        category: "comment",
        action: "deleted a comment",
        target: comment.body.slice(0, 60),
      });
      return { id };
    });
  },
};
