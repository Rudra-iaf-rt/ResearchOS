import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, Send } from "lucide-react";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { queryKeys } from "@/lib/query-keys";
import { useIdentity } from "@/services/identity/use-identity";
import { membersApi } from "@/features/members/api";
import { reviewsApi } from "../api";
import {
  reviewRequestSchema,
  type ReviewRequestValues,
} from "@/features/collaboration/schema";
import type { ReviewArtifactType } from "@/types";

export interface RequestReviewModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  artifactType: ReviewArtifactType;
  artifactId: string;
  artifactLabel: string;
}

export function RequestReviewModal({
  open,
  onOpenChange,
  artifactType,
  artifactId,
  artifactLabel,
}: RequestReviewModalProps) {
  const queryClient = useQueryClient();
  const { data: identity } = useIdentity();
  const { data: members = [], isLoading } = useQuery({
    queryKey: queryKeys.members,
    queryFn: membersApi.list,
    enabled: open,
  });

  const reviewers = members.filter(
    (member) =>
      member.status === "active" && member.userId !== identity?.user.id,
  );

  const form = useForm<ReviewRequestValues>({
    resolver: zodResolver(reviewRequestSchema),
    defaultValues: {
      artifactType,
      artifactId,
      reviewerId: "",
      message: "",
      dueDate: "",
    },
  });

  const mutation = useMutation({
    mutationFn: (values: ReviewRequestValues) =>
      reviewsApi.create({
        artifactType: values.artifactType,
        artifactId: values.artifactId,
        reviewerId: values.reviewerId,
        message: values.message,
        dueDate: values.dueDate || null,
      }),
    onSuccess: (review) => {
      toast.success("Review requested", {
        description: `${review.reviewer.name} was assigned “${review.artifactLabel}”.`,
      });
      form.reset({
        artifactType,
        artifactId,
        reviewerId: "",
        message: "",
        dueDate: "",
      });
      onOpenChange(false);
      void queryClient.invalidateQueries({ queryKey: queryKeys.reviews });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    },
    onError: (error: Error) => {
      toast.error("Could not request a review", {
        description: error.message,
      });
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Request a review</DialogTitle>
          <DialogDescription>
            Assign “{artifactLabel}” to a workspace member. Reviews are stored
            locally and do not notify anyone outside this demo.
          </DialogDescription>
        </DialogHeader>

        <Form {...form}>
          <form
            onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
            className="space-y-4"
          >
            <FormField
              control={form.control}
              name="reviewerId"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Reviewer</FormLabel>
                  <Select
                    value={field.value}
                    onValueChange={field.onChange}
                    disabled={isLoading}
                  >
                    <FormControl>
                      <SelectTrigger aria-label="Reviewer">
                        <SelectValue
                          placeholder={
                            isLoading ? "Loading members…" : "Choose a reviewer"
                          }
                        />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      {reviewers.length === 0 ? (
                        <SelectItem value="__none" disabled>
                          No other active members
                        </SelectItem>
                      ) : (
                        reviewers.map((member) => (
                          <SelectItem key={member.id} value={member.userId}>
                            {member.name} · {member.role}
                          </SelectItem>
                        ))
                      )}
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="message"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>What should they focus on?</FormLabel>
                  <FormControl>
                    <Textarea
                      {...field}
                      placeholder="Summarize the decision, method, or claim you want reviewed."
                      className="min-h-[100px]"
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="dueDate"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Due date (optional)</FormLabel>
                  <FormControl>
                    <Input type="date" {...field} />
                  </FormControl>
                  <FormDescription>
                    A local reminder only. No email is sent.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? (
                  <Loader2 className="animate-spin" />
                ) : (
                  <Send />
                )}
                Request review
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
