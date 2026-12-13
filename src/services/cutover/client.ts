import { API_V1_PREFIX } from "@/services/contracts";
import type {
  CutoverBatchOperation,
  CutoverBatchResponse,
  CutoverSyncPage,
  CutoverSyncSnapshot,
  CutoverWriteStats,
  ServerRow,
} from "./types";

export interface CutoverHttpErrorInit {
  /** The request exceeded its configured deadline. The outcome is unknown. */
  timedOut?: boolean;
  /** The caller aborted the request. */
  aborted?: boolean;
  /** The circuit breaker refused to send the request. */
  circuitOpen?: boolean;
  /** Server-requested delay before a retry, in milliseconds. */
  retryAfterMs?: number;
}

export class CutoverHttpError extends Error {
  readonly timedOut: boolean;
  readonly aborted: boolean;
  readonly circuitOpen: boolean;
  readonly retryAfterMs?: number;

  constructor(
    message: string,
    readonly status: number,
    readonly path: string,
    readonly body: unknown = null,
    init: CutoverHttpErrorInit = {},
  ) {
    super(message);
    this.name = "CutoverHttpError";
    this.timedOut = init.timedOut ?? false;
    this.aborted = init.aborted ?? false;
    this.circuitOpen = init.circuitOpen ?? false;
    this.retryAfterMs = init.retryAfterMs;
  }
}

/**
 * A request exceeded its deadline. A timeout proves only that no response was
 * received; it never proves the server did not commit. Callers must keep the
 * durable journal and replay the same idempotent batch.
 */
export class CutoverTimeoutError extends CutoverHttpError {
  constructor(message: string, path: string) {
    super(message, 0, path, null, { timedOut: true });
    this.name = "CutoverTimeoutError";
  }
}

/**
 * The caller cancelled the request. `requestSent` distinguishes a request that
 * definitely never left the client from one whose outcome is unknown.
 */
export class CutoverAbortedError extends CutoverHttpError {
  constructor(
    message: string,
    path: string,
    readonly requestSent: boolean,
  ) {
    super(message, 0, path, null, { aborted: true });
    this.name = "CutoverAbortedError";
  }
}

/** The circuit breaker is open, so no request was sent. */
export class CutoverCircuitOpenError extends CutoverHttpError {
  constructor(message: string, path: string) {
    super(message, 0, path, null, { circuitOpen: true });
    this.name = "CutoverCircuitOpenError";
  }
}

export interface CutoverRequestOptions {
  signal?: AbortSignal;
}

export interface CutoverRetryPolicy {
  /** Total attempts, including the first. Defaults to 1 (no retry). */
  maxAttempts?: number;
  /** First backoff delay in milliseconds. */
  baseDelayMs?: number;
  /** Upper bound for any backoff delay. */
  maxDelayMs?: number;
}

export interface CutoverCircuitPolicy {
  /** Consecutive transient failures that open the circuit. */
  failureThreshold?: number;
  /** Time in milliseconds before a half-open probe is allowed. */
  cooldownMs?: number;
}

export interface CutoverBreakerSnapshot {
  state: "closed" | "open" | "half-open";
  failures: number;
  openUntil: number | null;
}

export interface CutoverClientOptions {
  /** Origin such as `http://127.0.0.1:8000`; no trailing slash required. */
  baseUrl: string;
  workspaceId: string;
  /** Injectable for tests. Defaults to `globalThis.fetch`. */
  fetchImpl?: typeof fetch;
  now?: () => number;
  pageSize?: number;
  /** Per-attempt deadline in milliseconds. `0` disables the deadline. */
  timeoutMs?: number;
  /** Safe, bounded retries. Only idempotent requests are retried. */
  retry?: CutoverRetryPolicy;
  /** Opens after repeated transient failures instead of hammering a dead server. */
  circuit?: CutoverCircuitPolicy;
  /** Page budget for a single list read. */
  maxPages?: number;
  /** Injectable backoff for deterministic tests. */
  sleep?: (ms: number) => Promise<void>;
}

export interface CutoverClient {
  readonly kind: "cutover-http";
  list(path: string): Promise<ServerRow[]>;
  create(path: string, payload: Record<string, unknown>, idempotencyKey: string): Promise<ServerRow>;
  update(
    path: string,
    serverId: string,
    payload: Record<string, unknown>,
    version: number,
  ): Promise<ServerRow>;
  remove(path: string, serverId: string, version: number): Promise<void>;
  /**
   * Apply every operation in one transaction. `Idempotency-Key` covers the
   * whole batch, so a retry after a lost response replays the stored result.
   * Retries always reuse the same key and the same operation list.
   */
  batch(
    operations: readonly CutoverBatchOperation[],
    idempotencyKey: string,
    options?: CutoverRequestOptions,
  ): Promise<CutoverBatchResponse>;
  /** Pull one page of server changes after a durable checkpoint cursor. */
  sync(cursor: string | null, options?: CutoverRequestOptions): Promise<CutoverSyncPage>;
  /** Full resync payload used when a checkpoint is missing or invalid. */
  syncSnapshot(options?: CutoverRequestOptions): Promise<CutoverSyncSnapshot>;
  stats(): CutoverWriteStats;
  /** Current circuit state. Present on the real client and useful for tests. */
  breaker?(): CutoverBreakerSnapshot;
}

interface PaginatedBody {
  items?: unknown;
  totalPages?: unknown;
  hasNextPage?: unknown;
}

type RequestOptions = {
  body?: Record<string, unknown>;
  headers?: Record<string, string>;
  signal?: AbortSignal;
};

type RetryMode = "none" | "safe" | "idempotent";

const RETRYABLE_STATUS = new Set([408, 425, 429, 500, 502, 503, 504]);

function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    for (const key of ["detail", "message", "title"]) {
      const value = record[key];
      if (typeof value === "string" && value.trim() !== "") return value;
    }
  }
  return fallback;
}

function bodyCode(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const code = (body as Record<string, unknown>).code;
  return typeof code === "string" && code.trim() !== "" ? code : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function protocolError(message: string, url: string, status: number, body: unknown): CutoverHttpError {
  return new CutoverHttpError(message, status, url, body);
}

function parseSyncPage(body: unknown, url: string, status: number): CutoverSyncPage {
  if (!isRecord(body) || !Array.isArray(body.changes)) {
    throw protocolError("The sync endpoint returned no changes array.", url, status, body);
  }
  const changes = body.changes.map((change, index) => {
    if (!isRecord(change)) {
      throw protocolError(`Sync change ${index} is not an object.`, url, status, body);
    }
    const operation = change.operation;
    const id = change.id;
    const collection = change.collection;
    const version = change.version;
    if (
      (operation !== "upsert" && operation !== "delete") ||
      typeof id !== "string" ||
      typeof collection !== "string" ||
      typeof version !== "number" ||
      !Number.isInteger(version) ||
      version < 1
    ) {
      throw protocolError(`Sync change ${index} is malformed.`, url, status, body);
    }
    if (operation === "upsert" && !isRecord(change.record)) {
      throw protocolError(`Sync upsert ${index} has no record.`, url, status, body);
    }
    return {
      collection,
      id,
      operation,
      version,
      record: isRecord(change.record) ? change.record : undefined,
    } as const;
  });
  if (typeof body.cursor !== "string" || body.cursor === "") {
    throw protocolError("The sync endpoint returned no cursor.", url, status, body);
  }
  if (typeof body.hasMore !== "boolean") {
    throw protocolError("The sync endpoint returned no hasMore flag.", url, status, body);
  }
  return { changes, cursor: body.cursor, hasMore: body.hasMore };
}

function parseSyncSnapshot(
  body: unknown,
  url: string,
  status: number,
): CutoverSyncSnapshot {
  if (!isRecord(body) || !isRecord(body.collections)) {
    throw protocolError("The sync snapshot returned no collections.", url, status, body);
  }
  const collections: Record<string, ServerRow[]> = {};
  for (const [path, rows] of Object.entries(body.collections)) {
    if (!Array.isArray(rows) || !rows.every(isRecord)) {
      throw protocolError(`The sync snapshot collection ${path} is malformed.`, url, status, body);
    }
    collections[path] = rows as ServerRow[];
  }
  if (typeof body.cursor !== "string" || body.cursor === "") {
    throw protocolError("The sync snapshot returned no cursor.", url, status, body);
  }
  return { collections, cursor: body.cursor };
}

/** Transient failures are retryable; validation, auth, and conflicts are not. */
function isRetryableStatus(status: number, body: unknown): boolean {
  if (status === 0) return true;
  if (RETRYABLE_STATUS.has(status)) return true;
  // A key that is still in progress can be retried with the same key and body.
  return status === 409 && bodyCode(body) === "CONFLICT";
}

function parseRetryAfter(raw: string | null): number | undefined {
  if (!raw) return undefined;
  const seconds = Number(raw);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds * 1000;
  const date = Date.parse(raw);
  if (Number.isFinite(date)) return Math.max(0, date - Date.now());
  return undefined;
}

/**
 * Write-through client for the cutover rehearsal.
 *
 * Every retry is bounded and reuses the exact same method, body, and
 * Idempotency-Key. Only requests whose outcome is safe to repeat are retried:
 * reads, creates, and whole-batch mutations. Updates and deletes are never
 * blind-retried because a lost response advances the server version.
 */
export function createCutoverClient(options: CutoverClientOptions): CutoverClient {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  if (typeof fetchImpl !== "function") {
    throw new Error("The cutover client needs a fetch implementation.");
  }
  const now = options.now ?? (() => Date.now());
  const baseUrl = options.baseUrl.replace(/\/+$/, "");
  const pageSize = options.pageSize ?? 200;
  const timeoutMs = Math.max(0, options.timeoutMs ?? 15_000);
  const maxPages = Math.max(1, Math.floor(options.maxPages ?? 1000));
  const maxAttempts = Math.max(1, Math.floor(options.retry?.maxAttempts ?? 1));
  const baseDelayMs = Math.max(0, options.retry?.baseDelayMs ?? 100);
  const maxDelayMs = Math.max(baseDelayMs, options.retry?.maxDelayMs ?? 2000);
  const failureThreshold = Math.max(1, Math.floor(options.circuit?.failureThreshold ?? 5));
  const cooldownMs = Math.max(0, options.circuit?.cooldownMs ?? 10_000);
  const sleep =
    options.sleep ??
    ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));

  const stats: CutoverWriteStats = {
    requests: 0,
    writes: 0,
    creates: 0,
    updates: 0,
    deletes: 0,
    conflicts: 0,
    errors: 0,
    retries: 0,
    skipped: 0,
    totalDurationMs: 0,
  };

  const breaker: CutoverBreakerSnapshot = {
    state: "closed",
    failures: 0,
    openUntil: null,
  };
  let probeInFlight = false;

  function allowAttempt(): boolean {
    if (breaker.state === "open") {
      if (breaker.openUntil !== null && now() < breaker.openUntil) return false;
      breaker.state = "half-open";
      breaker.openUntil = null;
      probeInFlight = false;
    }
    if (breaker.state === "half-open") {
      if (probeInFlight) return false;
      probeInFlight = true;
    }
    return true;
  }

  function recordSuccess(): void {
    breaker.state = "closed";
    breaker.failures = 0;
    breaker.openUntil = null;
    probeInFlight = false;
  }

  function recordFailure(): void {
    probeInFlight = false;
    breaker.failures += 1;
    if (breaker.state === "half-open" || breaker.failures >= failureThreshold) {
      breaker.state = "open";
      breaker.openUntil = now() + cooldownMs;
    }
  }

  async function backoff(attempt: number, retryAfterMs?: number): Promise<void> {
    const exponential = Math.min(maxDelayMs, baseDelayMs * 2 ** attempt);
    const delay = Math.min(maxDelayMs, Math.max(0, retryAfterMs ?? exponential));
    if (delay > 0) await sleep(delay);
  }

  function collectionUrl(path: string, suffix = ""): string {
    return (
      `${baseUrl}${API_V1_PREFIX}/workspaces/${encodeURIComponent(options.workspaceId)}` +
      `/${encodeURIComponent(path)}${suffix}`
    );
  }

  /**
   * One network attempt with a bounded deadline and optional caller abort.
   * A timeout is reported as an unknown outcome, never as a failed commit.
   */
  async function attemptFetch(
    method: "GET" | "POST" | "PATCH" | "DELETE",
    url: string,
    requestOptions: RequestOptions,
  ): Promise<Response> {
    if (requestOptions.signal?.aborted) {
      throw new CutoverAbortedError(`${method} ${url} was cancelled before it was sent.`, url, false);
    }

    const started = now();
    stats.requests += 1;
    if (method !== "GET") stats.writes += 1;

    const headers: Record<string, string> = {
      Accept: "application/json",
      "X-Workspace-Id": options.workspaceId,
      ...requestOptions.headers,
    };
    if (requestOptions.body !== undefined) headers["Content-Type"] = "application/json";

    const controller = new AbortController();
    const external = requestOptions.signal;
    let timedOut = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let detach = () => {};

    if (external) {
      const onAbort = () => controller.abort(external.reason);
      external.addEventListener("abort", onAbort, { once: true });
      detach = () => external.removeEventListener("abort", onAbort);
    }

    const timeoutPromise = new Promise<never>((_, reject) => {
      if (timeoutMs <= 0) return;
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
        reject(new CutoverTimeoutError(`${method} ${url} timed out after ${timeoutMs} ms.`, url));
      }, timeoutMs);
    });

    try {
      const fetchPromise = fetchImpl(url, {
        method,
        headers,
        body: requestOptions.body === undefined ? undefined : JSON.stringify(requestOptions.body),
        signal: controller.signal,
      });
      const response =
        timeoutMs > 0
          ? await Promise.race([fetchPromise, timeoutPromise])
          : await fetchPromise;
      stats.totalDurationMs += Math.max(0, now() - started);
      return response;
    } catch (error) {
      stats.totalDurationMs += Math.max(0, now() - started);
      if (error instanceof CutoverHttpError) throw error;
      if (external?.aborted) {
        throw new CutoverAbortedError(
          `${method} ${url} was cancelled after it was sent. Its outcome is unknown.`,
          url,
          true,
        );
      }
      if (timedOut) {
        throw new CutoverTimeoutError(`${method} ${url} timed out after ${timeoutMs} ms.`, url);
      }
      throw new CutoverHttpError(
        `${method} ${url} failed before a response was received.`,
        0,
        url,
        error,
      );
    } finally {
      if (timer !== null) clearTimeout(timer);
      detach();
    }
  }

  async function request(
    method: "GET" | "POST" | "PATCH" | "DELETE",
    url: string,
    requestOptions: RequestOptions = {},
    retryMode: RetryMode = "none",
  ): Promise<Response> {
    let attempt = 0;
    for (;;) {
      if (requestOptions.signal?.aborted) {
        throw new CutoverAbortedError(`${method} ${url} was cancelled before it was sent.`, url, false);
      }
      if (!allowAttempt()) {
        stats.errors += 1;
        throw new CutoverCircuitOpenError(
          `The cutover circuit is open after repeated failures. No request was sent for ${method} ${url}.`,
          url,
        );
      }

      let response: Response;
      try {
        response = await attemptFetch(method, url, requestOptions);
      } catch (error) {
        if (error instanceof CutoverAbortedError) throw error;
        if (error instanceof CutoverCircuitOpenError) throw error;
        const retryable =
          error instanceof CutoverHttpError && isRetryableStatus(error.status, error.body);
        if (retryable && retryMode !== "none" && attempt + 1 < maxAttempts) {
          stats.errors += 1;
          stats.retries += 1;
          recordFailure();
          await backoff(attempt, error instanceof CutoverHttpError ? error.retryAfterMs : undefined);
          attempt += 1;
          continue;
        }
        stats.errors += 1;
        if (retryable) recordFailure();
        throw error;
      }

      if (response.ok) {
        recordSuccess();
        return response;
      }

      let body: unknown = null;
      try {
        body = await response.json();
      } catch {
        body = null;
      }
      if (response.status === 409) stats.conflicts += 1;
      const retryAfterMs = parseRetryAfter(response.headers.get("Retry-After"));
      const error = new CutoverHttpError(
        `${method} ${url} failed (${response.status}): ${errorMessage(body, response.statusText)}`,
        response.status,
        url,
        body,
        { retryAfterMs },
      );
      const retryable = isRetryableStatus(response.status, body);
      if (retryable && retryMode !== "none" && attempt + 1 < maxAttempts) {
        stats.errors += 1;
        stats.retries += 1;
        recordFailure();
        await backoff(attempt, retryAfterMs);
        attempt += 1;
        continue;
      }
      stats.errors += 1;
      if (retryable) recordFailure();
      throw error;
    }
  }

  async function list(path: string): Promise<ServerRow[]> {
    const rows: ServerRow[] = [];
    const seenIds = new Set<string>();
    let page = 1;
    let totalPages = 1;
    let previousSignature: string | null = null;

    for (;;) {
      if (page > maxPages) {
        stats.errors += 1;
        throw new CutoverHttpError(
          `Cutover read of ${path} exceeded the ${maxPages}-page safety limit.`,
          0,
          path,
          null,
        );
      }

      const url = `${collectionUrl(path)}?page=${page}&pageSize=${pageSize}`;
      const response = await request("GET", url, {}, "safe");

      let body: PaginatedBody;
      try {
        body = (await response.json()) as PaginatedBody;
      } catch (error) {
        stats.errors += 1;
        throw new CutoverHttpError(
          `Cutover read of ${path} returned invalid JSON.`,
          response.status,
          url,
          error,
        );
      }

      if (!Array.isArray(body.items)) {
        stats.errors += 1;
        throw new CutoverHttpError(
          `Cutover read of ${path} returned no items array.`,
          response.status,
          url,
          body,
        );
      }

      if (body.totalPages !== undefined) {
        if (
          typeof body.totalPages !== "number" ||
          !Number.isFinite(body.totalPages) ||
          !Number.isInteger(body.totalPages) ||
          body.totalPages < 0
        ) {
          stats.errors += 1;
          throw new CutoverHttpError(
            `Cutover read of ${path} returned malformed totalPages metadata.`,
            response.status,
            url,
            body,
          );
        }
        totalPages = Math.max(1, body.totalPages);
        if (totalPages > maxPages) {
          stats.errors += 1;
          throw new CutoverHttpError(
            `Cutover read of ${path} reports ${totalPages} pages, above the ${maxPages}-page safety limit.`,
            response.status,
            url,
            body,
          );
        }
      } else {
        totalPages = 1;
      }

      if (body.hasNextPage !== undefined && typeof body.hasNextPage !== "boolean") {
        stats.errors += 1;
        throw new CutoverHttpError(
          `Cutover read of ${path} returned malformed hasNextPage metadata.`,
          response.status,
          url,
          body,
        );
      }

      const items = body.items as ServerRow[];
      const hasNextPage = body.hasNextPage === true;
      const more = hasNextPage || page < totalPages;
      const signature = JSON.stringify(items);

      if (previousSignature !== null && signature === previousSignature && more) {
        stats.errors += 1;
        throw new CutoverHttpError(
          `Cutover read of ${path} repeated page ${page} while reporting more pages.`,
          response.status,
          url,
          body,
        );
      }
      previousSignature = signature;

      for (const item of items) {
        const id = typeof item.id === "string" ? item.id : null;
        if (id === null) continue;
        if (seenIds.has(id)) {
          stats.errors += 1;
          throw new CutoverHttpError(
            `Cutover read of ${path} returned duplicate id ${id}; duplicates are never merged automatically.`,
            response.status,
            url,
            body,
          );
        }
        seenIds.add(id);
        rows.push(item);
      }

      if (!more) break;
      if (items.length === 0) {
        stats.errors += 1;
        throw new CutoverHttpError(
          `Cutover read of ${path} returned an empty page ${page} while reporting more pages.`,
          response.status,
          url,
          body,
        );
      }
      page += 1;
    }

    return rows;
  }

  async function sync(
    cursor: string | null,
    requestOptions: CutoverRequestOptions = {},
  ): Promise<CutoverSyncPage> {
    const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
    const url = `${collectionUrl("sync")}${query}`;
    const response = await request("GET", url, { signal: requestOptions.signal }, "safe");
    let body: unknown;
    try {
      body = await response.json();
    } catch (error) {
      stats.errors += 1;
      throw protocolError("The sync endpoint returned invalid JSON.", url, response.status, error);
    }
    return parseSyncPage(body, url, response.status);
  }

  async function syncSnapshot(
    requestOptions: CutoverRequestOptions = {},
  ): Promise<CutoverSyncSnapshot> {
    const url = collectionUrl("sync", "/snapshot");
    const response = await request("GET", url, { signal: requestOptions.signal }, "safe");
    let body: unknown;
    try {
      body = await response.json();
    } catch (error) {
      stats.errors += 1;
      throw protocolError("The sync snapshot returned invalid JSON.", url, response.status, error);
    }
    return parseSyncSnapshot(body, url, response.status);
  }

  async function create(
    path: string,
    payload: Record<string, unknown>,
    idempotencyKey: string,
  ): Promise<ServerRow> {
    const response = await request(
      "POST",
      collectionUrl(path),
      { body: payload, headers: { "Idempotency-Key": idempotencyKey } },
      "idempotent",
    );
    stats.creates += 1;
    return (await response.json()) as ServerRow;
  }

  async function update(
    path: string,
    serverId: string,
    payload: Record<string, unknown>,
    version: number,
  ): Promise<ServerRow> {
    // A lost update response advances the server version, so never blind-retry.
    const response = await request(
      "PATCH",
      collectionUrl(path, `/${encodeURIComponent(serverId)}`),
      { body: payload, headers: { "If-Match": `"${version}"` } },
      "none",
    );
    stats.updates += 1;
    return (await response.json()) as ServerRow;
  }

  async function remove(path: string, serverId: string, version: number): Promise<void> {
    await request(
      "DELETE",
      collectionUrl(path, `/${encodeURIComponent(serverId)}`),
      { headers: { "If-Match": `"${version}"` } },
      "none",
    );
    stats.deletes += 1;
  }

  async function batch(
    operations: readonly CutoverBatchOperation[],
    idempotencyKey: string,
    batchOptions: CutoverRequestOptions = {},
  ): Promise<CutoverBatchResponse> {
    const url = collectionUrl("batch-mutations");
    const response = await request(
      "POST",
      url,
      {
        body: { operations },
        headers: { "Idempotency-Key": idempotencyKey },
        signal: batchOptions.signal,
      },
      "idempotent",
    );
    let body: CutoverBatchResponse;
    try {
      body = (await response.json()) as CutoverBatchResponse;
    } catch (error) {
      stats.errors += 1;
      throw new CutoverHttpError(
        "The batch response was not valid JSON.",
        response.status,
        url,
        error,
      );
    }
    if (!body || !Array.isArray(body.results)) {
      stats.errors += 1;
      throw new CutoverHttpError(
        "The batch response did not include a results array.",
        response.status,
        url,
        body,
      );
    }
    for (const operation of operations) {
      if (operation.op === "create") stats.creates += 1;
      else if (operation.op === "update") stats.updates += 1;
      else stats.deletes += 1;
    }
    return body;
  }

  return {
    kind: "cutover-http",
    list,
    create,
    update,
    remove,
    batch,
    sync,
    syncSnapshot,
    stats: () => ({ ...stats }),
    breaker: () => ({ ...breaker }),
  };
}
