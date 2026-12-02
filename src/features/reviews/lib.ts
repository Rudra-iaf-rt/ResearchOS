import type {
  Person,
  ReviewRequest,
  ReviewStatus,
  WorkspaceMember,
} from "@/types";

export const reviewStatusMeta: Record<
  ReviewStatus,
  { label: string; tone: "info" | "warning" | "success" | "danger" | "neutral" }
> = {
  open: { label: "Open", tone: "info" },
  in_review: { label: "In review", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
  changes_requested: { label: "Changes requested", tone: "danger" },
};

export const reviewTransitions: Record<ReviewStatus, ReviewStatus[]> = {
  open: ["in_review"],
  in_review: ["approved", "changes_requested"],
  approved: ["in_review"],
  changes_requested: ["in_review"],
};

export const reviewTabs = [
  { value: "assigned", label: "Assigned to me" },
  { value: "requested", label: "Requested by me" },
  { value: "completed", label: "Completed" },
] as const;

export type ReviewTab = (typeof reviewTabs)[number]["value"];

export function filterReviews(
  reviews: ReviewRequest[],
  tab: ReviewTab,
  currentUserId: string,
): ReviewRequest[] {
  const completed = (review: ReviewRequest) =>
    review.status === "approved" || review.status === "changes_requested";
  if (tab === "completed") return reviews.filter(completed);
  if (tab === "assigned") {
    return reviews.filter(
      (review) => review.reviewer.id === currentUserId && !completed(review),
    );
  }
  return reviews.filter(
    (review) => review.requester.id === currentUserId && !completed(review),
  );
}

export function canActOnReview(
  review: ReviewRequest,
  currentUserId: string,
  isWorkspaceOwner: boolean,
): boolean {
  if (isWorkspaceOwner) return true;
  return review.reviewer.id === currentUserId || review.requester.id === currentUserId;
}

export function memberToPerson(member: WorkspaceMember): Person {
  return {
    id: member.userId,
    name: member.name,
    initials: member.initials,
    role: member.role,
    color: member.avatarColor,
  };
}
