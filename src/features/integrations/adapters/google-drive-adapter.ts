import type { IntegrationAdapter, IntegrationDefinition, SyncInput } from "../types";
import type { AdapterContext, SyncPreview, ValidationResult } from "../types";
import {
  buildPreview,
  simulatedSyncNotice,
  type DemoRawItem,
} from "./base-adapter";

export const googleDriveDefinition: IntegrationDefinition = {
  id: "google-drive",
  name: "Google Drive",
  mark: "G",
  description:
    "Reference datasets and documents stored in a shared Drive folder.",
  dataAccess: "File names, MIME types, folder structure, and file metadata.",
  scopes: ["drive.metadata:read", "drive.file:read"],
  category: "storage",
  capabilities: ["import", "file_metadata", "sync_preview"],
  demoAccount: "northlight-shared (demo folder)",
  demoNote:
    "Bundled demo folder and file metadata. Files are never downloaded and no Drive account is accessed.",
  configFields: [
    {
      key: "folderId",
      label: "Shared folder ID or URL",
      placeholder: "Folder ID or https://drive.google.com/...",
      help: "Only metadata is previewed. No file is downloaded.",
      required: true,
    },
    {
      key: "folderName",
      label: "Folder display name",
      placeholder: "e.g. Northlight datasets",
    },
  ],
};

const supportedMimeTypes = [
  "application/pdf",
  "text/csv",
  "application/json",
  "text/markdown",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/zip",
];

const demoItems: DemoRawItem[] = [
  {
    externalId: "drive-folder-datasets",
    title: "Northlight datasets",
    kind: "folder",
    metadata: {
      provider: "Google Drive (demo)",
      name: "Northlight datasets",
      mimeType: "application/vnd.google-apps.folder",
      parentFolder: "Shared drives",
      fileCount: 4,
    },
  },
  {
    externalId: "drive-file-001",
    title: "eeg-cohort-a-raw.zip",
    kind: "file",
    metadata: {
      provider: "Google Drive (demo)",
      name: "eeg-cohort-a-raw.zip",
      mimeType: "application/zip",
      sizeBytes: 744_000_000,
      lastModified: "2026-11-20",
      parentFolder: "Northlight datasets",
      sourceUrl: "https://drive.google.com/file/d/demo-eeg-cohort-a/view",
    },
    sourceUrl: "https://drive.google.com/file/d/demo-eeg-cohort-a/view",
  },
  {
    externalId: "drive-file-002",
    title: "working-memory-behaviour.csv",
    kind: "file",
    metadata: {
      provider: "Google Drive (demo)",
      name: "working-memory-behaviour.csv",
      mimeType: "text/csv",
      sizeBytes: 2_480_000,
      lastModified: "2026-11-21",
      parentFolder: "Northlight datasets",
      sourceUrl: "https://drive.google.com/file/d/demo-working-memory/view",
    },
    sourceUrl: "https://drive.google.com/file/d/demo-working-memory/view",
  },
  {
    externalId: "drive-file-003",
    title: "preprocessing-protocol.md",
    kind: "file",
    metadata: {
      provider: "Google Drive (demo)",
      name: "preprocessing-protocol.md",
      mimeType: "text/markdown",
      sizeBytes: 18_400,
      lastModified: "2026-11-19",
      parentFolder: "Northlight datasets",
      sourceUrl: "https://drive.google.com/file/d/demo-protocol/view",
    },
    sourceUrl: "https://drive.google.com/file/d/demo-protocol/view",
  },
  {
    externalId: "drive-file-004",
    title: "urban-heat-priority.xlsx",
    kind: "file",
    metadata: {
      provider: "Google Drive (demo)",
      name: "urban-heat-priority.xlsx",
      mimeType:
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      sizeBytes: 940_000,
      lastModified: "2026-10-28",
      parentFolder: "Northlight datasets",
      sourceUrl: "https://drive.google.com/file/d/demo-urban-heat/view",
    },
    sourceUrl: "https://drive.google.com/file/d/demo-urban-heat/view",
  },
];

export function googleDrivePreview(
  input: SyncInput,
  context: AdapterContext,
): SyncPreview {
  void input;
  return buildPreview({
    providerId: "google-drive",
    kind: "file_metadata",
    label: "Demo Drive folder",
    collections: ["Northlight datasets"],
    library: {
      name: "Northlight datasets (demo folder)",
      itemCount: demoItems.length,
      collectionCount: 1,
    },
    raw: demoItems,
    context,
    checkDuplicates: false,
    warnings: [
      simulatedSyncNotice,
      "Only file metadata is imported. Binary file contents are not downloaded.",
      `Supported MIME types: ${supportedMimeTypes.join(", ")}.`,
    ],
  });
}

export const googleDriveAdapter: IntegrationAdapter = {
  id: "google-drive",
  definition: googleDriveDefinition,
  capabilities: ["import", "file_metadata", "sync_preview"],
  validateConfig(config): ValidationResult {
    const folderId = (config.folderId ?? "").trim();
    if (!folderId) {
      return {
        ok: false,
        issues: [
          { field: "folderId", message: "A Drive folder ID or URL is required." },
        ],
      };
    }
    if (
      folderId.includes(" ") ||
      (folderId.includes("://") && !folderId.startsWith("https://"))
    ) {
      return {
        ok: false,
        issues: [
          {
            field: "folderId",
            message: "Use a folder ID or an https:// Drive folder URL.",
          },
        ],
      };
    }
    return { ok: true, issues: [] };
  },
  previewSync(input, context) {
    return googleDrivePreview(input, context);
  },
};
