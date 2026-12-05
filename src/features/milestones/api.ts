import type { Milestone, MilestoneStatus } from "@/types";
import { uid } from "@/lib/format";
import { logActivity } from "@/services/domain/events";
import { transport } from "@/services/transport";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";

export interface MilestoneInput {
  title: string;
  description: string;
  projectId: string;
  dueDate: string;
  status: MilestoneStatus;
  progress: number;
}

export const milestonesApi = {
  list: () =>
    transport.read((db) =>
      db.milestones.filter((milestone) => isActiveWorkspaceRecord(db, milestone)),
    ),

  create: (input: MilestoneInput) =>
    mutateAuthorized("artifact:write", (db) => {
      const project = db.projects.find((item) => item.id === input.projectId);
      if (!project) throw new Error("Project not found");
      assertActiveWorkspaceRecord(db, project);
      const milestone: Milestone = {
        id: uid("ms"),
        workspaceId: db.workspace.id,
        createdBy: db.user.id,
        updatedBy: db.user.id,
        ...input,
      };
      db.milestones.unshift(milestone);
      logActivity(db, {
        category: "milestone",
        action: "created a milestone",
        target: milestone.title,
        projectId: milestone.projectId,
      });
      return milestone;
    }),

  update: (id: string, input: Partial<MilestoneInput>) =>
    mutateAuthorized("artifact:write", (db) => {
      const milestone = db.milestones.find((item) => item.id === id);
      if (!milestone) throw new Error("Milestone not found");
      assertActiveWorkspaceRecord(db, milestone);
      Object.assign(milestone, input, { updatedBy: db.user.id });
      logActivity(db, {
        category: "milestone",
        action:
          input.status === "completed"
            ? "completed a milestone"
            : "updated a milestone",
        target: milestone.title,
        projectId: milestone.projectId,
      });
      return milestone;
    }),

  rename: (id: string, title: string) =>
    mutateAuthorized("artifact:write", (db) => {
      const milestone = db.milestones.find((item) => item.id === id);
      if (!milestone) throw new Error("Milestone not found");
      assertActiveWorkspaceRecord(db, milestone);
      const next = title.trim();
      if (!next) throw new Error("Milestone title cannot be empty");
      milestone.title = next;
      milestone.updatedBy = db.user.id;
      return milestone;
    }),

  remove: (id: string) =>
    mutateAuthorized("artifact:delete", (db) => {
      const milestone = db.milestones.find((item) => item.id === id);
      if (milestone) assertActiveWorkspaceRecord(db, milestone);
      db.milestones = db.milestones.filter((item) => item.id !== id);
      // Tasks keep their records and become unassigned instead of vanishing.
      db.tasks = db.tasks.map((task) =>
        task.milestoneId === id ? { ...task, milestoneId: null } : task,
      );
      if (milestone) {
        logActivity(db, {
          category: "milestone",
          action: "deleted a milestone",
          target: milestone.title,
          projectId: milestone.projectId,
        });
      }
      return { id };
    }),
};
