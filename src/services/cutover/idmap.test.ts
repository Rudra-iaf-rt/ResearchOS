import { describe, expect, it } from "vitest";
import type { ResearchDatabase } from "@/types";
import { reconcileIdMap } from "./idmap";
import { createFakeClient, makeDatabase } from "./testing";
import type { CutoverSpec } from "./types";

function stream(
  db: ResearchDatabase,
  key: keyof ResearchDatabase,
): readonly Record<string, unknown>[] {
  return (db[key] ?? []) as unknown as readonly Record<string, unknown>[];
}

const projectSpec: CutoverSpec = {
  collection: "projects",
  path: "projects",
  order: 10,
  writable: true,
  naturalKeys: ["title"],
  fields: ["title"],
  records: (db) => stream(db, "projects"),
};

const notebookSpec: CutoverSpec = {
  collection: "notebooks",
  path: "notebooks",
  order: 50,
  writable: true,
  naturalKeys: ["title"],
  fields: ["title"],
  records: (db) => stream(db, "notebooks"),
};

const notebookEntrySpec: CutoverSpec = {
  collection: "notebookEntries",
  path: "notebook-entries",
  order: 60,
  writable: true,
  naturalKeys: ["notebookId", "title"],
  fields: ["notebookId", "title", "content", "order"],
  references: { notebookId: "notebooks" },
  records: (db) =>
    stream(db, "notebooks").flatMap((notebook) =>
      ((notebook.entries ?? []) as Record<string, unknown>[]).map((entry, index) => ({
        ...entry,
        notebookId: notebook.id,
        order: index,
      })),
    ),
};

const templateSpec: CutoverSpec = {
  collection: "templates",
  path: "templates",
  order: 200,
  writable: true,
  naturalKeys: ["name"],
  fields: ["name"],
  records: (db) => stream(db, "templates").filter((template) => template.system !== true),
};

describe("cutover id map reconciliation", () => {
  it("pairs local rows with server rows by natural key", async () => {
    const db = makeDatabase({
      projects: [
        { id: "p1", title: "Alpha" },
        { id: "p2", title: "Beta" },
      ],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-a", title: "Alpha", version: 3 },
          { id: "srv-b", title: "Beta", version: 1 },
        ],
      },
    });

    const { map, ambiguous } = await reconcileIdMap(db, client, [projectSpec]);
    expect(map.projects).toEqual({
      p1: { serverId: "srv-a", version: 3 },
      p2: { serverId: "srv-b", version: 1 },
    });
    expect(ambiguous).toEqual([]);
  });

  it("reverses server notebook ids when pairing notebook entries", async () => {
    const db = makeDatabase({
      notebooks: [
        {
          id: "n1",
          title: "Lab",
          entries: [{ id: "e1", title: "Entry", content: "text" }],
        },
      ],
    });
    const client = createFakeClient({
      rows: {
        notebooks: [{ id: "srv-n1", title: "Lab", version: 2 }],
        "notebook-entries": [
          { id: "srv-e1", notebookId: "srv-n1", title: "Entry", version: 1 },
        ],
      },
    });

    const { map } = await reconcileIdMap(db, client, [
      notebookSpec,
      notebookEntrySpec,
    ]);
    expect(map.notebooks.n1).toEqual({ serverId: "srv-n1", version: 2 });
    expect(map.notebookEntries.e1).toEqual({ serverId: "srv-e1", version: 1 });
  });

  it("reports ambiguous natural keys instead of guessing", async () => {
    const db = makeDatabase({
      projects: [
        { id: "p1", title: "Same" },
        { id: "p2", title: "Same" },
      ],
    });
    const client = createFakeClient({
      rows: {
        projects: [
          { id: "srv-1", title: "Same", version: 1 },
          { id: "srv-2", title: "Same", version: 1 },
        ],
      },
    });

    const { map, ambiguous } = await reconcileIdMap(db, client, [projectSpec]);
    expect(map.projects).toEqual({});
    expect(ambiguous).toHaveLength(2);
    expect(ambiguous[0]).toMatchObject({ collection: "projects", key: "Same" });
  });

  it("ignores global system templates when pairing workspace templates", async () => {
    const db = makeDatabase({
      templates: [{ id: "t1", name: "Mine", system: false }],
    });
    const client = createFakeClient({
      rows: {
        templates: [
          { id: "sys", name: "Mine", system: true, workspaceId: null, version: 1 },
          {
            id: "srv-t",
            name: "Mine",
            system: false,
            workspaceId: "ws-test",
            version: 1,
          },
        ],
      },
    });

    const { map } = await reconcileIdMap(db, client, [templateSpec]);
    expect(map.templates.t1).toEqual({ serverId: "srv-t", version: 1 });
  });
});
