import { readDb } from "@/services/transport";
import { scopeDatabaseToWorkspace } from "@/features/collaboration/access";
import { buildInsights, type InsightsFilters, type InsightsResult } from "./lib";

export const insightsApi = {
  get: (filters: InsightsFilters): Promise<InsightsResult> =>
    readDb((db) => buildInsights(scopeDatabaseToWorkspace(db), filters)),
};
