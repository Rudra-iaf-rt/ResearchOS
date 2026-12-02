import { readDb } from "@/services/mock/client";
import { buildInsights, type InsightsFilters, type InsightsResult } from "./lib";

export const insightsApi = {
  get: (filters: InsightsFilters): Promise<InsightsResult> =>
    readDb((db) => buildInsights(db, filters)),
};
