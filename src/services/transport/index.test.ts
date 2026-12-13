import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * Exercise the real selector in `@/services/transport`, not the cutover
 * factory. The selector reads `import.meta.env` once at module evaluation, so
 * every case resets the module registry after stubbing the environment.
 */

const WORKSPACE_ID = "0192f5c0-0000-7000-8000-000000000002";

async function loadSelector() {
  vi.resetModules();
  return import("@/services/transport");
}

function stubCutoverEnv(overrides: Record<string, string> = {}) {
  vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "true");
  vi.stubEnv("VITE_CUTOVER_BASE_URL", "http://127.0.0.1:8011");
  vi.stubEnv("VITE_CUTOVER_WORKSPACE_ID", WORKSPACE_ID);
  for (const [name, value] of Object.entries(overrides)) {
    vi.stubEnv(name, value);
  }
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("transport selector", () => {
  // The first dynamic import pays the cold Vite transform cost. Under a fully
  // parallel suite on a busy filesystem that can exceed the 5s default.
  it("selects the local adapter when no cutover flag is present", async () => {
    const { transport } = await loadSelector();

    expect(transport.kind).toBe("local");
  }, 20_000);

  it("keeps the local adapter when the flag is off even if a server is configured", async () => {
    vi.stubEnv("VITE_CUTOVER_BASE_URL", "http://127.0.0.1:8011");
    vi.stubEnv("VITE_CUTOVER_WORKSPACE_ID", WORKSPACE_ID);

    const { transport } = await loadSelector();

    expect(transport.kind).toBe("local");
  });

  it("keeps the local adapter when the flag is on but the base URL is missing", async () => {
    vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "true");
    vi.stubEnv("VITE_CUTOVER_BASE_URL", "");
    vi.stubEnv("VITE_CUTOVER_WORKSPACE_ID", WORKSPACE_ID);

    const { transport } = await loadSelector();

    expect(transport.kind).toBe("local");
  });

  it("keeps the local adapter when the flag is on but the workspace is missing", async () => {
    vi.stubEnv("VITE_SERVER_AUTHORITATIVE", "true");
    vi.stubEnv("VITE_CUTOVER_BASE_URL", "http://127.0.0.1:8011");
    vi.stubEnv("VITE_CUTOVER_WORKSPACE_ID", "");

    const { transport } = await loadSelector();

    expect(transport.kind).toBe("local");
  });

  it("selects the cutover facade only when flag, base URL, and workspace are present", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    stubCutoverEnv();

    const { transport } = await loadSelector();

    expect(transport.kind).toBe("http");
    expect(transport.apiVersion).toBe("v1");
    // Selection is lazy: importing the boundary must not issue a request.
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("accepts the legacy cutover env names", async () => {
    vi.stubEnv("VITE_CUTOVER_WRITE", "yes");
    vi.stubEnv("VITE_API_BASE_URL", "http://127.0.0.1:8011/");
    vi.stubEnv("VITE_WORKSPACE_ID", WORKSPACE_ID);

    const { transport } = await loadSelector();

    expect(transport.kind).toBe("http");
  });

  it("re-evaluates the environment on each module load", async () => {
    const first = await loadSelector();
    expect(first.transport.kind).toBe("local");

    stubCutoverEnv();
    const second = await loadSelector();
    expect(second.transport.kind).toBe("http");

    vi.unstubAllEnvs();
    const third = await loadSelector();
    expect(third.transport.kind).toBe("local");
  });

  it("routes the read and mutate aliases through the selected local adapter", async () => {
    const { mutateThroughTransport, readThroughTransport } = await loadSelector();

    await mutateThroughTransport((db) => {
      db.projects.push({
        id: "selector-local-project",
        title: "Selector local project",
        description: "",
        objectives: [],
        status: "planning",
        startDate: "2026-01-01",
        targetDate: "2026-02-01",
        tags: [],
        progress: 0,
        accent: "teal",
      } as never);
    });

    const titles = await readThroughTransport((db) =>
      db.projects.map((project) => project.title),
    );

    expect(titles).toContain("Selector local project");
  });
});
