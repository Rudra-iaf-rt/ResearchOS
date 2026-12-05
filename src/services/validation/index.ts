import { z } from "zod";
import { ValidationError } from "@/lib/errors";

/**
 * Small, reusable runtime validation layer. Zod schemas are intentionally
 * permissive about extra display fields but strict about identity, enums, and
 * the fields that are persisted into relationships.
 */
export function parseInput<T>(
  schema: z.ZodType<T>,
  value: unknown,
  label: string,
): T {
  const result = schema.safeParse(value);
  if (!result.success) {
    const issues = result.error.issues.map((issue) => {
      const path = issue.path.length > 0 ? issue.path.join(".") : label;
      return `${path}: ${issue.message}`;
    });
    throw new ValidationError(`${label} is invalid: ${issues[0]}`, { issues });
  }
  return result.data;
}

const nonEmpty = z.string().trim().min(1, "is required");

export const projectStatusSchema = z.enum([
  "active",
  "planning",
  "on-hold",
  "completed",
]);

export const projectInputSchema = z
  .object({
    title: nonEmpty,
    description: z.string().optional(),
    objectives: z.array(z.string()).optional(),
    status: projectStatusSchema.optional(),
    startDate: z.string().optional(),
    targetDate: z.string().optional(),
    tags: z.array(z.string()).optional(),
    progress: z.number().min(0).max(100).optional(),
  })
  .passthrough();

export const projectUpdateSchema = projectInputSchema.partial();

export const taskStatusSchema = z.enum(["todo", "in-progress", "completed"]);
export const taskPrioritySchema = z.enum(["low", "medium", "high", "urgent"]);

export const taskInputSchema = z
  .object({
    title: nonEmpty,
    description: z.string().optional(),
    status: taskStatusSchema.optional(),
    priority: taskPrioritySchema.optional(),
    projectId: z.string().nullable().optional(),
    assigneeId: z.string().nullable().optional(),
    dueDate: z.string().nullable().optional(),
    tags: z.array(z.string()).optional(),
    milestoneId: z.string().nullable().optional(),
    parentTaskId: z.string().nullable().optional(),
  })
  .passthrough();

export const taskUpdateSchema = taskInputSchema.partial();

export const paperInputSchema = z
  .object({
    title: nonEmpty,
    authors: z.array(z.string()).optional(),
    year: z.number().optional(),
    journal: z.string().optional(),
    doi: z.string().optional(),
    abstract: z.string().optional(),
    tags: z.array(z.string()).optional(),
    projectId: z.string().nullable().optional(),
    notes: z.string().optional(),
  })
  .passthrough();

export const paperUpdateSchema = paperInputSchema.partial();

export const commentArtifactTypeSchema = z.enum([
  "notebook",
  "experiment",
  "decision",
  "project",
  "graph_node",
  "review",
]);

export const commentInputSchema = z
  .object({
    artifactType: commentArtifactTypeSchema,
    artifactId: nonEmpty,
    body: nonEmpty,
    anchor: z.unknown().nullish(),
  })
  .passthrough();

export const workspaceScopedRecordSchema = z
  .object({
    id: nonEmpty,
    workspaceId: z.string().optional(),
  })
  .passthrough();
