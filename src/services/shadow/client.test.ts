import { describe, expect, it, vi } from "vitest";
import { createShadowClient, ShadowHttpError } from "./client";
import type { ShadowReadPath } from "./types";

const projects: ShadowReadPath = {
  collection: "projects",
  path: "projects",
  naturalKeys: ["title"],
  description: "test",
};

function response(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

describe("shadow HTTP client", () => {
  it("issues a GET with the workspace header and pages through results", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    const pages = [
      response({
        items: [{ id: "a", title: "A" }],
        page: 1,
        pageSize: 1,
        totalItems: 2,
        totalPages: 2,
        hasNextPage: true,
      }),
      response({
        items: [{ id: "b", title: "B" }],
        page: 2,
        pageSize: 1,
        totalItems: 2,
        totalPages: 2,
        hasNextPage: false,
      }),
    ];
    const fetchImpl = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
      calls.push({ url: String(url), init: init ?? {} });
      return pages[calls.length - 1];
    });

    const client = createShadowClient({
      baseUrl: "http://127.0.0.1:8011/",
      workspaceId: "ws-server",
      fetchImpl: fetchImpl as unknown as typeof fetch,
    });
    const page = await client.list(projects, { pageSize: 1 });

    expect(page.items.map((item) => item.title)).toEqual(["A", "B"]);
    expect(calls).toHaveLength(2);
    expect(calls[0].url).toBe(
      "http://127.0.0.1:8011/api/v1/workspaces/ws-server/projects?page=1&pageSize=1",
    );
    expect(calls[0].init.method).toBe("GET");
    expect(calls[0].init.headers).toMatchObject({
      Accept: "application/json",
      "X-Workspace-Id": "ws-server",
    });
    expect("body" in calls[0].init).toBe(false);
    expect(client.stats().requests).toBe(2);
    expect(client.stats().writeRequests).toBe(0);
    expect(client.stats().byMethod).toEqual({ GET: 2 });
  });

  it("has no write surface at all", () => {
    const client = createShadowClient({
      baseUrl: "http://127.0.0.1:8011",
      workspaceId: "ws-server",
      fetchImpl: (async () => response({ items: [] })) as unknown as typeof fetch,
    });
    expect(Object.keys(client).sort()).toEqual(["kind", "list", "stats"]);
    expect("mutate" in client).toBe(false);
    expect("post" in client).toBe(false);
    expect("patch" in client).toBe(false);
    expect("delete" in client).toBe(false);
  });

  it("surfaces a non-2xx response as a counted read error", async () => {
    const client = createShadowClient({
      baseUrl: "http://127.0.0.1:8011",
      workspaceId: "ws-server",
      fetchImpl: (async () => response({ detail: "nope" }, 404)) as unknown as typeof fetch,
    });

    await expect(client.list(projects)).rejects.toBeInstanceOf(ShadowHttpError);
    expect(client.stats().requests).toBe(1);
    expect(client.stats().writeRequests).toBe(0);
  });

  it("rejects a payload without an items array", async () => {
    const client = createShadowClient({
      baseUrl: "http://127.0.0.1:8011",
      workspaceId: "ws-server",
      fetchImpl: (async () => response({ detail: "wrong shape" })) as unknown as typeof fetch,
    });
    await expect(client.list(projects)).rejects.toThrow(/no items array/);
  });
});
