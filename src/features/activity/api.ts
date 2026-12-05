import { transport } from "@/services/transport";
import { isActiveWorkspaceRecord } from "@/features/collaboration/access";

export const activityApi = {
  list: () =>
    transport.read((db) =>
      db.activity.filter((event) => isActiveWorkspaceRecord(db, event)),
    ),
};
