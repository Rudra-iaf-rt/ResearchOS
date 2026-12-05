import type {
  Milestone,
  Project,
  ProjectStatus,
  ProjectSummary,
  Task,
} from "@/types";
import { uid } from "@/lib/format";
import { logActivity } from "@/services/domain/events";
import { transport } from "@/services/transport";
import { parseInput, projectInputSchema, projectUpdateSchema } from "@/services/validation";
import { recordArtifactVersion } from "@/features/history/lib";
import { softDeleteArtifact } from "@/features/trash/api";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";
import {
  paginate,
  type ListQuery,
  type ListQueryOptions,
  type PaginatedResponse,
} from "@/services/contracts";
import { buildProjectSummary } from "./lib";

export interface ProjectInput {
  title: string;
  description: string;
  objectives: string[];
  status: ProjectStatus;
  startDate: string;
  targetDate: string;
  tags: string[];
  progress?: number;
}

const accents: Project["accent"][] = ["teal", "indigo", "amber", "sky", "rose"];

export const projectListQueryOptions: ListQueryOptions = {
  sortFields: ["title", "status", "progress", "startDate", "targetDate", "updatedAt"],
  filterFields: ["status", "accent"],
  searchFields: ["title", "description", "tags"],
  defaultSortBy: "updatedAt",
  defaultSortOrder: "desc",
};

export const projectsApi = {
  list: () =>
    transport.read((db) =>
      db.projects.filter((project) => isActiveWorkspaceRecord(db, project)),
    ),

  /** Paginated, filtered, sorted project query for large workspaces. */
  listPage: (query: ListQuery = {}): Promise<PaginatedResponse<Project>> =>
    transport.read((db) =>
      paginate(
        db.projects.filter((project) => isActiveWorkspaceRecord(db, project)),
        query,
        projectListQueryOptions,
      ),
    ),

  async summaries(): Promise<ProjectSummary[]> {
    return transport.read((db) =>
      db.projects
        .filter((project) => isActiveWorkspaceRecord(db, project))
        .map((project) => buildProjectSummary(db, project)),
    );
  },

  async get(id: string): Promise<{
    project: Project;
    milestones: Milestone[];
    tasks: Task[];
  }> {
    return transport.read((db) => {
      const project = db.projects.find((item) => item.id === id);
      if (!project) throw new Error("Project not found");
      assertActiveWorkspaceRecord(db, project);
      return {
        project,
        milestones: db.milestones.filter((m) => m.projectId === id),
        tasks: db.tasks.filter((t) => t.projectId === id),
      };
    });
  },

  create: (input: ProjectInput) => {
    const parsed = parseInput(projectInputSchema, input, "Project");
    return mutateAuthorized("artifact:write", (db) => {
      const now = new Date().toISOString();
      const project: Project = {
        id: uid("proj"),
        workspaceId: db.workspace.id,
        createdBy: db.user.id,
        updatedBy: db.user.id,
        title: parsed.title,
        description: parsed.description ?? input.description ?? "",
        objectives: parsed.objectives ?? input.objectives ?? [],
        status: parsed.status ?? input.status,
        progress:
          parsed.progress ??
          input.progress ??
          ((parsed.status ?? input.status) === "completed" ? 100 : 0),
        tags: parsed.tags ?? input.tags ?? [],
        startDate: parsed.startDate ?? input.startDate,
        targetDate: parsed.targetDate ?? input.targetDate,
        createdAt: now,
        updatedAt: now,
        owner: {
          id: db.user.id,
          name: db.user.name,
          initials: db.user.initials,
          role: db.user.role,
          color: db.user.avatarColor,
        },
        members: [
          {
            id: db.user.id,
            name: db.user.name,
            initials: db.user.initials,
            role: db.user.role,
            color: db.user.avatarColor,
          },
        ],
        accent: accents[db.projects.length % accents.length],
      };
      db.projects.unshift(project);
      logActivity(db, {
        category: "project",
        action: "created a project",
        target: project.title,
        projectId: project.id,
      });
      return project;
    });
  },

  update: (id: string, input: Partial<ProjectInput>) => {
    const parsed = parseInput(projectUpdateSchema, input, "Project update");
    return mutateAuthorized("artifact:write", (db) => {
      const project = db.projects.find((item) => item.id === id);
      if (!project) throw new Error("Project not found");
      assertActiveWorkspaceRecord(db, project);
      Object.assign(project, parsed, {
        updatedAt: new Date().toISOString(),
        updatedBy: db.user.id,
      });
      if (project.status === "completed") project.progress = 100;
      recordArtifactVersion(db, "project", project.id, {
        label: "Project details updated",
        summary: "A new project version was recorded after the project details changed.",
      });
      logActivity(db, {
        category: "project",
        action: "updated project details",
        target: project.title,
        projectId: project.id,
      });
      return project;
    });
  },

  setStatus: (id: string, status: ProjectStatus) =>
    mutateAuthorized("artifact:write", (db) => {
      const project = db.projects.find((item) => item.id === id);
      if (!project) throw new Error("Project not found");
      assertActiveWorkspaceRecord(db, project);
      project.status = status;
      project.updatedAt = new Date().toISOString();
      project.updatedBy = db.user.id;
      if (status === "completed") project.progress = 100;
      recordArtifactVersion(db, "project", project.id, {
        label: `Status changed to ${status}`,
        summary: `Project status moved to ${status}.`,
      });
      logActivity(db, {
        category: "project",
        action: status === "completed" ? "marked the project complete" : "changed project status",
        target: project.title,
        detail: status,
        projectId: project.id,
      });
      return project;
    }),

  remove: (id: string) =>
    mutateAuthorized("artifact:delete", (db) => {
      const project = db.projects.find((item) => item.id === id);
      if (project) assertActiveWorkspaceRecord(db, project);
      softDeleteArtifact(db, "project", id);
      return { id };
    }),
};
