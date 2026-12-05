import type {
  AppPreferences,
  UserProfile,
  Workspace,
} from "@/types";
import { logActivity } from "@/services/domain/events";
import { transport } from "@/services/transport";
import { resetDatabase } from "@/services/mock/storage";
import {
  assertPermissionFor,
  getCollaborationContext,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";
import {
  FULL_BACKUP_COLLECTIONS,
  sanitizePayload,
} from "@/features/settings/backup-schema";

export type ProfileInput = Pick<
  UserProfile,
  | "name"
  | "email"
  | "role"
  | "institution"
  | "field"
  | "bio"
  | "timezone"
  | "avatarColor"
>;

export type WorkspaceInput = Pick<Workspace, "name" | "description" | "plan">;

export const settingsApi = {
  profile: () => transport.read((db) => db.user),

  /** A user may edit their own profile; no workspace-wide privilege needed. */
  updateProfile: (input: ProfileInput) =>
    mutateAuthorized("artifact:read", (db) => {
      db.user = {
        ...db.user,
        ...input,
        initials: input.name
          .split(" ")
          .filter(Boolean)
          .slice(0, 2)
          .map((part) => part[0]?.toUpperCase() ?? "")
          .join(""),
      };
      return db.user;
    }),

  workspace: () => transport.read((db) => db.workspace),

  updateWorkspace: (input: WorkspaceInput) =>
    mutateAuthorized("workspace:manage", (db) => {
      db.workspace = {
        ...db.workspace,
        ...input,
        slug: input.name
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, ""),
      };
      logActivity(db, {
        category: "project",
        action: "updated workspace settings",
        target: db.workspace.name,
      });
      return db.workspace;
    }),

  preferences: () => transport.read((db) => db.preferences),

  /** Preferences are per-browser; any authenticated role may change them. */
  updatePreferences: (input: Partial<AppPreferences>) =>
    mutateAuthorized("artifact:read", (db) => {
      db.preferences = {
        ...db.preferences,
        ...input,
        notifications: {
          ...db.preferences.notifications,
          ...(input.notifications ?? {}),
        },
      };
      return db.preferences;
    }),

  exportSnapshot: async () => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "data:export");
    return transport.read((db) => {
      const payload: Record<string, unknown[]> = {};
      FULL_BACKUP_COLLECTIONS.forEach((collection) => {
        const value = (db as unknown as Record<string, unknown[]>)[collection];
        payload[collection] = Array.isArray(value)
          ? value.filter((record) =>
              isActiveWorkspaceRecord(db, record as { workspaceId?: string }),
            )
          : [];
      });
      const sanitized = sanitizePayload(payload);
      return JSON.stringify(
        {
          kind: "researchos.snapshot",
          schemaVersion: db.version,
          appVersion: "0.1.0",
          exportedAt: new Date().toISOString(),
          workspace: {
            id: db.workspace.id,
            name: db.workspace.name,
            slug: db.workspace.slug,
          },
          excludedFields: sanitized.excludedFields,
          payload: sanitized.payload,
        },
        null,
        2,
      );
    });
  },

  resetDemoData: async () => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "workspace:manage");
    resetDatabase();
    return { ok: true };
  },
};
