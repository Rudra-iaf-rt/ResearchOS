import type { Paper, PaperReadStatus } from "@/types";
import { uid } from "@/lib/format";
import { logActivity } from "@/services/domain/events";
import { transport } from "@/services/transport";
import {
  paperInputSchema,
  paperUpdateSchema,
  parseInput,
} from "@/services/validation";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";
import { softDeleteArtifact } from "@/features/trash/api";
import {
  paginate,
  type ListQuery,
  type ListQueryOptions,
  type PaginatedResponse,
} from "@/services/contracts";

export interface PaperInput {
  title: string;
  authors: string[];
  year: number;
  journal: string;
  doi: string;
  abstract: string;
  tags: string[];
  projectId: string | null;
  notes?: string;
}

/**
 * Allow-listed list contract for the library. Unknown sort, filter, or search
 * fields are rejected rather than silently ignored, so a future HTTP adapter
 * cannot be tricked into running an arbitrary query.
 */
export const paperListQueryOptions: ListQueryOptions = {
  sortFields: ["title", "year", "addedAt", "citations", "readStatus"],
  filterFields: ["readStatus", "projectId", "favorite", "year"],
  searchFields: ["title", "journal", "doi", "abstract", "authors", "tags"],
  defaultSortBy: "addedAt",
  defaultSortOrder: "desc",
};

export const libraryApi = {
  list: () =>
    transport.read((db) =>
      db.papers.filter((paper) => isActiveWorkspaceRecord(db, paper)),
    ),

  /** Paginated, filtered, sorted library query for large collections. */
  listPage: (query: ListQuery = {}): Promise<PaginatedResponse<Paper>> =>
    transport.read((db) =>
      paginate(
        db.papers.filter((paper) => isActiveWorkspaceRecord(db, paper)),
        query,
        paperListQueryOptions,
      ),
    ),

  create: (input: PaperInput) => {
    const parsed = parseInput(paperInputSchema, input, "Paper");
    return mutateAuthorized("artifact:write", (db) => {
      const projectId = parsed.projectId ?? input.projectId;
      if (projectId) {
        const project = db.projects.find((item) => item.id === projectId);
        if (!project) throw new Error("Project not found");
        assertActiveWorkspaceRecord(db, project);
      }
      const paper: Paper = {
        id: uid("paper"),
        workspaceId: db.workspace.id,
        createdBy: db.user.id,
        updatedBy: db.user.id,
        ...input,
        ...parsed,
        title: parsed.title,
        projectId,
        readStatus: "unread",
        favorite: false,
        citations: 0,
        addedAt: new Date().toISOString(),
      };
      db.papers.unshift(paper);
      logActivity(db, {
        category: "paper",
        action: "added a paper to the library",
        target: paper.title,
        projectId: paper.projectId,
      });
      return paper;
    });
  },

  update: (id: string, input: Partial<Paper>) => {
    const parsed = parseInput(paperUpdateSchema, input, "Paper update");
    return mutateAuthorized("artifact:write", (db) => {
      const paper = db.papers.find((item) => item.id === id);
      if (!paper) throw new Error("Paper not found");
      assertActiveWorkspaceRecord(db, paper);
      Object.assign(paper, parsed, { updatedBy: db.user.id });
      return paper;
    });
  },

  setReadStatus: (id: string, readStatus: PaperReadStatus) =>
    mutateAuthorized("artifact:write", (db) => {
      const paper = db.papers.find((item) => item.id === id);
      if (!paper) throw new Error("Paper not found");
      assertActiveWorkspaceRecord(db, paper);
      paper.readStatus = readStatus;
      paper.updatedBy = db.user.id;
      logActivity(db, {
        category: "paper",
        action:
          readStatus === "read"
            ? "finished reading a paper"
            : "started reading a paper",
        target: paper.title,
        projectId: paper.projectId,
      });
      return paper;
    }),

  toggleFavorite: (id: string) =>
    mutateAuthorized("artifact:write", (db) => {
      const paper = db.papers.find((item) => item.id === id);
      if (!paper) throw new Error("Paper not found");
      assertActiveWorkspaceRecord(db, paper);
      paper.favorite = !paper.favorite;
      paper.updatedBy = db.user.id;
      return paper;
    }),

  remove: (id: string) =>
    mutateAuthorized("artifact:delete", (db) => {
      const paper = db.papers.find((item) => item.id === id);
      if (paper) assertActiveWorkspaceRecord(db, paper);
      softDeleteArtifact(db, "paper", id);
      return { id };
    }),
};
