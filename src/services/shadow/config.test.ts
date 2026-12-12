import { describe, expect, it } from "vitest";
import { readShadowConfig } from "./config";

describe("shadow feature flag", () => {
  it("is off by default", () => {
    expect(readShadowConfig({}).enabled).toBe(false);
    expect(readShadowConfig({ VITE_SHADOW_READ: "0" }).enabled).toBe(false);
    expect(readShadowConfig({ VITE_SHADOW_READ: "false" }).enabled).toBe(false);
  });

  it("stays off when the flag is set without a base URL or workspace", () => {
    expect(readShadowConfig({ VITE_SHADOW_READ: "1" }).enabled).toBe(false);
    expect(
      readShadowConfig({
        VITE_SHADOW_READ: "1",
        VITE_SHADOW_BASE_URL: "http://127.0.0.1:8011",
      }).enabled,
    ).toBe(false);
    expect(
      readShadowConfig({
        VITE_SHADOW_READ: "1",
        VITE_SHADOW_WORKSPACE_ID: "ws-server",
      }).enabled,
    ).toBe(false);
  });

  it("enables only with an explicit flag and full configuration", () => {
    const config = readShadowConfig({
      VITE_SHADOW_READ: "true",
      VITE_SHADOW_BASE_URL: "http://127.0.0.1:8011/",
      VITE_SHADOW_WORKSPACE_ID: "ws-server",
      VITE_SHADOW_BUDGET_MS: "9000",
      VITE_SHADOW_ITERATIONS: "4",
    });
    expect(config).toEqual({
      enabled: true,
      baseUrl: "http://127.0.0.1:8011/",
      workspaceId: "ws-server",
      budgetMs: 9000,
      iterations: 4,
    });
  });

  it("falls back to safe defaults for invalid numeric settings", () => {
    const config = readShadowConfig({
      VITE_SHADOW_READ: "on",
      VITE_SHADOW_BASE_URL: "http://127.0.0.1:8011",
      VITE_SHADOW_WORKSPACE_ID: "ws-server",
      VITE_SHADOW_BUDGET_MS: "-1",
      VITE_SHADOW_ITERATIONS: "nope",
    });
    expect(config.budgetMs).toBe(5000);
    expect(config.iterations).toBe(1);
  });

  it("returns no window when the feature is disabled", async () => {
    const { resetShadowReadWindowForTests, startShadowReadWindow } = await import("./start");
    resetShadowReadWindowForTests();
    expect(
      startShadowReadWindow({
        enabled: false,
        baseUrl: null,
        workspaceId: null,
        budgetMs: 5000,
        iterations: 1,
      }),
    ).toBeNull();
  });

  it("does not create a window when configuration is incomplete", async () => {
    const { resetShadowReadWindowForTests, startShadowReadWindow } = await import("./start");
    resetShadowReadWindowForTests();
    expect(
      startShadowReadWindow({
        enabled: true,
        baseUrl: null,
        workspaceId: "ws-server",
        budgetMs: 5000,
        iterations: 1,
      }),
    ).toBeNull();
  });
});
