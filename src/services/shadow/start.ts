import { createShadowClient } from "./client";
import { readShadowConfig } from "./config";
import { runShadowComparison } from "./runner";
import type { ShadowReport, ShadowRuntimeConfig } from "./types";

let windowStarted = false;

/** Test helper: allow another shadow window in the same process. */
export function resetShadowReadWindowForTests(): void {
  windowStarted = false;
}

/**
 * Start one shadow window for this page load. Returns `null` when the feature
 * flag is off (the default), so local-only users issue no network request.
 */
export function startShadowReadWindow(
  config: ShadowRuntimeConfig = readShadowConfig(),
): Promise<ShadowReport> | null {
  if (!config.enabled || !config.baseUrl || !config.workspaceId) return null;
  if (windowStarted) return null;
  windowStarted = true;

  // The local transport pulls in the seed graph and the optional cutover
  // adapter. Import it only inside a real shadow window so a disabled flag
  // stays cheap for the app and for the config test.
  return (async () => {
    const { transport } = await import("@/services/transport");
    const client = createShadowClient({
      baseUrl: config.baseUrl as string,
      workspaceId: config.workspaceId as string,
    });

    return runShadowComparison({
      readLocal: transport.read,
      client,
      workspaceId: config.workspaceId as string,
      budgetMs: config.budgetMs,
      iterations: config.iterations,
      logger: {
        warn(event, detail) {
          console.warn(`[shadow] ${event}`, detail);
        },
      },
    });
  })();
}
