import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ClipboardCheck, Inbox, Loader2, Send } from "lucide-react";
import { PageHeader } from "@/components/shared/page-header";
import { EmptyState } from "@/components/shared/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import { queryKeys } from "@/lib/query-keys";
import { useIdentity } from "@/services/identity/use-identity";
import { reviewsApi } from "../api";
import { filterReviews, reviewTabs, type ReviewTab } from "../lib";
import { ReviewRow } from "../components/review-row";
import { ReviewSidePanel } from "../components/review-side-panel";
import { projectsApi } from "@/features/projects/api";
import type { ReviewRequest } from "@/types";

const emptyCopy: Record<
  ReviewTab,
  { title: string; description: string; icon: typeof Inbox }
> = {
  assigned: {
    title: "No reviews assigned to you",
    description:
      "When a teammate requests your review on a notebook, experiment, or decision, it appears here.",
    icon: Inbox,
  },
  requested: {
    title: "You have not requested a review",
    description:
      "Open a notebook or experiment and choose Request review to start a review workflow.",
    icon: Send,
  },
  completed: {
    title: "No completed reviews",
    description:
      "Approved artifacts and reviews with requested changes are archived here.",
    icon: ClipboardCheck,
  },
};

export function ReviewsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const focusId = searchParams.get("review");
  const [selected, setSelected] = useState<ReviewRequest | null>(null);
  const { data: identity } = useIdentity();
  const currentUserId = identity?.user.id ?? "";
  const isOwner = identity?.role === "owner";

  const { data: reviews = [], isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.reviews,
    queryFn: reviewsApi.list,
  });
  const { data: projects = [] } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectsApi.list,
  });

  const projectNames = useMemo(
    () => new Map(projects.map((project) => [project.id, project.title])),
    [projects],
  );

  const activeReview = selected
    ? reviews.find((review) => review.id === selected.id) ?? selected
    : focusId
      ? reviews.find((review) => review.id === focusId) ?? null
      : null;

  const openReview = (review: ReviewRequest) => {
    setSelected(review);
    setSearchParams(
      (params) => {
        params.set("review", review.id);
        return params;
      },
      { replace: true },
    );
  };

  const counts = useMemo(
    () => ({
      assigned: filterReviews(reviews, "assigned", currentUserId).length,
      requested: filterReviews(reviews, "requested", currentUserId).length,
      completed: filterReviews(reviews, "completed", currentUserId).length,
    }),
    [reviews, currentUserId],
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Collaboration"
        title="Reviews"
        description="Request, discuss, and decide on research artifacts. Review records are local demo data and do not represent real-time multi-user collaboration."
        actions={
          <Badge variant="teal" className="h-6">
            Demo workflow · local only
          </Badge>
        }
      />

      <Tabs defaultValue="assigned" className="min-w-0">
        <TabsList className="grid w-full max-w-md grid-cols-3">
          {reviewTabs.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value}>
              {tab.label}
              {counts[tab.value] > 0 && (
                <span className="ml-1 rounded-full bg-muted px-1.5 text-[10px] tabular-nums">
                  {counts[tab.value]}
                </span>
              )}
            </TabsTrigger>
          ))}
        </TabsList>

        {reviewTabs.map((tab) => {
          const list = filterReviews(reviews, tab.value, currentUserId);
          return (
            <TabsContent key={tab.value} value={tab.value} className="mt-4">
              {isLoading ? (
                <div className="space-y-2.5">
                  {[0, 1, 2].map((index) => (
                    <Skeleton key={index} className="h-24 w-full rounded-xl" />
                  ))}
                </div>
              ) : isError ? (
                <EmptyState
                  icon={Loader2}
                  title="Reviews could not be loaded"
                  description="The local demo database returned an error. Try loading the list again."
                  action={
                    <button
                      type="button"
                      onClick={() => void refetch()}
                      className="text-[12.5px] font-medium text-teal-700 hover:underline dark:text-teal-300"
                    >
                      Retry
                    </button>
                  }
                />
              ) : list.length === 0 ? (
                <EmptyState
                  icon={emptyCopy[tab.value].icon}
                  title={emptyCopy[tab.value].title}
                  description={emptyCopy[tab.value].description}
                />
              ) : (
                <ol className="space-y-2.5">
                  {list.map((review) => (
                    <li key={review.id}>
                      <ReviewRow
                        review={review}
                        projectName={
                          review.projectId
                            ? projectNames.get(review.projectId) ?? "No project"
                            : "No project"
                        }
                        selected={activeReview?.id === review.id}
                        onOpen={() => openReview(review)}
                      />
                    </li>
                  ))}
                </ol>
              )}
            </TabsContent>
          );
        })}
      </Tabs>

      <ReviewSidePanel
        review={activeReview}
        open={Boolean(activeReview)}
        onOpenChange={(next) => {
          if (!next) {
            setSelected(null);
            setSearchParams(
              (params) => {
                params.delete("review");
                return params;
              },
              { replace: true },
            );
          }
        }}
        currentUserId={currentUserId}
        isWorkspaceOwner={isOwner}
        projectName={
          activeReview?.projectId
            ? projectNames.get(activeReview.projectId) ?? "No project"
            : "No project"
        }
      />
    </div>
  );
}
