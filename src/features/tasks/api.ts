import type { ResearchDatabase, Task, TaskPriority, TaskStatus } from "@/types";
import { uid } from "@/lib/format";
import { logActivity } from "@/services/domain/events";
import { transport } from "@/services/transport";
import { parseInput, taskInputSchema, taskUpdateSchema } from "@/services/validation";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";
import { buildPersonDirectory } from "@/services/domain/directory";
import { validateTaskReparent } from "@/features/graph/lib/task-tree";
import { softDeleteArtifact } from "@/features/trash/api";

export interface TaskInput {
  title: string;
  description?: string;
  status: TaskStatus;
  priority: TaskPriority;
  projectId: string | null;
  assigneeId?: string | null;
  dueDate?: string | null;
  tags: string[];
  milestoneId?: string | null;
  parentTaskId?: string | null;
}

export interface ReparentTaskInput {
  milestoneId?: string | null;
  parentTaskId?: string | null;
}

function resolveAssignee(
  db: ResearchDatabase,
  id: string | null | undefined,
) {
  if (!id) return null;
  return buildPersonDirectory(db).get(id) ?? null;
}

function adjustProjectProgress(
  db: ResearchDatabase,
  projectId: string | null,
  delta: number,
) {
  if (!projectId) return;
  const project = db.projects.find((item) => item.id === projectId);
  if (!project) return;
  project.progress = Math.max(0, Math.min(98, project.progress + delta));
  project.updatedAt = new Date().toISOString();
}

export const tasksApi = {
  list: () =>
    transport.read((db) =>
      db.tasks.filter((task) => isActiveWorkspaceRecord(db, task)),
    ),

  /**
   * Workspace people available as assignees, derived from records that already
   * reference real actors. Replaces direct imports of the seeded people array.
   */
  assignees: () =>
    transport.read((db) =>
      [...buildPersonDirectory(db).values()].sort((a, b) =>
        a.name.localeCompare(b.name),
      ),
    ),

  create: (input: TaskInput) => {
    const parsed = parseInput(taskInputSchema, input, "Task");
    return mutateAuthorized("artifact:write", (db) => {
      const projectId = parsed.projectId ?? input.projectId ?? null;
      if (projectId) {
        const project = db.projects.find((item) => item.id === projectId);
        if (!project) throw new Error("Project not found");
        assertActiveWorkspaceRecord(db, project);
      }
      const now = new Date().toISOString();
      const task: Task = {
        id: uid("task"),
        workspaceId: db.workspace.id,
        createdBy: db.user.id,
        updatedBy: db.user.id,
        title: parsed.title,
        description: parsed.description ?? input.description,
        status: parsed.status ?? input.status,
        priority: parsed.priority ?? input.priority,
        projectId,
        assignee: resolveAssignee(db, parsed.assigneeId ?? input.assigneeId),
        dueDate: parsed.dueDate ?? input.dueDate ?? null,
        tags: parsed.tags ?? input.tags ?? [],
        createdAt: now,
        updatedAt: now,
        completedAt: (parsed.status ?? input.status) === "completed" ? now : null,
        milestoneId: parsed.milestoneId ?? input.milestoneId ?? null,
        parentTaskId: parsed.parentTaskId ?? input.parentTaskId ?? null,
      };
      db.tasks.unshift(task);
      if (task.parentTaskId) {
        const error = validateTaskReparent(
          db.tasks,
          task.id,
          task.parentTaskId,
          task.projectId ?? "",
        );
        if (error) throw new Error(error);
        const parent = db.tasks.find((item) => item.id === task.parentTaskId);
        task.milestoneId = task.milestoneId ?? parent?.milestoneId ?? null;
      }
      logActivity(db, {
        category: "task",
        action: "created a task",
        target: task.title,
        projectId: task.projectId,
      });
      return task;
    });
  },

  update: (id: string, input: Partial<TaskInput>) => {
    const parsed = parseInput(taskUpdateSchema, input, "Task update");
    return mutateAuthorized("artifact:write", (db) => {
      const task = db.tasks.find((item) => item.id === id);
      if (!task) throw new Error("Task not found");
      assertActiveWorkspaceRecord(db, task);
      const { assigneeId, ...rest } = parsed;
      const previousStatus = task.status;
      Object.assign(task, rest);
      if (assigneeId !== undefined) task.assignee = resolveAssignee(db, assigneeId);
      if (parsed.status && parsed.status !== previousStatus) {
        task.completedAt = parsed.status === "completed" ? new Date().toISOString() : null;
        adjustProjectProgress(db, task.projectId, parsed.status === "completed" ? 2 : -2);
      }
      task.updatedAt = new Date().toISOString();
      task.updatedBy = db.user.id;
      logActivity(db, {
        category: "task",
        action:
          parsed.status === "completed" && previousStatus !== "completed"
            ? "completed a task"
            : "updated a task",
        target: task.title,
        projectId: task.projectId,
      });
      return task;
    });
  },

  setStatus: (id: string, status: TaskStatus) =>
    mutateAuthorized("artifact:write", (db) => {
      const task = db.tasks.find((item) => item.id === id);
      if (!task) throw new Error("Task not found");
      assertActiveWorkspaceRecord(db, task);
      if (task.status !== status) {
        const progressDelta =
          status === "completed" ? 2 : task.status === "completed" ? -2 : 0;
        task.status = status;
        task.completedAt = status === "completed" ? new Date().toISOString() : null;
        task.updatedAt = new Date().toISOString();
        task.updatedBy = db.user.id;
        adjustProjectProgress(db, task.projectId, progressDelta);
        logActivity(db, {
          category: "task",
          action: status === "completed" ? "completed a task" : "moved a task",
          target: task.title,
          detail: status === "completed" ? undefined : `to ${status.replace("-", " ")}`,
          projectId: task.projectId,
        });
      }
      return task;
    }),

  rename: (id: string, title: string) =>
    mutateAuthorized("artifact:write", (db) => {
      const task = db.tasks.find((item) => item.id === id);
      if (!task) throw new Error("Task not found");
      assertActiveWorkspaceRecord(db, task);
      const next = title.trim();
      if (!next) throw new Error("Task title cannot be empty");
      task.title = next;
      task.updatedAt = new Date().toISOString();
      task.updatedBy = db.user.id;
      return task;
    }),

  /**
   * Move a task under a milestone or another task. Invalid parents (self,
   * descendants, cross-project, or a second subtask level) are rejected
   * before anything is written.
   */
  reparent: (id: string, input: ReparentTaskInput) =>
    mutateAuthorized("artifact:write", (db) => {
      const task = db.tasks.find((item) => item.id === id);
      if (!task) throw new Error("Task not found");
      assertActiveWorkspaceRecord(db, task);

      if (input.parentTaskId !== undefined) {
        const error = validateTaskReparent(
          db.tasks,
          task.id,
          input.parentTaskId,
          task.projectId ?? "",
        );
        if (error) throw new Error(error);
        task.parentTaskId = input.parentTaskId;
        if (input.parentTaskId) {
          const parent = db.tasks.find((item) => item.id === input.parentTaskId);
          if (parent?.milestoneId) task.milestoneId = parent.milestoneId;
        }
      }

      if (input.milestoneId !== undefined) {
        if (input.milestoneId) {
          const milestone = db.milestones.find((item) => item.id === input.milestoneId);
          if (!milestone) throw new Error("Milestone not found");
          if (milestone.projectId !== task.projectId) {
            throw new Error("Milestones can only contain tasks from the same project.");
          }
        }
        task.milestoneId = input.milestoneId;
      }

      task.updatedAt = new Date().toISOString();
      task.updatedBy = db.user.id;
      logActivity(db, {
        category: "task",
        action: "reorganized a task",
        target: task.title,
        projectId: task.projectId,
      });
      return task;
    }),

  remove: (id: string) =>
    mutateAuthorized("artifact:delete", (db) => {
      const task = db.tasks.find((item) => item.id === id);
      if (task) assertActiveWorkspaceRecord(db, task);
      softDeleteArtifact(db, "task", id);
      return { id };
    }),
};
