import { API_V1_PREFIX } from "@/services/contracts";
import type {
  ShadowListPage,
  ShadowReadClient,
  ShadowReadPath,
  ShadowRequestStats,
  ShadowRow,
} from "./types";

export class ShadowHttpError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly path: string,
  ) {
    super(message);
    this.name = "ShadowHttpError";
  }
}

export interface ShadowClientOptions {
  /** Origin such as `http://127.0.0.1:8000`; no trailing slash required. */
  baseUrl: string;
  workspaceId: string;
  /** Injectable for tests. Defaults to `globalThis.fetch`. */
  fetchImpl?: typeof fetch;
  now?: () => number;
  pageSize?: number;
}

interface PaginatedBody {
  items?: unknown;
  page?: number;
  pageSize?: number;
  totalItems?: number;
  totalPages?: number;
  hasNextPage?: boolean;
  hasPreviousPage?: boolean;
}

/**
 * Read-only shadow client.
 *
 * The object intentionally exposes only `list` (GET). There is no `mutate`,
 * `post`, `patch`, or `delete` method to misuse, so the shadow path cannot
 * produce server write traffic even if a caller asks it to.
 */
export function createShadowClient(options: ShadowClientOptions): ShadowReadClient {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  if (typeof fetchImpl !== "function") {
    throw new Error("The shadow client needs a fetch implementation.");
  }
  const now = options.now ?? (() => Date.now());
  const baseUrl = options.baseUrl.replace(/\/+$/, "");
  const defaultPageSize = options.pageSize ?? 200;
  const counters = {
    requests: 0,
    totalDurationMs: 0,
    byMethod: {} as Record<string, number>,
  };

  async function list(
    path: ShadowReadPath,
    listOptions: { pageSize?: number } = {},
  ): Promise<ShadowListPage> {
    const pageSize = listOptions.pageSize ?? defaultPageSize;
    const items: ShadowRow[] = [];
    let page = 1;
    let totalPages = 1;
    let totalItems = 0;
    let hasNextPage = false;

    do {
      const url =
        `${baseUrl}${API_V1_PREFIX}/workspaces/${encodeURIComponent(options.workspaceId)}` +
        `/${encodeURIComponent(path.path)}?page=${page}&pageSize=${pageSize}`;
      const started = now();
      const response = await fetchImpl(url, {
        method: "GET",
        headers: {
          Accept: "application/json",
          "X-Workspace-Id": options.workspaceId,
        },
      });
      const durationMs = Math.max(0, now() - started);
      counters.requests += 1;
      counters.totalDurationMs += durationMs;
      counters.byMethod.GET = (counters.byMethod.GET ?? 0) + 1;

      if (!response.ok) {
        throw new ShadowHttpError(
          `Shadow read of ${path.collection} failed with ${response.status}.`,
          response.status,
          path.path,
        );
      }

      const body = (await response.json()) as PaginatedBody;
      if (!Array.isArray(body.items)) {
        throw new ShadowHttpError(
          `Shadow read of ${path.collection} returned no items array.`,
          response.status,
          path.path,
        );
      }
      items.push(...(body.items as ShadowRow[]));
      totalItems = typeof body.totalItems === "number" ? body.totalItems : items.length;
      totalPages = typeof body.totalPages === "number" ? Math.max(1, body.totalPages) : 1;
      hasNextPage = Boolean(body.hasNextPage);
      page += 1;
    } while (hasNextPage || page <= totalPages);

    return {
      items,
      page: 1,
      pageSize,
      totalItems,
      totalPages,
      hasNextPage: false,
      hasPreviousPage: false,
    };
  }

  return {
    kind: "shadow-http",
    list,
    stats(): ShadowRequestStats {
      return {
        requests: counters.requests,
        writeRequests: 0,
        totalDurationMs: counters.totalDurationMs,
        byMethod: { ...counters.byMethod },
      };
    },
  };
}
