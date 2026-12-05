import type {
  CommentArtifactType,
  ResearchDatabase,
  ReviewArtifactType,
  ShareArtifactType,
  ShareRole,
  WorkspaceMember,
} from "@/types";
import { getCurrentActor } from "@/services/identity";
import { identityProvider } from "@/services/identity";
import { assertPermission, type Identity, type Permission } from "@/services/identity/types";
import { WorkspaceScopeError } from "@/lib/errors";
import { transport } from "@/services/transport";

export const shareRoleMeta: Record<
  ShareRole,
  { label: string; description: string }
> = {
  owner: {
    label: "Owner",
    description: "Full control, including sharing and deletion.",
  },
  editor: {
    label: "Editor",
    description: "Can edit content and invite collaborators.",
  },
  commenter: {
    label: "Commenter",
    description: "Can read and comment, but not edit.",
  },
  viewer: {
    label: "Viewer",
    description: "Read-only access.",
  },
};

export const shareRoles: ShareRole[] = ["owner", "editor", "commenter", "viewer"];

export function isShareRole(value: string): value is ShareRole {
  return (shareRoles as string[]).includes(value);
}

export function normalizeEmail(email: string): string {
  return email.trim().toLowerCase();
}

export function isValidEmail(email: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizeEmail(email));
}

export interface CollaborationContext {
  identity: Identity;
  actor: {
    userId: string;
    workspaceId: string;
    name: string;
    initials: string;
  };
}

/**
 * Resolve the current principal once per service call. Permission checks use
 * the centralized identity contract, not page-level hidden buttons.
 */
export async function getCollaborationContext(): Promise<CollaborationContext> {
  const identity = await identityProvider.getIdentity();
  const actor = await getCurrentActor();
  return { identity, actor };
}

export function assertPermissionFor(
  identity: Identity,
  permission: Permission,
): void {
  assertPermission(identity, permission);
}

export function assertWorkspace(
  db: ResearchDatabase,
  workspaceId: string | null | undefined,
): void {
  if (!workspaceId || workspaceId !== db.workspace.id) {
    throw new WorkspaceScopeError(
      "This record belongs to a different workspace and cannot be accessed here.",
      { workspaceId },
    );
  }
}

/** Legacy records without a workspace stamp belong to the active workspace. */
export function isActiveWorkspaceRecord(
  db: ResearchDatabase,
  record: { workspaceId?: string },
): boolean {
  return !record.workspaceId || record.workspaceId === db.workspace.id;
}

/**
 * Return a copy of the database whose array collections contain only records
 * owned by the active workspace. Derived read models use this so records from
 * another workspace can never leak into a dashboard, search, feed, insight, or
 * graph response even if they are present in the same local database.
 */
export function scopeDatabaseToWorkspace(
  db: ResearchDatabase,
): ResearchDatabase {
  const scoped: Record<string, unknown> = { ...db };
  Object.entries(db as unknown as Record<string, unknown>).forEach(
    ([key, value]) => {
      if (!Array.isArray(value)) return;
      scoped[key] = value.filter((record) => {
        if (!record || typeof record !== "object") return true;
        return isActiveWorkspaceRecord(db, record as { workspaceId?: string });
      });
    },
  );
  return scoped as unknown as ResearchDatabase;
}

export function assertActiveWorkspaceRecord(
  db: ResearchDatabase,
  record: { workspaceId?: string },
): void {
  if (!isActiveWorkspaceRecord(db, record)) {
    throw new WorkspaceScopeError(
      "This record belongs to a different workspace and cannot be modified here.",
      { workspaceId: record.workspaceId },
    );
  }
}

/**
 * Authorize and then persist a mutation through the transport boundary.
 * The write only runs after the permission check succeeds, so a denied caller
 * can never change persisted state.
 */
export async function mutateAuthorized<T>(
  permission: Permission,
  updater: (db: ResearchDatabase) => T,
): Promise<T> {
  const { identity } = await getCollaborationContext();
  assertPermissionFor(identity, permission);
  return transport.mutate(updater);
}

/** Authorize a destructive restore against the dedicated restore permission. */
export function mutateRestore<T>(
  updater: (db: ResearchDatabase) => T,
): Promise<T> {
  return mutateAuthorized("data:restore", updater);
}

export function memberForPerson(
  db: ResearchDatabase,
  personId: string,
): WorkspaceMember | undefined {
  return db.members.find(
    (member) =>
      member.workspaceId === db.workspace.id && member.userId === personId,
  );
}

export function personEmail(db: ResearchDatabase, personId: string): string | undefined {
  return memberForPerson(db, personId)?.email;
}

export interface ShareArtifactInfo {
  label: string;
  projectId: string | null;
  href: string;
}

export function resolveShareArtifact(
  db: ResearchDatabase,
  artifactType: ShareArtifactType,
  artifactId: string,
): ShareArtifactInfo {
  switch (artifactType) {
    case "project": {
      const project = db.projects.find((item) => item.id === artifactId);
      if (!project) throw new Error("Project not found");
      return {
        label: project.title,
        projectId: project.id,
        href: `/app/projects/${project.id}`,
      };
    }
    case "notebook": {
      const notebook = db.notebooks.find((item) => item.id === artifactId);
      if (!notebook) throw new Error("Notebook not found");
      return {
        label: notebook.title,
        projectId: notebook.projectId,
        href: `/app/notebooks/${notebook.id}`,
      };
    }
    case "experiment": {
      const experiment = db.experiments.find((item) => item.id === artifactId);
      if (!experiment) throw new Error("Experiment not found");
      return {
        label: experiment.title,
        projectId: experiment.projectId,
        href: `/app/experiments/${experiment.id}`,
      };
    }
    case "decision": {
      const decision = db.decisions.find((item) => item.id === artifactId);
      if (!decision) throw new Error("Decision not found");
      return {
        label: decision.title,
        projectId: decision.projectId,
        href: `/app/decisions?focus=${decision.id}`,
      };
    }
  }
}

export interface ReviewArtifactInfo {
  label: string;
  projectId: string | null;
  href: string;
  preview: string;
}

export function resolveReviewArtifact(
  db: ResearchDatabase,
  artifactType: ReviewArtifactType,
  artifactId: string,
): ReviewArtifactInfo {
  switch (artifactType) {
    case "project": {
      const project = db.projects.find((item) => item.id === artifactId);
      if (!project) throw new Error("Project not found");
      return {
        label: project.title,
        projectId: project.id,
        href: `/app/projects/${project.id}`,
        preview: project.description,
      };
    }
    case "notebook": {
      const notebook = db.notebooks.find((item) => item.id === artifactId);
      if (!notebook) throw new Error("Notebook not found");
      const entry = notebook.entries[0];
      return {
        label: notebook.title,
        projectId: notebook.projectId,
        href: `/app/notebooks/${notebook.id}`,
        preview: entry
          ? `${entry.title}\n\n${stripHtml(entry.content).slice(0, 900)}`
          : notebook.description,
      };
    }
    case "experiment": {
      const experiment = db.experiments.find((item) => item.id === artifactId);
      if (!experiment) throw new Error("Experiment not found");
      return {
        label: experiment.title,
        projectId: experiment.projectId,
        href: `/app/experiments/${experiment.id}`,
        preview: [
          experiment.description,
          stripHtml(experiment.notes).slice(0, 600),
        ]
          .filter(Boolean)
          .join("\n\n"),
      };
    }
    case "decision": {
      const decision = db.decisions.find((item) => item.id === artifactId);
      if (!decision) throw new Error("Decision not found");
      return {
        label: decision.title,
        projectId: decision.projectId,
        href: `/app/decisions?focus=${decision.id}`,
        preview: `Context\n${decision.context}\n\nDecision\n${decision.decision}`,
      };
    }
  }
}

export function stripHtml(html: string): string {
  return html
    .replace(/<style[^>]*>[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[^>]*>[\s\S]*?<\/script>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/\s+/g, " ")
    .trim();
}

export function commentArtifactExists(
  db: ResearchDatabase,
  artifactType: CommentArtifactType,
  artifactId: string,
): boolean {
  switch (artifactType) {
    case "notebook":
      return db.notebooks.some((item) => item.id === artifactId);
    case "experiment":
      return db.experiments.some((item) => item.id === artifactId);
    case "decision":
      return db.decisions.some((item) => item.id === artifactId);
    case "project":
      return db.projects.some((item) => item.id === artifactId);
    case "review":
      return db.reviews.some((item) => item.id === artifactId);
    case "graph_node":
      return (
        db.graphNodes.some((item) => item.id === artifactId) ||
        db.experiments.some((item) => item.id === artifactId) ||
        db.hypotheses.some((item) => item.id === artifactId) ||
        db.decisions.some((item) => item.id === artifactId) ||
        db.experimentRuns.some((item) => item.id === artifactId)
      );
  }
}

export function buildDemoShareUrl(
  artifactType: ShareArtifactType,
  artifactId: string,
  token: string,
): string {
  const path =
    artifactType === "project"
      ? `/app/projects/${artifactId}`
      : artifactType === "notebook"
        ? `/app/notebooks/${artifactId}`
        : artifactType === "experiment"
          ? `/app/experiments/${artifactId}`
          : `/app/decisions?focus=${artifactId}`;
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return `${origin}${path}?demoShare=${encodeURIComponent(token)}`;
}
