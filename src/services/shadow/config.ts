import type { ShadowRuntimeConfig } from "./types";

export const SHADOW_FLAG_NAME = "VITE_SHADOW_READ";
export const DEFAULT_SHADOW_RUNTIME_BUDGET_MS = 5_000;

type ShadowEnv = Record<string, string | boolean | undefined>;

const TRUTHY = new Set(["1", "true", "yes", "on"]);

function text(value: string | boolean | undefined): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function positiveInteger(value: string | boolean | undefined, fallback: number): number {
  const parsed = Number.parseInt(String(value ?? ""), 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

/**
 * Resolve the shadow feature flag. Shadow reads are off unless the flag is
 * explicitly truthy *and* both a base URL and workspace id are configured.
 * Rollback is therefore a single flag flip back to local-only behaviour.
 */
export function readShadowConfig(
  env: ShadowEnv = import.meta.env as unknown as ShadowEnv,
): ShadowRuntimeConfig {
  const flag = text(env[SHADOW_FLAG_NAME])?.toLowerCase() ?? "";
  const baseUrl =
    text(env.VITE_SHADOW_BASE_URL) ?? text(env.VITE_API_BASE_URL) ?? null;
  const workspaceId =
    text(env.VITE_SHADOW_WORKSPACE_ID) ?? text(env.VITE_WORKSPACE_ID) ?? null;
  const budgetMs = positiveInteger(
    env.VITE_SHADOW_BUDGET_MS,
    DEFAULT_SHADOW_RUNTIME_BUDGET_MS,
  );
  const iterations = positiveInteger(env.VITE_SHADOW_ITERATIONS, 1);
  return {
    enabled: TRUTHY.has(flag) && baseUrl !== null && workspaceId !== null,
    baseUrl,
    workspaceId,
    budgetMs,
    iterations,
  };
}
