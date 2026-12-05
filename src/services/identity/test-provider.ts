import {
  permissionsForRole,
  type Identity,
  type IdentityProvider,
  type IdentityUser,
  type IdentityWorkspace,
  type WorkspaceRole,
} from "./types";

export interface StaticIdentityOptions {
  user?: Partial<IdentityUser>;
  workspace?: Partial<IdentityWorkspace>;
  role?: WorkspaceRole;
}

const baseUser: IdentityUser = {
  id: "user_test",
  name: "Test Researcher",
  email: "test@example.org",
  initials: "TR",
  role: "Researcher",
  institution: "Test Lab",
  avatarColor: "#0f766e",
};

const baseWorkspace: IdentityWorkspace = {
  id: "ws_northlight",
  name: "Northlight Lab",
  slug: "northlight",
};

/**
 * Deterministic identity for authorization and workspace-isolation tests.
 * Production code never constructs this provider; `setIdentityProvider` is the
 * only entry point and it rejects calls outside the test runner.
 */
export function createStaticIdentityProvider(
  options: StaticIdentityOptions = {},
): IdentityProvider {
  const role = options.role ?? "owner";
  const identity: Identity = {
    user: { ...baseUser, ...options.user },
    workspace: { ...baseWorkspace, ...options.workspace },
    role,
    permissions: permissionsForRole(role),
    provider: "development",
  };
  return {
    kind: "development",
    async getIdentity() {
      return structuredClone(identity);
    },
  };
}
