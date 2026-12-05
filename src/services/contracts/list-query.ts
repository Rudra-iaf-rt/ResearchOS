import { ValidationError } from "@/lib/errors";

/**
 * Phase 7.2 list-query contract.
 *
 * This is the shape the future `/api/v1` list endpoints will accept. The local
 * adapter implements the same semantics so a feature can move to HTTP without
 * changing its page code. Sorting, filtering, and search are restricted to
 * caller-supplied allow-lists: a query string can never become a raw database
 * column name, SQL fragment, or ordering expression.
 */

export type SortOrder = "asc" | "desc";

export interface ListQuery {
  /** 1-based page number. Defaults to 1. */
  page?: number;
  /** Records per page. Defaults to 25 and is capped at 200. */
  pageSize?: number;
  /** Allow-listed field name. */
  sortBy?: string;
  sortOrder?: SortOrder;
  /** Case-insensitive substring search across allow-listed fields. */
  search?: string;
  /** Allow-listed field name -> scalar (equality) or operator object. */
  filters?: Record<string, ListFilterValue>;
}

export type ListFilterValue =
  | string
  | number
  | boolean
  | null
  | {
      eq?: string | number | boolean | null;
      neq?: string | number | boolean | null;
      in?: Array<string | number | boolean | null>;
      contains?: string;
    };

export interface PaginatedResponse<T> {
  items: T[];
  page: number;
  pageSize: number;
  totalItems: number;
  totalPages: number;
  hasNextPage: boolean;
  hasPreviousPage: boolean;
}

export interface ListQueryOptions {
  /** Fields a caller may sort by. Required for any non-empty `sortBy`. */
  sortFields?: readonly string[];
  /** Fields a caller may filter by. Required for any non-empty `filters`. */
  filterFields?: readonly string[];
  /** Fields searched by `search`. Defaults to `sortFields`. */
  searchFields?: readonly string[];
  defaultSortBy?: string;
  defaultSortOrder?: SortOrder;
  defaultPageSize?: number;
  maxPageSize?: number;
}

export const DEFAULT_PAGE_SIZE = 25;
export const MAX_PAGE_SIZE = 200;

export interface NormalizedListQuery {
  page: number;
  pageSize: number;
  sortBy: string | null;
  sortOrder: SortOrder;
  search: string;
  filters: Record<string, ListFilterValue>;
}

function assertAllowed(
  field: string,
  allowed: readonly string[] | undefined,
  kind: "sort" | "filter",
): void {
  if (!allowed || !allowed.includes(field)) {
    throw new ValidationError(
      `The ${kind} field "${field}" is not supported for this collection.`,
      { field, allowed: allowed ?? [] },
    );
  }
}

function assertOperatorObject(value: Record<string, unknown>, field: string): void {
  const allowedOperators = new Set(["eq", "neq", "in", "contains"]);
  const keys = Object.keys(value);
  if (keys.length === 0) {
    throw new ValidationError(`Filter "${field}" must specify an operator.`, {
      field,
    });
  }
  const unknown = keys.filter((key) => !allowedOperators.has(key));
  if (unknown.length > 0) {
    throw new ValidationError(
      `Filter "${field}" uses an unsupported operator: ${unknown.join(", ")}.`,
      { field, allowed: [...allowedOperators] },
    );
  }
  if ("in" in value && !Array.isArray(value.in)) {
    throw new ValidationError(`Filter "${field}.in" must be an array.`, { field });
  }
  if ("contains" in value && typeof value.contains !== "string") {
    throw new ValidationError(`Filter "${field}.contains" must be a string.`, {
      field,
    });
  }
}

/**
 * Validate and normalise a caller-supplied query. Invalid page sizes, unknown
 * sort fields, unknown filter fields, and unknown operators fail loudly rather
 * than silently falling back to an unsafe query.
 */
export function normalizeListQuery(
  query: ListQuery = {},
  options: ListQueryOptions = {},
): NormalizedListQuery {
  const defaultPageSize = options.defaultPageSize ?? DEFAULT_PAGE_SIZE;
  const maxPageSize = options.maxPageSize ?? MAX_PAGE_SIZE;
  const page = query.page ?? 1;
  const pageSize = query.pageSize ?? defaultPageSize;

  if (!Number.isInteger(page) || page < 1) {
    throw new ValidationError("page must be a positive integer.", { page });
  }
  if (!Number.isInteger(pageSize) || pageSize < 1) {
    throw new ValidationError("pageSize must be a positive integer.", { pageSize });
  }
  if (pageSize > maxPageSize) {
    throw new ValidationError(
      `pageSize must not exceed ${maxPageSize}.`,
      { pageSize, maxPageSize },
    );
  }

  const sortOrder = query.sortOrder ?? options.defaultSortOrder ?? "asc";
  if (sortOrder !== "asc" && sortOrder !== "desc") {
    throw new ValidationError('sortOrder must be "asc" or "desc".', { sortOrder });
  }

  const sortBy: string | null = query.sortBy ?? options.defaultSortBy ?? null;
  if (sortBy) {
    assertAllowed(sortBy, options.sortFields, "sort");
  }

  const filters = query.filters ?? {};
  Object.entries(filters).forEach(([field, value]) => {
    assertAllowed(field, options.filterFields, "filter");
    if (value && typeof value === "object" && !Array.isArray(value)) {
      assertOperatorObject(value as Record<string, unknown>, field);
    }
  });

  const search = (query.search ?? "").trim();
  if (search && !(options.searchFields ?? options.sortFields)?.length) {
    throw new ValidationError(
      "Search is not supported for this collection because no searchable fields are declared.",
    );
  }

  return {
    page,
    pageSize,
    sortBy,
    sortOrder,
    search,
    filters,
  };
}

function matchesFilter(value: unknown, filter: ListFilterValue): boolean {
  if (filter === null || typeof filter !== "object" || Array.isArray(filter)) {
    return value === filter;
  }
  if ("eq" in filter) return value === filter.eq;
  if ("neq" in filter) return value !== filter.neq;
  if ("in" in filter) {
    const list = filter.in ?? [];
    return list.some((item) => item === value);
  }
  if ("contains" in filter) {
    return String(value ?? "")
      .toLowerCase()
      .includes((filter.contains ?? "").toLowerCase());
  }
  return true;
}

function compareValues(a: unknown, b: unknown): number {
  if (a === b) return 0;
  if (a === null || a === undefined) return 1;
  if (b === null || b === undefined) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  if (typeof a === "boolean" && typeof b === "boolean") {
    return Number(a) - Number(b);
  }
  return String(a).localeCompare(String(b), undefined, { numeric: true });
}

function readField(record: unknown, field: string): unknown {
  if (!record || typeof record !== "object") return undefined;
  return (record as Record<string, unknown>)[field];
}

/**
 * Apply filtering, search, and stable sorting without paginating. Local
 * services that must return the complete collection can use this helper while
 * still honouring the same validation rules as the paginated path.
 */
export function filterAndSort<T>(
  items: readonly T[],
  query: ListQuery = {},
  options: ListQueryOptions = {},
): T[] {
  const normalized = normalizeListQuery(query, options);
  const filterEntries = Object.entries(normalized.filters);
  const searchFields = options.searchFields ?? options.sortFields ?? [];

  const filtered = items.filter((item) => {
    const matches = filterEntries.every(([field, filter]) =>
      matchesFilter(readField(item, field), filter),
    );
    if (!matches) return false;
    if (!normalized.search) return true;
    const needle = normalized.search.toLowerCase();
    return searchFields.some((field) =>
      String(readField(item, field) ?? "")
        .toLowerCase()
        .includes(needle),
    );
  });

  if (!normalized.sortBy) return [...filtered];

  const direction = normalized.sortOrder === "desc" ? -1 : 1;
  return [...filtered].sort((left, right) => {
    const result =
      compareValues(
        readField(left, normalized.sortBy as string),
        readField(right, normalized.sortBy as string),
      ) * direction;
    if (result !== 0) return result;
    // Stable tie-breaker: an explicit id keeps page boundaries deterministic.
    return compareValues(readField(left, "id"), readField(right, "id"));
  });
}

/** Paginate a validated query. Page metadata is always returned. */
export function paginate<T>(
  items: readonly T[],
  query: ListQuery = {},
  options: ListQueryOptions = {},
): PaginatedResponse<T> {
  const normalized = normalizeListQuery(query, options);
  const sorted = filterAndSort(items, query, options);
  const totalItems = sorted.length;
  const totalPages = totalItems === 0 ? 0 : Math.ceil(totalItems / normalized.pageSize);
  const start = (normalized.page - 1) * normalized.pageSize;
  const pageItems = sorted.slice(start, start + normalized.pageSize);

  return {
    items: pageItems,
    page: normalized.page,
    pageSize: normalized.pageSize,
    totalItems,
    totalPages,
    hasNextPage: normalized.page < totalPages,
    hasPreviousPage: normalized.page > 1 && totalItems > 0,
  };
}
