import { mutateDb, readDb, wait } from "@/services/mock/client";
import {
  API_V1_PREFIX,
  type WorkspaceTransport,
} from "@/services/contracts";

/**
 * Local-first transport adapter.
 *
 * Feature services use `transport` rather than importing the mock database
 * directly. The adapter currently reads and writes `researchos.demo.db.v1`
 * through the mock client; a future `HttpTransport` will implement the same
 * contract against `/api/v1`.
 */
export const transport: WorkspaceTransport = {
  kind: "local",
  apiVersion: "v1",
  read: readDb,
  mutate: mutateDb,
};

/**
 * Boundary aliases retained for feature services that already use the
 * `readDb`/`mutateDb` call shape. They point at the transport contract, not at
 * the mock client, so a future `HttpTransport` can replace the adapter in one
 * place. New code should prefer `transport.read` / `transport.mutate`.
 */
export const readThroughTransport = readDb;
export const mutateThroughTransport = mutateDb;
export { readThroughTransport as readDb, mutateThroughTransport as mutateDb };

export { API_V1_PREFIX };
export type { WorkspaceTransport };
export { wait };
