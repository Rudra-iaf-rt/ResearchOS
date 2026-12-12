import { describe, expect, it } from "vitest";
import {
  createCutoverClient,
  CutoverAbortedError,
  CutoverCircuitOpenError,
  CutoverHttpError,
  CutoverTimeoutError,
} from "./client";
import type { CutoverBatchOperation } from "./types";

const BASE_URL = "http://127.0.0.1:8011";
const WORKSPACE_ID = "ws-test";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function recorder(responses: Response[]) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const impl: typeof fetch = async (input, init) => {
    calls.push({ url: String(input), init });
    const response = responses.shift();
    if (!response) throw new Error("No queued response");
    return response;
  };
  return { calls, impl };
}

function headersOf(call: { init?: RequestInit }): Record<string, string> {
  return (call.init?.headers ?? {}) as Record<string, string>;
}

describe("cutover client", () => {
  it("POSTs a create with workspace, content type, and an idempotency key", async () => {
    const { calls, impl } = recorder([jsonResponse({ id: "srv-1", version: 1 })]);
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    const row = await client.create("projects", { title: "Alpha" }, "key-1");
    expect(row).toMatchObject({ id: "srv-1", version: 1 });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(
      `${BASE_URL}/api/v1/workspaces/${WORKSPACE_ID}/projects`,
    );
    expect(calls[0].init?.method).toBe("POST");
    expect(headersOf(calls[0])).toMatchObject({
      "X-Workspace-Id": WORKSPACE_ID,
      "Idempotency-Key": "key-1",
      "Content-Type": "application/json",
    });
    expect(client.stats()).toMatchObject({ requests: 1, writes: 1, creates: 1 });
  });

  it("PATCHes with If-Match and DELETE with If-Match", async () => {
    const { calls, impl } = recorder([
      jsonResponse({ id: "srv-1", version: 2 }),
      new Response(null, { status: 204 }),
    ]);
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    await client.update("projects", "srv-1", { title: "Beta" }, 1);
    await client.remove("projects", "srv-1", 2);

    expect(calls[0].url).toBe(
      `${BASE_URL}/api/v1/workspaces/${WORKSPACE_ID}/projects/srv-1`,
    );
    expect(calls[0].init?.method).toBe("PATCH");
    expect(headersOf(calls[0])["If-Match"]).toBe('"1"');
    expect(calls[1].init?.method).toBe("DELETE");
    expect(headersOf(calls[1])["If-Match"]).toBe('"2"');
    expect(client.stats()).toMatchObject({ writes: 2, updates: 1, deletes: 1 });
  });

  it("POSTs an atomic batch to the batch endpoint with one idempotency key", async () => {
    const { calls, impl } = recorder([
      jsonResponse({
        results: [
          {
            index: 0,
            op: "create",
            collection: "projects",
            id: "srv-1",
            version: 1,
            clientRef: "projects:p1",
          },
        ],
      }),
    ]);
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    const body = await client.batch(
      [
        {
          op: "create",
          collection: "projects",
          clientRef: "projects:p1",
          data: { title: "Alpha" },
        },
      ],
      "batch-key-1",
    );

    expect(body.results[0]).toMatchObject({ id: "srv-1", clientRef: "projects:p1" });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(
      `${BASE_URL}/api/v1/workspaces/${WORKSPACE_ID}/batch-mutations`,
    );
    expect(calls[0].init?.method).toBe("POST");
    expect(headersOf(calls[0])).toMatchObject({
      "X-Workspace-Id": WORKSPACE_ID,
      "Idempotency-Key": "batch-key-1",
      "Content-Type": "application/json",
    });
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({
      operations: [
        {
          op: "create",
          collection: "projects",
          clientRef: "projects:p1",
          data: { title: "Alpha" },
        },
      ],
    });
    expect(client.stats()).toMatchObject({ requests: 1, writes: 1, creates: 1 });
  });

  it("rejects a batch response without a results array", async () => {
    const { impl } = recorder([jsonResponse({ ok: true })]);
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    await expect(client.batch([], "batch-key-2")).rejects.toBeInstanceOf(
      CutoverHttpError,
    );
    expect(client.stats()).toMatchObject({ errors: 1, writes: 1 });
  });

  it("pages through a list response until every page is read", async () => {
    const { calls, impl } = recorder([
      jsonResponse({ items: [{ id: "1" }], totalPages: 2, hasNextPage: true }),
      jsonResponse({ items: [{ id: "2" }], totalPages: 2, hasNextPage: false }),
    ]);
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
      pageSize: 1,
    });

    const rows = await client.list("projects");
    expect(rows.map((row) => row.id)).toEqual(["1", "2"]);
    expect(calls).toHaveLength(2);
    expect(calls[0].url).toContain("page=1&pageSize=1");
    expect(calls[1].url).toContain("page=2&pageSize=1");
    expect(client.stats()).toMatchObject({ requests: 2, writes: 0 });
  });

  it("counts a 409 as a conflict and raises a typed error", async () => {
    const { impl } = recorder([
      jsonResponse({ detail: "Version conflict" }, 409),
    ]);
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    await expect(
      client.update("projects", "srv-1", { title: "Beta" }, 1),
    ).rejects.toBeInstanceOf(CutoverHttpError);
    expect(client.stats()).toMatchObject({ conflicts: 1, errors: 1, updates: 0 });
  });

  it("raises a status-0 error when the request never gets a response", async () => {
    const impl: typeof fetch = async () => {
      throw new Error("ECONNREFUSED");
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    await expect(client.list("projects")).rejects.toMatchObject({ status: 0 });
    expect(client.stats()).toMatchObject({ errors: 1, requests: 1 });
  });
});

const OPERATIONS: CutoverBatchOperation[] = [
  {
    op: "create",
    collection: "projects",
    clientRef: "projects:p1",
    data: { title: "Alpha" },
  },
];

function batchBody(id = "srv-1") {
  return {
    results: [
      {
        index: 0,
        op: "create",
        collection: "projects",
        id,
        version: 1,
        clientRef: "projects:p1",
      },
    ],
  };
}

describe("cutover client reliability (WP-2)", () => {
  it("retries a batch after a lost response with the exact same key and body", async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = async (input, init) => {
      calls.push({ url: String(input), init });
      if (calls.length === 1) throw new Error("socket hang up");
      return jsonResponse(batchBody());
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
      retry: { maxAttempts: 2, baseDelayMs: 5 },
      sleep: async () => {},
    });

    const body = await client.batch(OPERATIONS, "stable-key");
    expect(body.results[0]).toMatchObject({ id: "srv-1", clientRef: "projects:p1" });
    expect(calls).toHaveLength(2);
    expect(headersOf(calls[0])["Idempotency-Key"]).toBe("stable-key");
    expect(headersOf(calls[1])["Idempotency-Key"]).toBe("stable-key");
    expect(calls[0].init?.body).toBe(calls[1].init?.body);
    expect(client.stats()).toMatchObject({ requests: 2, retries: 1, creates: 1 });
  });

  it("retries a transient 503 with the same key", async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = async (input, init) => {
      calls.push({ url: String(input), init });
      return calls.length === 1
        ? jsonResponse({ detail: "busy" }, 503)
        : jsonResponse(batchBody());
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
      retry: { maxAttempts: 2, baseDelayMs: 5 },
      sleep: async () => {},
    });

    await client.batch(OPERATIONS, "same-key");
    expect(calls).toHaveLength(2);
    expect(headersOf(calls[0])["Idempotency-Key"]).toBe(
      headersOf(calls[1])["Idempotency-Key"],
    );
  });

  it("never retries validation, authorization, or version conflicts", async () => {
    const cases: Array<[number, string]> = [
      [401, "UNAUTHENTICATED"],
      [403, "FORBIDDEN"],
      [409, "VERSION_CONFLICT"],
      [422, "VALIDATION_ERROR"],
      [428, "PRECONDITION_REQUIRED"],
    ];
    for (const [status, code] of cases) {
      const calls: Array<{ url: string; init?: RequestInit }> = [];
      const impl: typeof fetch = async (input, init) => {
        calls.push({ url: String(input), init });
        return jsonResponse({ code, detail: "rejected" }, status);
      };
      const client = createCutoverClient({
        baseUrl: BASE_URL,
        workspaceId: WORKSPACE_ID,
        fetchImpl: impl,
        retry: { maxAttempts: 4, baseDelayMs: 1 },
        sleep: async () => {},
      });

      await expect(client.batch(OPERATIONS, "key")).rejects.toBeInstanceOf(CutoverHttpError);
      expect(calls).toHaveLength(1);
      expect(client.stats().retries).toBe(0);
    }
  });

  it("times out an in-flight batch without claiming the server did not commit", async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = (_input, init) => {
      calls.push({ url: String(_input), init });
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      });
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
      timeoutMs: 10,
    });

    await expect(client.batch(OPERATIONS, "key")).rejects.toBeInstanceOf(CutoverTimeoutError);
    expect(calls).toHaveLength(1);
    expect(client.stats()).toMatchObject({ requests: 1, retries: 0 });
  });

  it("reports that a cancelled batch had already been sent", async () => {
    const controller = new AbortController();
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = (_input, init) => {
      calls.push({ url: String(_input), init });
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
        queueMicrotask(() => controller.abort());
      });
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    await expect(
      client.batch(OPERATIONS, "key", { signal: controller.signal }),
    ).rejects.toMatchObject({ name: "CutoverAbortedError", requestSent: true });
    await expect(
      client.batch(OPERATIONS, "key", { signal: controller.signal }),
    ).rejects.toBeInstanceOf(CutoverAbortedError);
  });

  it("does not send a pre-aborted batch", async () => {
    const controller = new AbortController();
    controller.abort();
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = async (input, init) => {
      calls.push({ url: String(input), init });
      return jsonResponse(batchBody());
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
    });

    await expect(
      client.batch(OPERATIONS, "key", { signal: controller.signal }),
    ).rejects.toMatchObject({ name: "CutoverAbortedError", requestSent: false });
    expect(calls).toHaveLength(0);
  });

  it("opens the circuit and only probes half-open after the cooldown", async () => {
    let down = true;
    let clock = 0;
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = async (input, init) => {
      calls.push({ url: String(input), init });
      return down
        ? jsonResponse({ detail: "down" }, 503)
        : jsonResponse({ items: [], totalPages: 1, hasNextPage: false });
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
      now: () => clock,
      retry: { maxAttempts: 1 },
      circuit: { failureThreshold: 2, cooldownMs: 1000 },
    });

    await expect(client.list("projects")).rejects.toBeInstanceOf(CutoverHttpError);
    await expect(client.list("projects")).rejects.toBeInstanceOf(CutoverHttpError);
    expect(client.breaker?.()).toMatchObject({ state: "open", failures: 2 });
    expect(calls).toHaveLength(2);

    // Open circuit: fail fast without touching the network.
    await expect(client.list("projects")).rejects.toBeInstanceOf(CutoverCircuitOpenError);
    expect(calls).toHaveLength(2);

    down = false;
    clock = 1000;
    await expect(client.list("projects")).resolves.toEqual([]);
    expect(calls).toHaveLength(3);
    expect(client.breaker?.()).toMatchObject({ state: "closed", failures: 0 });
  });

  it("bounds pagination when hasNextPage never becomes false", async () => {
    let page = 0;
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const impl: typeof fetch = async (input, init) => {
      calls.push({ url: String(input), init });
      page += 1;
      return jsonResponse({
        items: [{ id: `p${page}` }],
        totalPages: 1,
        hasNextPage: true,
      });
    };
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: impl,
      maxPages: 3,
    });

    await expect(client.list("projects")).rejects.toThrow(/safety limit/);
    expect(calls).toHaveLength(3);
  });

  it("rejects malformed pagination metadata", async () => {
    const malformed = [
      { items: [], totalPages: "many", hasNextPage: false },
      { items: [], totalPages: 1, hasNextPage: "yes" },
      { items: [], totalPages: Number.POSITIVE_INFINITY, hasNextPage: false },
      { items: [], totalPages: 1.5, hasNextPage: false },
    ];
    for (const body of malformed) {
      const client = createCutoverClient({
        baseUrl: BASE_URL,
        workspaceId: WORKSPACE_ID,
        fetchImpl: async () => jsonResponse(body),
      });
      await expect(client.list("projects")).rejects.toThrow(/malformed/);
    }
  });

  it("rejects a repeated page instead of looping forever", async () => {
    let calls = 0;
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: async () => {
        calls += 1;
        return jsonResponse({ items: [{ id: "same" }], totalPages: 99, hasNextPage: true });
      },
    });

    await expect(client.list("projects")).rejects.toThrow(/repeated page/);
    expect(calls).toBe(2);
  });

  it("rejects duplicate ids across pages instead of merging them", async () => {
    let page = 0;
    const client = createCutoverClient({
      baseUrl: BASE_URL,
      workspaceId: WORKSPACE_ID,
      fetchImpl: async () => {
        page += 1;
        return jsonResponse(
          page === 1
            ? { items: [{ id: "dup", title: "first" }], totalPages: 2, hasNextPage: true }
            : { items: [{ id: "dup", title: "second" }], totalPages: 2, hasNextPage: false },
        );
      },
    });

    await expect(client.list("projects")).rejects.toThrow(/duplicate id/);
  });
});
