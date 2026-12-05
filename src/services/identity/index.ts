import {
  DevelopmentIdentityProvider,
  type CurrentActor,
} from "./development-provider";
import type { IdentityProvider } from "./types";

/**
 * Single place where the identity implementation is selected.
 *
 * Phase 9 swaps the active provider for `ClerkIdentityProvider`; every feature,
 * API service and permission check keeps working unchanged.
 *
 * Tests may inject a deterministic provider through `setIdentityProvider`.
 * That entry point is disabled outside the test runner so the application
 * never exposes a user-switching security bypass.
 */
let activeProvider: IdentityProvider = new DevelopmentIdentityProvider();

export const identityProvider: IdentityProvider = {
  get kind() {
    return activeProvider.kind;
  },
  getIdentity: () => activeProvider.getIdentity(),
};

export function setIdentityProvider(provider: IdentityProvider): void {
  if (import.meta.env.MODE !== "test") {
    throw new Error("Identity provider injection is only available in tests.");
  }
  activeProvider = provider;
}

export function resetIdentityProvider(): void {
  activeProvider = new DevelopmentIdentityProvider();
}

/** Resolve the actor used to stamp new records and activity events. */
export async function getCurrentActor(): Promise<CurrentActor> {
  const identity = await identityProvider.getIdentity();
  return {
    userId: identity.user.id,
    workspaceId: identity.workspace.id,
    name: identity.user.name,
    initials: identity.user.initials,
  };
}

export { DEVELOPMENT_IDENTITY_NOTICE } from "./development-provider";
export type { CurrentActor } from "./development-provider";
export {
  assertPermission,
  can,
  permissionsForRole,
  type Identity,
  type IdentityProvider,
  type IdentityUser,
  type IdentityWorkspace,
  type Permission,
  type WorkspaceRole,
} from "./types";
