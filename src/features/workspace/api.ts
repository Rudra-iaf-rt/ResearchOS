import type { Person } from "@/types";
import { transport } from "@/services/transport";
import { buildPersonDirectory } from "@/services/domain/directory";

export const workspaceApi = {
  /**
   * Workspace membership directory derived from people referenced by existing
   * records, so pages never import seeded arrays directly.
   */
  members: (): Promise<Person[]> =>
    transport.read((db) =>
      [...buildPersonDirectory(db).values()].sort((a, b) =>
        a.name.localeCompare(b.name),
      ),
    ),
};
