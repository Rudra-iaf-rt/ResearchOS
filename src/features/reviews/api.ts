import type {
  Person,
  ReviewRequest,
  ReviewStatus,
  ResearchDatabase,
} from "@/types";
import { uid } from "@/lib/format";
import { logActivity, pushNotification } from "@/services/domain/events";
import { readDb } from "@/services/transport";
import {
  assertWorkspace,
  getCollaborationContext,
  mutateAuthorized,
  resolveReviewArtifact,
} from "@/features/collaboration/access";
import { memberToPerson, reviewStatusMeta, reviewTransitions } from "./lib";

export interface ReviewInput {
  artifactType: ReviewRequest["artifactType"];
  artifactId: string;
  reviewerId: string;
  message: string;
  dueDate?: string | null;
}

function findReviewer(db: ResearchDatabase, reviewerId: string): Person {
  const member = db.members.find(
    (item) =>
      item.workspaceId === db.workspace.id &&
      item.userId === reviewerId &&
      item.status === "active",
  );
  if (!member) throw new Error("Choose an active workspace member as reviewer");
  return memberToPerson(member);
}

function findReview(db: ResearchDatabase, id: string): ReviewRequest {
  const review = db.reviews.find((item) => item.id === id);
  if (!review) throw new Error("Review not found");
  assertWorkspace(db, review.workspaceId);
  return review;
}

function assertReviewerOrOwner(
  identity: { user: { id: string }; role: string },
  review: ReviewRequest,
): void {
  const allowed =
    identity.role === "owner" ||
    identity.user.id === review.reviewer.id ||
    identity.user.id === review.requester.id;
  if (!allowed) {
    throw new Error("Only the reviewer, requester, or workspace owner can update this review");
  }
}

function notify(
  db: ResearchDatabase,
  title: string,
  description: string,
) {
  pushNotification(db, {
    kind: "review",
    title,
    description,
    href: "/app/reviews",
  });
}

export const reviewsApi = {
  list: (): Promise<ReviewRequest[]> =>
    readDb((db) =>
      db.reviews
        .filter((review) => review.workspaceId === db.workspace.id)
        .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)),
    ),

  get: (id: string): Promise<ReviewRequest> =>
    readDb((db) => findReview(db, id)),

  preview: (id: string): Promise<string> =>
    readDb((db) => {
      const review = findReview(db, id);
      return resolveReviewArtifact(db, review.artifactType, review.artifactId)
        .preview;
    }),

  listByArtifact: (
    artifactType: ReviewRequest["artifactType"],
    artifactId: string,
  ): Promise<ReviewRequest[]> =>
    readDb((db) =>
      db.reviews.filter(
        (review) =>
          review.workspaceId === db.workspace.id &&
          review.artifactType === artifactType &&
          review.artifactId === artifactId,
      ),
    ),

  create: async (input: ReviewInput): Promise<ReviewRequest> => {
    const { actor } = await getCollaborationContext();
    const message = input.message.trim();
    if (message.length < 5) throw new Error("Describe what the reviewer should focus on");
    if (!input.artifactId) throw new Error("Choose an artifact to review");
    return mutateAuthorized("review:submit", (db) => {
      const artifact = resolveReviewArtifact(
        db,
        input.artifactType,
        input.artifactId,
      );
      const reviewer = findReviewer(db, input.reviewerId);
      if (reviewer.id === actor.userId) {
        throw new Error("Choose a different reviewer; self-review is not supported");
      }
      const duplicate = db.reviews.find(
        (review) =>
          review.artifactType === input.artifactType &&
          review.artifactId === input.artifactId &&
          review.reviewer.id === reviewer.id &&
          (review.status === "open" || review.status === "in_review"),
      );
      if (duplicate) {
        throw new Error("This reviewer already has an active review for the artifact");
      }
      const requesterMember = db.members.find(
        (member) =>
          member.workspaceId === db.workspace.id && member.userId === actor.userId,
      );
      const requester: Person = requesterMember
        ? memberToPerson(requesterMember)
        : {
            id: actor.userId,
            name: actor.name,
            initials: actor.initials,
            color: db.user.avatarColor,
          };
      const now = new Date().toISOString();
      const review: ReviewRequest = {
        id: uid("review"),
        workspaceId: db.workspace.id,
        artifactType: input.artifactType,
        artifactId: input.artifactId,
        artifactLabel: artifact.label,
        projectId: artifact.projectId,
        requester,
        reviewer,
        message,
        dueDate: input.dueDate ? new Date(input.dueDate).toISOString() : null,
        status: "open",
        createdAt: now,
        updatedAt: now,
        completedAt: null,
      };
      db.reviews.unshift(review);
      logActivity(db, {
        category: "review",
        action: "requested a review",
        target: artifact.label,
        detail: `${reviewer.name} · ${message.slice(0, 120)}`,
        projectId: artifact.projectId,
      });
      notify(
        db,
        "Review requested",
        `${requester.name} requested a review of ${artifact.label}.`,
      );
      return review;
    });
  },

  transition: async (id: string, next: ReviewStatus): Promise<ReviewRequest> => {
    const { identity } = await getCollaborationContext();
    return mutateAuthorized("review:submit", (db) => {
      const review = findReview(db, id);
      assertReviewerOrOwner(identity, review);
      if (!reviewTransitions[review.status].includes(next)) {
        throw new Error(
          `Cannot move a review from ${reviewStatusMeta[review.status].label} to ${reviewStatusMeta[next].label}`,
        );
      }
      const now = new Date().toISOString();
      const previous = review.status;
      review.status = next;
      review.updatedAt = now;
      review.completedAt =
        next === "approved" || next === "changes_requested" ? now : null;
      logActivity(db, {
        category: "review",
        action:
          next === "in_review"
            ? previous === "open"
              ? "started a review"
              : "reopened a review"
            : next === "approved"
              ? "approved an artifact"
              : "requested changes",
        target: review.artifactLabel,
        detail: `${review.reviewer.name} · ${reviewStatusMeta[next].label}`,
        projectId: review.projectId,
      });
      notify(
        db,
        next === "approved"
          ? "Review approved"
          : next === "changes_requested"
            ? "Changes requested"
            : "Review reopened",
        `${review.artifactLabel} is now ${reviewStatusMeta[next].label.toLowerCase()}.`,
      );
      return review;
    });
  },

  start: (id: string) => reviewsApi.transition(id, "in_review"),
  approve: (id: string) => reviewsApi.transition(id, "approved"),
  requestChanges: (id: string) => reviewsApi.transition(id, "changes_requested"),
  reopen: (id: string) => reviewsApi.transition(id, "in_review"),

  remove: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    return mutateAuthorized("artifact:delete", (db) => {
      const review = findReview(db, id);
      if (identity.role !== "owner" && review.requester.id !== identity.user.id) {
        throw new Error("Only the requester or workspace owner can delete a review");
      }
      db.reviews = db.reviews.filter((item) => item.id !== id);
      db.comments = db.comments.filter(
        (comment) =>
          !(comment.artifactType === "review" && comment.artifactId === id),
      );
      logActivity(db, {
        category: "review",
        action: "deleted a review request",
        target: review.artifactLabel,
        projectId: review.projectId,
      });
      return { id };
    });
  },
};
