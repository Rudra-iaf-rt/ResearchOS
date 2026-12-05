/**
 * Centralized identity contract.
 *
 * Phase 1 ships a development-only provider. Phase 9 will add
 * `ClerkIdentityProvider` implementing this same interface, so feature code
 * never needs to know how the current principal was authenticated.
 */

import { PermissionError } from "@/lib/errors";

export type WorkspaceRole =
  | "owner"
  | "admin"
  | "editor"
  | "commenter"
  | "viewer";

/**
 * Permission catalogue grouped by domain action. The UI uses the same codes
 * only for affordance hints; the service boundary is authoritative.
 */
export type Permission =
  | "artifact:read"
  | "artifact:write"
  | "artifact:delete"
  | "log:write"
  | "review:submit"
  | "comment:write"
  | "comment:moderate"
  | "graph:write"
  | "file:upload"
  | "share:manage"
  | "member:manage"
  | "workspace:manage"
  | "integration:manage"
  | "data:export"
  | "data:restore";

export interface IdentityUser {
  id: string;
  name: string;
  email: string;
  initials: string;
  role: string;
  institution: string;
  avatarColor: string;
}

export interface IdentityWorkspace {
  id: string;
  name: string;
  slug: string;
}

export interface Identity {
  user: IdentityUser;
  workspace: IdentityWorkspace;
  role: WorkspaceRole;
  permissions: Permission[];
  /** Which provider produced this identity. */
  provider: "development" | "clerk";
}

export interface IdentityProvider {
  readonly kind: Identity["provider"];
  getIdentity(): Promise<Identity>;
}

const ownerPermissions: Permission[] = [
  "artifact:read",
  "artifact:write",
  "artifact:delete",
  "log:write",
  "review:submit",
  "comment:write",
  "comment:moderate",
  "graph:write",
  "file:upload",
  "share:manage",
  "member:manage",
  "workspace:manage",
  "integration:manage",
  "data:export",
  "data:restore",
];

const editorPermissions: Permission[] = [
  "artifact:read",
  "artifact:write",
  "artifact:delete",
  "log:write",
  "review:submit",
  "comment:write",
  "comment:moderate",
  "graph:write",
  "file:upload",
  "share:manage",
  "data:export",
];

/**
 * Explicit role → permission matrix. Commenters may read and comment but may
 * not edit or delete content; viewers are read-only. Destructive restore and
 * workspace administration stay with owners and admins.
 */
const ROLE_PERMISSIONS: Record<WorkspaceRole, Permission[]> = {
  owner: ownerPermissions,
  admin: ownerPermissions,
  editor: editorPermissions,
  commenter: ["artifact:read", "log:write", "review:submit", "comment:write"],
  viewer: ["artifact:read"],
};

export function permissionsForRole(role: WorkspaceRole): Permission[] {
  return [...ROLE_PERMISSIONS[role]];
}

export function can(
  identity: Pick<Identity, "permissions"> | null | undefined,
  permission: Permission,
): boolean {
  return Boolean(identity?.permissions.includes(permission));
}

export function assertPermission(
  identity: Pick<Identity, "permissions"> | null | undefined,
  permission: Permission,
) {
  if (!can(identity, permission)) {
    throw new PermissionError(`Missing permission: ${permission}`, { permission });
  }
}
