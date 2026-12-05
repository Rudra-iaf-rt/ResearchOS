import { z } from "zod";

export const shareRoleSchema = z.enum(["owner", "editor", "commenter", "viewer"]);

export const emailSchema = z
  .string()
  .trim()
  .min(1, "Enter an email address.")
  .email("Enter a valid email address.");

export const shareInviteSchema = z.object({
  email: emailSchema,
  role: shareRoleSchema,
});

export type ShareInviteValues = z.infer<typeof shareInviteSchema>;

export const reviewRequestSchema = z.object({
  artifactType: z.enum(["notebook", "experiment", "decision", "project"]),
  artifactId: z.string().min(1, "Choose an artifact to review."),
  reviewerId: z.string().min(1, "Choose a reviewer."),
  message: z
    .string()
    .trim()
    .min(5, "Describe what the reviewer should focus on.")
    .max(2000, "Keep the request under 2,000 characters."),
  dueDate: z.string().optional(),
});

export type ReviewRequestValues = z.infer<typeof reviewRequestSchema>;

export const commentSchema = z.object({
  body: z
    .string()
    .trim()
    .min(1, "Write a comment before posting.")
    .max(4000, "Keep the comment under 4,000 characters."),
});

export type CommentValues = z.infer<typeof commentSchema>;

export const memberInviteSchema = z.object({
  email: emailSchema,
  role: shareRoleSchema,
});

export type MemberInviteValues = z.infer<typeof memberInviteSchema>;

export const demoApiKeySchema = z.object({
  name: z
    .string()
    .trim()
    .min(3, "Give the key a name of at least 3 characters.")
    .max(60, "Keep the key name under 60 characters."),
  scopes: z.array(z.string()).min(1, "Select at least one scope."),
  /** Days until the demo key expires; 0 means no expiry. */
  expiresInDays: z.coerce
    .number()
    .int()
    .min(0, "Choose a valid expiry.")
    .max(365, "Keep the demo expiry within one year."),
});

export type DemoApiKeyValues = z.infer<typeof demoApiKeySchema>;

export const webhookSchema = z.object({
  name: z.string().trim().min(3, "Give the webhook a name."),
  url: z
    .string()
    .trim()
    .url("Enter a valid endpoint URL.")
    .refine((value) => value.startsWith("https://"), {
      message: "Use an https:// endpoint. Demo tests never send requests.",
    }),
  events: z.array(z.string()).min(1, "Select at least one event."),
  enabled: z.boolean(),
});

export type WebhookValues = z.infer<typeof webhookSchema>;

export const integrationConnectSchema = z.object({
  scopes: z.array(z.string()).min(1, "Keep at least one simulated scope."),
});
