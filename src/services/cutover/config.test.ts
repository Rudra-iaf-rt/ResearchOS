import { describe, expect, it } from "vitest";
import { readCutoverConfig } from "./config";

describe("cutover configuration", () => {
  it("defaults to local mode with no flag", () => {
    const config = readCutoverConfig({});
    expect(config).toMatchObject({
      enabled: false,
      baseUrl: null,
      workspaceId: null,
    });
    expect(config.reason).toContain("off");
  });

  it("stays local when the flag is set without a base URL or workspace", () => {
    expect(readCutoverConfig({ VITE_SERVER_AUTHORITATIVE: "1" }).enabled).toBe(false);
    expect(
      readCutoverConfig({
        VITE_SERVER_AUTHORITATIVE: "1",
        VITE_CUTOVER_BASE_URL: "http://127.0.0.1:8011",
      }).enabled,
    ).toBe(false);
    expect(
      readCutoverConfig({
        VITE_SERVER_AUTHORITATIVE: "1",
        VITE_CUTOVER_WORKSPACE_ID: "ws-server",
      }).enabled,
    ).toBe(false);
  });

  it("enables only with the flag, base URL, and workspace", () => {
    const config = readCutoverConfig({
      VITE_SERVER_AUTHORITATIVE: "true",
      VITE_CUTOVER_BASE_URL: "http://127.0.0.1:8011/",
      VITE_CUTOVER_WORKSPACE_ID: "  ws-server  ",
    });
    expect(config).toEqual({
      enabled: true,
      baseUrl: "http://127.0.0.1:8011",
      workspaceId: "ws-server",
      reason: "cutover flag, base URL, and workspace id are configured",
    });
  });

  it("accepts the VITE_CUTOVER_WRITE alias and the shared API variables", () => {
    const config = readCutoverConfig({
      VITE_CUTOVER_WRITE: "yes",
      VITE_API_BASE_URL: "http://127.0.0.1:8011",
      VITE_WORKSPACE_ID: "ws-server",
    });
    expect(config.enabled).toBe(true);
    expect(config.baseUrl).toBe("http://127.0.0.1:8011");
    expect(config.workspaceId).toBe("ws-server");
  });

  it("treats falsey values as off", () => {
    for (const value of ["0", "false", "no", "off", false, 0]) {
      const config = readCutoverConfig({
        VITE_SERVER_AUTHORITATIVE: value,
        VITE_CUTOVER_BASE_URL: "http://127.0.0.1:8011",
        VITE_CUTOVER_WORKSPACE_ID: "ws-server",
      });
      expect(config.enabled).toBe(false);
    }
  });
});
