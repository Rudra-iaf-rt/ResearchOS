import { mutateDb, readDb, wait } from "@/services/mock/client";
import {
  API_V1_PREFIX,
  type WorkspaceTransport,
} from "@/services/contracts";
import type { ResearchDatabase } from "@/types";
import { readCutoverConfig } from "@/services/cutover/config";

/**
 * Local-first transport adapter.
 *
 * Feature services use `transport` rather than importing the mock database
 * directly. By default the adapter reads and writes `researchos.demo.db.v1`
 * through the mock client. WP-12 adds an opt-in cutover adapter: when
 * `VITE_SERVER_AUTHORITATIVE` is set with a base URL and workspace, writes are
 * pushed to `/api/v1` before the local mirror is committed.
 *
 * The cutover module is imported lazily, and only when the flag is fully
 * configured. A default install therefore keeps the exact pre-cutover import
 * graph and still issues no network request. The local adapter below is
 * unchanged and remains the default and the rollback target.
 */
const localTransport: WorkspaceTransport = {
  kind: "local",
  apiVersion: "v1",
  read: readDb,
  mutate: mutateDb,
};

const cutoverConfig = readCutoverConfig();
const cutoverConfigured = Boolean(
  cutoverConfig.enabled && cutoverConfig.baseUrl && cutoverConfig.workspaceId,
);

let cutoverTransport: WorkspaceTransport | null = null;
let cutoverLoading: Promise<WorkspaceTransport> | null = null;

async function resolveCutover(): Promise<WorkspaceTransport> {
  if (cutoverTransport) return cutoverTransport;
  if (!cutoverLoading) {
    cutoverLoading = import("@/services/cutover")
      .then(async (module) => {
        const context = module.maybeCreateCutoverContext();
        if (!context) {
          throw new Error(
            "Cutover is configured but the write-through transport could not be created.",
          );
        }
        if (module.createLocalStorageJournalStore(context.workspaceId).load()) {
          throw new Error(
            "A change from the previous cutover mirror needs reconciliation before this workspace can sync.",
          );
        }
        await context.transport.recover();
        if (context.sync.checkpoint() === null) {
          await context.sync.resync();
        } else {
          try {
            await context.sync.pull();
          } catch (error) {
            if (!(error instanceof module.CutoverSyncCursorError)) throw error;
            await context.sync.resync();
          }
        }
        cutoverTransport = context.transport;
        return cutoverTransport;
      })
      .finally(() => {
        cutoverLoading = null;
      });
  }
  return cutoverLoading;
}

const cutoverTransportFacade: WorkspaceTransport = {
  kind: "http",
  apiVersion: "v1",
  async read<T>(selector: (db: ResearchDatabase) => T): Promise<T> {
    return (await resolveCutover()).read(selector);
  },
  async mutate<T>(updater: (db: ResearchDatabase) => T): Promise<T> {
    return (await resolveCutover()).mutate(updater);
  },
};

export const transport: WorkspaceTransport = cutoverConfigured
  ? cutoverTransportFacade
  : localTransport;

/**
 * Boundary aliases retained for feature services that already use the
 * `readDb`/`mutateDb` call shape. They delegate through the selected transport
 * so the cutover flag applies to every feature service in one place. New code
 * should prefer `transport.read` / `transport.mutate`.
 */
export function readThroughTransport<T>(
  selector: (db: ResearchDatabase) => T,
): Promise<T> {
  return transport.read(selector);
}

export function mutateThroughTransport<T>(
  updater: (db: ResearchDatabase) => T,
): Promise<T> {
  return transport.mutate(updater);
}

export { readThroughTransport as readDb, mutateThroughTransport as mutateDb };

export { API_V1_PREFIX };
export type { WorkspaceTransport };
export { wait };
