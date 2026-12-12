/// <reference types="node" />
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { ResearchDatabase } from "@/types";
import { createShadowClient } from "./client";
import { SHADOW_READ_PATHS } from "./paths";
import { runShadowComparison } from "./runner";

/**
 * Real-server evidence harness for WP-11.
 *
 * It is skipped unless a running v1 server, a migrated workspace, and a v8
 * backup fixture are supplied:
 *
 *   RESEARCHOS_SHADOW_BASE_URL=http://127.0.0.1:8011
 *   RESEARCHOS_SHADOW_WORKSPACE_ID=<staging workspace uuid>
 *   RESEARCHOS_SHADOW_FIXTURE=backend/tests/fixtures/v8_workspace_backup.json
 *   RESEARCHOS_SHADOW_EXCLUSIONS=<json map of ETL warning ids>   (optional)
 *   RESEARCHOS_SHADOW_REPORT_OUT=shadow_evidence_report.json    (optional)
 */
const baseUrl = process.env.RESEARCHOS_SHADOW_BASE_URL ?? "";
const workspaceId = process.env.RESEARCHOS_SHADOW_WORKSPACE_ID ?? "";
const fixturePath = process.env.RESEARCHOS_SHADOW_FIXTURE ?? "";
const evidenceConfigured = Boolean(baseUrl && workspaceId && fixturePath);

describe.skipIf(!evidenceConfigured)("WP-11 real-server shadow evidence", () => {
  it(
    "produces an empty diff for every read path with zero server writes",
    async () => {
      const fixture = JSON.parse(readFileSync(resolve(fixturePath), "utf8")) as {
        payload?: Record<string, unknown>;
      };
      expect(fixture.payload).toBeTruthy();
      const database = fixture.payload as unknown as ResearchDatabase;

      const exclusionsPath = process.env.RESEARCHOS_SHADOW_EXCLUSIONS;
      const knownExcluded = exclusionsPath
        ? (JSON.parse(
            readFileSync(resolve(exclusionsPath), "utf8").replace(/^\uFEFF/, ""),
          ) as Record<string, string[]>)
        : {};

      const iterations = Number.parseInt(
        process.env.RESEARCHOS_SHADOW_ITERATIONS ?? "2",
        10,
      );
      const budgetMs = Number.parseInt(
        process.env.RESEARCHOS_SHADOW_BUDGET_MS ?? "15000",
        10,
      );

      const report = await runShadowComparison({
        readLocal: async (selector) => selector(database),
        client: createShadowClient({ baseUrl, workspaceId }),
        workspaceId,
        knownExcluded,
        iterations: Number.isFinite(iterations) && iterations > 0 ? iterations : 2,
        budgetMs: Number.isFinite(budgetMs) && budgetMs > 0 ? budgetMs : 15000,
        logger: {
          warn(event, detail) {
            console.warn(`[shadow-evidence] ${event} ${JSON.stringify(detail)}`);
          },
        },
      });

      const outPath = resolve(
        process.env.RESEARCHOS_SHADOW_REPORT_OUT ?? "shadow_evidence_report.json",
      );
      writeFileSync(outPath, `${JSON.stringify(report, null, 2)}\n`, "utf8");

      expect(report.summary.collections).toBe(SHADOW_READ_PATHS.length);
      expect(report.summary.serverRecords).toBeGreaterThan(0);
      expect(report.summary.errors).toBe(0);
      expect(report.summary.writeRequests).toBe(0);
      expect(report.summary.differences).toBe(0);
      expect(report.window.withinBudget).toBe(true);
      expect(report.passed).toBe(true);
    },
    120_000,
  );
});
