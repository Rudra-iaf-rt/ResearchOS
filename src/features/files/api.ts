import type { Folder, ResearchDatabase, ResearchFile } from "@/types";
import { uid } from "@/lib/format";
import { logActivity } from "@/services/domain/events";
import { transport } from "@/services/transport";
import { readCutoverConfig } from "@/services/cutover/config";
import { WorkspaceScopeError } from "@/lib/errors";
import { deleteServerDocument } from "./document-api";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";
import { canMoveFolder, folderDescendantIds } from "@/features/graph/lib/file-tree";
import { softDeleteArtifact } from "@/features/trash/api";
import { inferFileKind, isStoredFile } from "./lib";

export interface UploadInput {
  name: string;
  size: number;
  folderId: string | null;
  projectId: string | null;
  description?: string;
}

function assertProject(db: ResearchDatabase, projectId: string | null) {
  if (!projectId) return;
  const project = db.projects.find((item) => item.id === projectId);
  if (!project) throw new Error("Project not found");
  assertActiveWorkspaceRecord(db, project);
}

/**
 * Insert or refresh a server-confirmed document in the local read model.
 *
 * The server id is kept so downloads and future operations target the same
 * row. Replaying the same server response is idempotent and never duplicates
 * the file or its activity entry.
 */
function upsertServerFile(db: ResearchDatabase, serverFile: ResearchFile): ResearchFile {
  if (serverFile.workspaceId && serverFile.workspaceId !== db.workspace.id) {
    throw new WorkspaceScopeError(
      "This document belongs to a different workspace and cannot be mirrored here.",
      { workspaceId: serverFile.workspaceId },
    );
  }
  const existing = db.files.find((item) => item.id === serverFile.id);
  if (existing) {
    Object.assign(existing, serverFile, {
      workspaceId: existing.workspaceId ?? serverFile.workspaceId ?? db.workspace.id,
      starred: existing.starred ?? serverFile.starred,
      description: serverFile.description ?? existing.description,
    });
    return existing;
  }
  const stored: ResearchFile = {
    ...serverFile,
    workspaceId: serverFile.workspaceId ?? db.workspace.id,
  };
  db.files.unshift(stored);
  logActivity(db, {
    category: "file",
    action: "uploaded a file",
    target: stored.name,
    detail: `${stored.kind} · ${stored.size} bytes · stored`,
    projectId: stored.projectId,
  });
  return stored;
}

export const filesApi = {
  list: () =>
    transport.read((db) => db.files.filter((file) => isActiveWorkspaceRecord(db, file))),

  folders: () =>
    transport.read((db) =>
      db.folders.filter((folder) => isActiveWorkspaceRecord(db, folder)),
    ),

  upload: (inputs: UploadInput[]) =>
    mutateAuthorized("file:upload", (db) => {
      inputs.forEach((input) => assertProject(db, input.projectId));
      const created: ResearchFile[] = inputs.map((input) => {
        const file: ResearchFile = {
          id: uid("file"),
          workspaceId: db.workspace.id,
          createdBy: db.user.id,
          updatedBy: db.user.id,
          name: input.name,
          kind: inferFileKind(input.name),
          size: input.size,
          folderId: input.folderId,
          projectId: input.projectId,
          uploadedAt: new Date().toISOString(),
          uploadedBy: {
            id: db.user.id,
            name: db.user.name,
            initials: db.user.initials,
            role: db.user.role,
            color: db.user.avatarColor,
          },
          starred: false,
          description: input.description,
          uploadStatus: "metadata_only",
          contentType: null,
          checksumSha256: null,
          storageProvider: null,
          hasContent: false,
        };
        return file;
      });
      db.files.unshift(...created);
      created.forEach((file) => {
        logActivity(db, {
          category: "file",
          action: "uploaded a file",
          target: file.name,
          detail: `${file.kind} · ${file.size} bytes`,
          projectId: file.projectId,
        });
      });
      return created;
    }),

  /**
   * Reconcile a successfully uploaded server document into the local database.
   *
   * In server-authoritative mode the mirror is written directly because the row
   * already exists server-side and must not be pushed through cutover again.
   * The default local demo mode authorizes and writes through the local
   * transport exactly like other file mutations.
   */
  mirrorServerFile: async (serverFile: ResearchFile) => {
    const config = readCutoverConfig();
    if (
      transport.kind === "http" &&
      config.enabled &&
      config.baseUrl &&
      config.workspaceId
    ) {
      const { writeCutoverMirror } = await import("@/services/cutover");
      const written = writeCutoverMirror((db) => {
        upsertServerFile(db, serverFile);
      });
      if (written) return serverFile;
    }
    return mutateAuthorized("file:upload", (db) => upsertServerFile(db, serverFile));
  },

  rename: (id: string, name: string) =>
    mutateAuthorized("artifact:write", (db) => {
      const file = db.files.find((item) => item.id === id);
      if (!file) throw new Error("File not found");
      assertActiveWorkspaceRecord(db, file);
      file.name = name;
      file.updatedBy = db.user.id;
      return file;
    }),

  toggleStar: (id: string) =>
    mutateAuthorized("artifact:write", (db) => {
      const file = db.files.find((item) => item.id === id);
      if (!file) throw new Error("File not found");
      assertActiveWorkspaceRecord(db, file);
      file.starred = !file.starred;
      file.updatedBy = db.user.id;
      return file;
    }),

  remove: async (id: string) => {
    const config = readCutoverConfig();
    if (
      config.enabled &&
      config.baseUrl &&
      config.workspaceId &&
      transport.kind === "http"
    ) {
      const file = await transport.read((db) => db.files.find((item) => item.id === id));
      if (file && isStoredFile(file)) {
        await deleteServerDocument(file, {
          target: { baseUrl: config.baseUrl, workspaceId: config.workspaceId },
        });
        const { writeCutoverMirror } = await import("@/services/cutover");
        writeCutoverMirror((db) => {
          db.files = db.files.filter((item) => item.id !== id);
        });
        return { id };
      }
    }
    return mutateAuthorized("artifact:delete", (db) => {
      const file = db.files.find((item) => item.id === id);
      if (file) assertActiveWorkspaceRecord(db, file);
      softDeleteArtifact(db, "file", id);
      return { id };
    });
  },

  createFolder: (name: string, parentId: string | null, projectId: string | null = null) =>
    mutateAuthorized("artifact:write", (db) => {
      const nextName = name.trim();
      if (!nextName) throw new Error("Folder name cannot be empty");
      if (parentId && !db.folders.some((folder) => folder.id === parentId)) {
        throw new Error("Parent folder not found");
      }
      assertProject(db, projectId);
      const folder: Folder = {
        id: uid("folder"),
        workspaceId: db.workspace.id,
        createdBy: db.user.id,
        updatedBy: db.user.id,
        name: nextName,
        parentId,
        createdAt: new Date().toISOString(),
        projectId,
      };
      db.folders.push(folder);
      logActivity(db, {
        category: "file",
        action: "created a folder",
        target: folder.name,
        projectId,
      });
      return folder;
    }),

  renameFolder: (id: string, name: string) =>
    mutateAuthorized("artifact:write", (db) => {
      const folder = db.folders.find((item) => item.id === id);
      if (!folder) throw new Error("Folder not found");
      assertActiveWorkspaceRecord(db, folder);
      const nextName = name.trim();
      if (!nextName) throw new Error("Folder name cannot be empty");
      folder.name = nextName;
      folder.updatedBy = db.user.id;
      return folder;
    }),

  removeFolder: (id: string) =>
    mutateAuthorized("artifact:delete", (db) => {
      const folder = db.folders.find((item) => item.id === id);
      if (!folder) throw new Error("Folder not found");
      assertActiveWorkspaceRecord(db, folder);
      const parentId = folder.parentId;
      // Preserve contents by lifting them into the deleted folder's parent.
      db.folders = db.folders
        .filter((item) => item.id !== id)
        .map((item) => (item.parentId === id ? { ...item, parentId } : item));
      db.files = db.files.map((file) =>
        file.folderId === id ? { ...file, folderId: parentId } : file,
      );
      logActivity(db, {
        category: "file",
        action: "deleted a folder",
        target: folder.name,
        projectId: folder.projectId ?? null,
      });
      return { id };
    }),

  moveFile: (id: string, folderId: string | null) =>
    mutateAuthorized("artifact:write", (db) => {
      const file = db.files.find((item) => item.id === id);
      if (!file) throw new Error("File not found");
      assertActiveWorkspaceRecord(db, file);
      if (folderId && !db.folders.some((folder) => folder.id === folderId)) {
        throw new Error("Target folder not found");
      }
      file.folderId = folderId;
      file.updatedBy = db.user.id;
      return file;
    }),

  moveFolder: (id: string, parentId: string | null) =>
    mutateAuthorized("artifact:write", (db) => {
      const folder = db.folders.find((item) => item.id === id);
      if (!folder) throw new Error("Folder not found");
      assertActiveWorkspaceRecord(db, folder);
      if (!canMoveFolder(db.folders, id, parentId)) {
        throw new Error("A folder cannot move into itself or one of its descendants.");
      }
      folder.parentId = parentId;
      folder.updatedBy = db.user.id;
      return folder;
    }),

  moveFileToProject: (id: string, projectId: string | null) =>
    mutateAuthorized("artifact:write", (db) => {
      const file = db.files.find((item) => item.id === id);
      if (!file) throw new Error("File not found");
      assertActiveWorkspaceRecord(db, file);
      assertProject(db, projectId);
      file.projectId = projectId;
      file.updatedBy = db.user.id;
      logActivity(db, {
        category: "file",
        action: "moved a file to a project",
        target: file.name,
        projectId,
      });
      return file;
    }),

  moveFolderToProject: (id: string, projectId: string | null) =>
    mutateAuthorized("artifact:write", (db) => {
      const folder = db.folders.find((item) => item.id === id);
      if (!folder) throw new Error("Folder not found");
      assertActiveWorkspaceRecord(db, folder);
      assertProject(db, projectId);
      const descendants = folderDescendantIds(db.folders, id);
      db.folders = db.folders.map((item) =>
        item.id === id || descendants.has(item.id)
          ? { ...item, projectId, updatedBy: db.user.id }
          : item,
      );
      db.files = db.files.map((file) =>
        file.folderId === id || (file.folderId ? descendants.has(file.folderId) : false)
          ? { ...file, projectId, updatedBy: db.user.id }
          : file,
      );
      logActivity(db, {
        category: "file",
        action: "moved a folder to a project",
        target: folder.name,
        projectId,
      });
      return folder;
    }),
};
