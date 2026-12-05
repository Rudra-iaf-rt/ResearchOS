import { describe, expect, it } from "vitest";
import { ValidationError } from "@/lib/errors";
import {
  DEFAULT_PAGE_SIZE,
  MAX_PAGE_SIZE,
  filterAndSort,
  normalizeListQuery,
  paginate,
  type ListQueryOptions,
} from "./list-query";

interface Row {
  id: string;
  title: string;
  status: "active" | "archived";
  score: number;
}

const rows: Row[] = [
  { id: "c", title: "Charlie study", status: "active", score: 30 },
  { id: "a", title: "Alpha study", status: "archived", score: 10 },
  { id: "b", title: "Bravo study", status: "active", score: 20 },
];

const options: ListQueryOptions = {
  sortFields: ["title", "score", "status"],
  filterFields: ["status", "score"],
  searchFields: ["title"],
  defaultSortBy: "title",
  defaultSortOrder: "asc",
};

describe("list query contract", () => {
  it("applies documented defaults", () => {
    const query = normalizeListQuery({}, options);
    expect(query.page).toBe(1);
    expect(query.pageSize).toBe(DEFAULT_PAGE_SIZE);
    expect(query.sortBy).toBe("title");
    expect(query.sortOrder).toBe("asc");
    expect(query.filters).toEqual({});
    expect(query.search).toBe("");
  });

  it("rejects an unsupported sort field", () => {
    expect(() => normalizeListQuery({ sortBy: "password" }, options)).toThrow(
      ValidationError,
    );
  });

  it("rejects an unsupported filter field", () => {
    expect(() =>
      normalizeListQuery({ filters: { secret: "value" } }, options),
    ).toThrow(ValidationError);
  });

  it("rejects unsupported filter operators", () => {
    expect(() =>
      normalizeListQuery(
        { filters: { status: { like: "act" } as never } },
        options,
      ),
    ).toThrow(/unsupported operator/i);
  });

  it("rejects invalid pagination values and caps page size", () => {
    expect(() => normalizeListQuery({ page: 0 }, options)).toThrow(
      ValidationError,
    );
    expect(() => normalizeListQuery({ pageSize: 0 }, options)).toThrow(
      ValidationError,
    );
    expect(() =>
      normalizeListQuery({ pageSize: MAX_PAGE_SIZE + 1 }, options),
    ).toThrow(ValidationError);
  });

  it("rejects search when no searchable fields are declared", () => {
    expect(() =>
      normalizeListQuery({ search: "alpha" }, { sortFields: [] }),
    ).toThrow(/search is not supported/i);
  });

  it("filters, searches, and sorts deterministically", () => {
    const result = filterAndSort(
      rows,
      {
        filters: { status: "active" },
        search: "study",
        sortBy: "score",
        sortOrder: "desc",
      },
      options,
    );
    expect(result.map((row) => row.id)).toEqual(["c", "b"]);
  });

  it("supports equality, not-equal, in, and contains operators", () => {
    expect(
      filterAndSort(rows, { filters: { status: { eq: "archived" } } }, options).map(
        (row) => row.id,
      ),
    ).toEqual(["a"]);
    expect(
      filterAndSort(rows, { filters: { status: { neq: "archived" } } }, options).map(
        (row) => row.id,
      ),
    ).toEqual(["b", "c"]);
    expect(
      filterAndSort(
        rows,
        { filters: { status: { in: ["active", "archived"] } } },
        options,
      ),
    ).toHaveLength(3);
    expect(
      filterAndSort(
        rows,
        { filters: { title: { contains: "bravo" } } },
        { ...options, filterFields: ["title"] },
      ).map((row) => row.id),
    ).toEqual(["b"]);
  });

  it("paginates with stable page metadata", () => {
    const first = paginate(rows, { page: 1, pageSize: 2 }, options);
    expect(first.items.map((row) => row.id)).toEqual(["a", "b"]);
    expect(first).toMatchObject({
      page: 1,
      pageSize: 2,
      totalItems: 3,
      totalPages: 2,
      hasNextPage: true,
      hasPreviousPage: false,
    });

    const second = paginate(rows, { page: 2, pageSize: 2 }, options);
    expect(second.items.map((row) => row.id)).toEqual(["c"]);
    expect(second.hasNextPage).toBe(false);
    expect(second.hasPreviousPage).toBe(true);
  });

  it("reports zero pages for an empty result set", () => {
    const none = paginate(rows, { search: "zzz" }, options);
    expect(none.items).toHaveLength(0);
    expect(none.totalItems).toBe(0);
    expect(none.totalPages).toBe(0);
    expect(none.hasNextPage).toBe(false);
    expect(none.hasPreviousPage).toBe(false);
  });
});
