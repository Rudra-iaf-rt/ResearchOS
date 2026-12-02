import type { Notebook, NotebookEntry, Person } from "@/types";
import { uid } from "@/lib/format";
import { logActivity, mutateDb, readDb } from "@/services/mock/client";
import { recordArtifactVersion } from "@/features/history/lib";
import { softDeleteArtifact } from "@/features/trash/api";

export interface NotebookInput {
  title: string;
  description: string;
  projectId: string | null;
  tags: string[];
  /** Optional starter structure supplied by a notebook or protocol template. */
  entries?: Array<{ title: string; content?: string }>;
}

function personFromUser(user: {
  id: string;
  name: string;
  initials: string;
  role: string;
  avatarColor: string;
}): Person {
  return {
    id: user.id,
    name: user.name,
    initials: user.initials,
    role: user.role,
    color: user.avatarColor,
  };
}

export const notebooksApi = {
  list: () => readDb((db) => db.notebooks),

  get: (id: string) =>
    readDb((db) => {
      const notebook = db.notebooks.find((item) => item.id === id);
      if (!notebook) throw new Error("Notebook not found");
      return notebook;
    }),

  create: (input: NotebookInput) =>
    mutateDb((db) => {
      const now = new Date().toISOString();
      const author = personFromUser(db.user);
      const entries: NotebookEntry[] =
        input.entries && input.entries.length > 0
          ? input.entries.map((entry) => ({
              id: uid("entry"),
              title: entry.title,
              content: entry.content ?? "",
              createdAt: now,
              updatedAt: now,
              author,
            }))
          : [
              {
                id: uid("entry"),
                title: "Untitled entry",
                content: "",
                createdAt: now,
                updatedAt: now,
                author,
              },
            ];
      const notebook: Notebook = {
        id: uid("nb"),
        title: input.title,
        description: input.description,
        projectId: input.projectId,
        tags: input.tags,
        favorite: false,
        entries,
        createdAt: now,
        updatedAt: now,
        author,
      };
      db.notebooks.unshift(notebook);
      logActivity(db, {
        category: "notebook",
        action: "created a notebook",
        target: notebook.title,
        projectId: notebook.projectId,
      });
      return notebook;
    }),

  update: (id: string, input: Partial<NotebookInput & { favorite: boolean }>) =>
    mutateDb((db) => {
      const notebook = db.notebooks.find((item) => item.id === id);
      if (!notebook) throw new Error("Notebook not found");
      Object.assign(notebook, input, { updatedAt: new Date().toISOString() });
      return notebook;
    }),

  saveEntry: (
    notebookId: string,
    entryId: string,
    input: { title?: string; content?: string },
  ) =>
    mutateDb((db) => {
      const notebook = db.notebooks.find((item) => item.id === notebookId);
      if (!notebook) throw new Error("Notebook not found");
      const entry = notebook.entries.find((item) => item.id === entryId);
      if (!entry) throw new Error("Entry not found");
      Object.assign(entry, input, { updatedAt: new Date().toISOString() });
      notebook.updatedAt = new Date().toISOString();
      return notebook;
    }),

  saveDocument: (
    notebookId: string,
    entryId: string,
    input: { title?: string; entryTitle?: string; content?: string },
  ) =>
    mutateDb((db) => {
      const notebook = db.notebooks.find((item) => item.id === notebookId);
      if (!notebook) throw new Error("Notebook not found");
      const entry = notebook.entries.find((item) => item.id === entryId);
      if (!entry) throw new Error("Entry not found");
      const now = new Date().toISOString();
      if (input.title !== undefined) notebook.title = input.title;
      if (input.entryTitle !== undefined) entry.title = input.entryTitle;
      if (input.content !== undefined) entry.content = input.content;
      entry.updatedAt = now;
      notebook.updatedAt = now;
      // Notebook autosave is a real version checkpoint. Identical content is
      // deduplicated by the history helper; earlier versions are never rewritten.
      recordArtifactVersion(db, "notebook", notebook.id, {
        label: `Autosave · ${entry.title}`,
        summary: `Notebook saved after editing “${entry.title}”.`,
      });
      return notebook;
    }),

  addEntry: (notebookId: string, title = "Untitled entry") =>
    mutateDb((db) => {
      const notebook = db.notebooks.find((item) => item.id === notebookId);
      if (!notebook) throw new Error("Notebook not found");
      const now = new Date().toISOString();
      const entry: NotebookEntry = {
        id: uid("entry"),
        title,
        content: "",
        createdAt: now,
        updatedAt: now,
        author: personFromUser(db.user),
      };
      notebook.entries.push(entry);
      notebook.updatedAt = now;
      logActivity(db, {
        category: "notebook",
        action: "added an entry",
        target: notebook.title,
        detail: title,
        projectId: notebook.projectId,
      });
      return entry;
    }),

  removeEntry: (notebookId: string, entryId: string) =>
    mutateDb((db) => {
      const notebook = db.notebooks.find((item) => item.id === notebookId);
      if (!notebook) throw new Error("Notebook not found");
      notebook.entries = notebook.entries.filter((entry) => entry.id !== entryId);
      notebook.updatedAt = new Date().toISOString();
      return notebook;
    }),

  remove: (id: string) =>
    mutateDb((db) => {
      softDeleteArtifact(db, "notebook", id);
      return { id };
    }),
};
