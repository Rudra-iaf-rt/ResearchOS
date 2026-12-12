import type { CutoverConfig } from "./types";

/** Accepted truthy values for the cutover flag. */
const TRUTHY = new Set(["1", "true", "yes", "on"]);

export interface CutoverEnv {
  readonly [key: string]: unknown;
}

function firstString(env: CutoverEnv, names: readonly string[]): string | null {
  for (const name of names) {
    const value = env[name];
    if (typeof value === "string" && value.trim() !== "") return value.trim();
  }
  return null;
}

function isTruthy(value: unknown): boolean {
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  if (typeof value !== "string") return false;
  return TRUTHY.has(value.trim().toLowerCase());
}

/**
 * Resolve the cutover mode from environment variables.
 *
 * The flag alone is not enough: a missing base URL or workspace keeps the app
 * in local mode, so a half-configured deploy can never start writing to an
 * unintended server.
 */
export function readCutoverConfig(env: CutoverEnv = import.meta.env): CutoverConfig {
  const flag = env.VITE_SERVER_AUTHORITATIVE ?? env.VITE_CUTOVER_WRITE;
  if (!isTruthy(flag)) {
    return {
      enabled: false,
      baseUrl: null,
      workspaceId: null,
      reason: "cutover flag is off",
    };
  }

  const baseUrl = firstString(env, ["VITE_CUTOVER_BASE_URL", "VITE_API_BASE_URL"]);
  if (!baseUrl) {
    return {
      enabled: false,
      baseUrl: null,
      workspaceId: null,
      reason: "cutover flag is set but no base URL is configured",
    };
  }

  const workspaceId = firstString(env, [
    "VITE_CUTOVER_WORKSPACE_ID",
    "VITE_WORKSPACE_ID",
  ]);
  if (!workspaceId) {
    return {
      enabled: false,
      baseUrl: null,
      workspaceId: null,
      reason: "cutover flag is set but no workspace id is configured",
    };
  }

  return {
    enabled: true,
    baseUrl: baseUrl.replace(/\/+$/, ""),
    workspaceId,
    reason: "cutover flag, base URL, and workspace id are configured",
  };
}
