import { transport } from "@/services/transport";
import { isActiveWorkspaceRecord } from "@/features/collaboration/access";
import { scanArtifacts, type ArtifactOption } from "./lib";

export const artifactsApi = {
  list: (): Promise<ArtifactOption[]> =>
    transport.read((db) =>
      scanArtifacts(db).filter((artifact) => {
        const record = (
          db as unknown as Record<string, Array<{ id?: string; workspaceId?: string }>>
        )[artifact.type === "project" ? "projects" : `${artifact.type}s`];
        const source = Array.isArray(record)
          ? record.find((item) => item.id === artifact.id)
          : undefined;
        return !source || isActiveWorkspaceRecord(db, source);
      }),
    ),
};
