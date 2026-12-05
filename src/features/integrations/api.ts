import type {
  DemoApiKey,
  ExportScope,
  FileKind,
  IntegrationConnection,
  IntegrationExternalRecord,
  IntegrationId,
  IntegrationSyncJob,
  IntegrationSyncSummary,
  Person,
  ResearchFile,
  WebhookConfig,
  WebhookDelivery,
} from "@/types";
import { uid } from "@/lib/format";
import { logActivity, pushNotification } from "@/services/domain/events";
import { mutateDb, readDb } from "@/services/transport";
import {
  assertPermissionFor,
  assertWorkspace,
  getCollaborationContext,
} from "@/features/collaboration/access";
import { importApi, defaultMapping, detectColumns, toImportRecords } from "@/features/import/api";
import type { ParsedSourceRecord } from "@/features/import/lib/mapping";
import {
  adapterById,
  apiKeyScopeOptions,
  integrationById,
  integrationDefinitions,
  isIntegrationId,
} from "./lib";
import {
  deriveProviderStatus,
  normalizeIntegrationError,
  providerStatusLabels,
  type SyncPreview,
} from "./types";

export interface DemoApiKeyInput {
  name: string;
  scopes: string[];
  /** Days until the demo key expires. Omit or null for no expiry. */
  expiresInDays?: number | null;
}

export interface WebhookInput {
  name: string;
  url: string;
  events: string[];
  enabled: boolean;
}

export interface ConnectInput {
  config: Record<string, string>;
  scopes?: string[];
}

export interface ProviderStatusSnapshot {
  providerId: IntegrationId;
  status: ReturnType<typeof deriveProviderStatus>;
  label: string;
  connection: IntegrationConnection | null;
  configComplete: boolean;
}

export interface IntegrationOverview {
  providers: ProviderStatusSnapshot[];
  syncJobs: IntegrationSyncJob[];
  externalRecords: IntegrationExternalRecord[];
}

const DEMO_TOKEN_PREFIX = "demo_not_a_real_key";

function assertIntegrationId(id: string): asserts id is IntegrationId {
  if (!isIntegrationId(id) || !integrationDefinitions.some((item) => item.id === id)) {
    throw new Error("Unknown integration");
  }
}

function nowIso() {
  return new Date().toISOString();
}

function publicConfig(
  id: IntegrationId,
  config: Record<string, string>,
  secretLastFour?: string,
) {
  const definition = integrationById(id);
  const stored: Record<string, string> = {};
  definition.configFields.forEach((field) => {
    if (field.secret) return;
    const value = config[field.key];
    if (value !== undefined) stored[field.key] = value;
  });
  if (secretLastFour) stored.__secretLastFour = secretLastFour;
  return stored;
}

function secretLastFourFor(id: IntegrationId, config: Record<string, string>) {
  const definition = integrationById(id);
  const secretField = definition.configFields.find((field) => field.secret);
  if (!secretField) return undefined;
  const value = config[secretField.key]?.trim();
  if (!value) return undefined;
  return value.slice(-4);
}

export function isConfigComplete(
  id: IntegrationId,
  connection: IntegrationConnection | null,
): boolean {
  const definition = integrationById(id);
  const stored = connection?.data?.config ?? {};
  return definition.configFields
    .filter((field) => field.required)
    .every((field) => {
      if (field.secret) return Boolean(connection?.data?.secretLastFour);
      return Boolean(stored[field.key]?.trim());
    });
}

function personFromDb(db: {
  user: { id: string; name: string; initials: string; avatarColor: string };
}): Person {
  return {
    id: db.user.id,
    name: db.user.name,
    initials: db.user.initials,
    color: db.user.avatarColor,
  };
}

function fileKindFromMime(mime: string): FileKind {
  if (mime.includes("pdf")) return "pdf";
  if (mime.includes("csv") || mime.includes("spreadsheet")) return "spreadsheet";
  if (mime.includes("image")) return "image";
  if (mime.includes("json") || mime.includes("code")) return "code";
  if (mime.includes("zip") || mime.includes("archive")) return "archive";
  if (mime.includes("text")) return "document";
  return "document";
}

function summarizeSync(
  overrides: Partial<IntegrationSyncSummary>,
): IntegrationSyncSummary {
  return {
    total: 0,
    created: 0,
    updated: 0,
    skipped: 0,
    failed: 0,
    ...overrides,
  };
}

function existingPaperContext(papers: Array<{
  doi: string;
  title: string;
  externalId?: string;
}>) {
  return {
    existingPaperDois: papers.map((paper) => paper.doi).filter(Boolean),
    existingPaperTitles: papers.map((paper) => paper.title),
    existingPaperExternalIds: papers
      .map((paper) => paper.externalId)
      .filter((value): value is string => Boolean(value)),
  };
}

type IntegrationSyncJobInput = Omit<
  IntegrationSyncJob,
  "id" | "workspaceId" | "createdBy" | "createdAt" | "completedAt"
> & { completedAt?: string | null };

function createSyncJob(
  db: {
    workspace: { id: string };
    integrationSyncJobs: IntegrationSyncJob[];
  },
  input: IntegrationSyncJobInput,
  actorId: string,
): IntegrationSyncJob {
  const job: IntegrationSyncJob = {
    id: uid("sync"),
    workspaceId: db.workspace.id,
    createdBy: actorId,
    createdAt: nowIso(),
    completedAt: input.completedAt ?? nowIso(),
    ...input,
  };
  db.integrationSyncJobs.unshift(job);
  return job;
}

function createExternalRecord(
  db: {
    workspace: { id: string };
    integrationExternalRecords: IntegrationExternalRecord[];
  },
  input: Omit<IntegrationExternalRecord, "id" | "workspaceId" | "linkedAt">,
): IntegrationExternalRecord {
  const record: IntegrationExternalRecord = {
    id: uid("external"),
    workspaceId: db.workspace.id,
    linkedAt: nowIso(),
    ...input,
  };
  db.integrationExternalRecords.unshift(record);
  return record;
}

export const integrationsApi = {
  list: (): Promise<IntegrationConnection[]> =>
    readDb((db) =>
      db.integrations.filter(
        (connection) => connection.workspaceId === db.workspace.id,
      ),
    ),

  get: (id: IntegrationId): Promise<IntegrationConnection | null> =>
    readDb(
      (db) =>
        db.integrations.find(
          (connection) =>
            connection.workspaceId === db.workspace.id &&
            connection.integrationId === id,
        ) ?? null,
    ),

  overview: (): Promise<IntegrationOverview> =>
    readDb((db) => {
      const connections = db.integrations.filter(
        (connection) => connection.workspaceId === db.workspace.id,
      );
      const providers = integrationDefinitions.map((definition) => {
        const connection =
          connections.find((item) => item.integrationId === definition.id) ??
          null;
        const configComplete = isConfigComplete(definition.id, connection);
        const status = deriveProviderStatus(connection ?? undefined, {
          configComplete,
        });
        return {
          providerId: definition.id,
          status,
          label: providerStatusLabels[status],
          connection,
          configComplete,
        };
      });
      return {
        providers,
        syncJobs: db.integrationSyncJobs.filter(
          (job) => job.workspaceId === db.workspace.id,
        ),
        externalRecords: db.integrationExternalRecords.filter(
          (record) => record.workspaceId === db.workspace.id,
        ),
      };
    }),

  providerStatus: async (id: IntegrationId): Promise<ProviderStatusSnapshot> => {
    assertIntegrationId(id);
    return readDb((db) => {
      const connection =
        db.integrations.find(
          (item) =>
            item.workspaceId === db.workspace.id && item.integrationId === id,
        ) ?? null;
      const configComplete = isConfigComplete(id, connection);
      const status = deriveProviderStatus(connection ?? undefined, {
        configComplete,
      });
      return {
        providerId: id,
        status,
        label: providerStatusLabels[status],
        connection,
        configComplete,
      };
    });
  },

  connectDemo: async (id: IntegrationId): Promise<IntegrationConnection> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    const definition = integrationById(id);
    return mutateDb((db) => {
      if (
        db.integrations.some(
          (connection) =>
            connection.workspaceId === db.workspace.id &&
            connection.integrationId === id &&
            connection.status === "connected",
        )
      ) {
        throw new Error(`${definition.name} is already connected in this demo`);
      }
      const now = nowIso();
      const connection: IntegrationConnection = {
        id: uid("connection"),
        workspaceId: db.workspace.id,
        integrationId: id,
        status: "connected",
        accountLabel:
          id === "orcid" ? "0000-0002-1825-0097" : db.user.email,
        scopes: [...definition.scopes],
        connectedAt: now,
        connectedBy: actor.userId,
        data: {
          config: {},
          syncState: "idle",
          lastSyncAt: null,
        },
      };
      db.integrations = db.integrations.filter(
        (item) =>
          !(
            item.workspaceId === db.workspace.id && item.integrationId === id
          ),
      );
      db.integrations.push(connection);
      logActivity(db, {
        category: "integration",
        action: "connected an integration (demo)",
        target: definition.name,
        detail: "Simulated connection. No OAuth or network request was made.",
      });
      pushNotification(db, {
        kind: "integration",
        title: `${definition.name} connected (demo)`,
        description:
          "This is a simulated connection. No provider account was contacted.",
        href: "/app/settings/integrations",
      });
      return connection;
    });
  },

  /**
   * Config-aware connection used by the Phase 6 provider cards. The secret is
   * validated in memory, then only its last four characters are persisted.
   */
  connect: async (
    id: IntegrationId,
    input: ConnectInput,
  ): Promise<IntegrationConnection> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    const definition = integrationById(id);
    const adapter = adapterById(id);
    if (definition.capabilities.length === 0) {
      throw new Error(`${definition.name} is not available in this demo`);
    }
    const validation = adapter.validateConfig(input.config);
    if (!validation.ok) {
      const first = validation.issues[0];
      const error = new Error(first?.message ?? "Invalid provider configuration");
      throw Object.assign(error, {
        code: "invalid_config",
        field: first?.field,
      });
    }
    const lastFour = secretLastFourFor(id, input.config);
    return mutateDb((db) => {
      const existingIndex = db.integrations.findIndex(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === id,
      );
      const now = nowIso();
      const connection: IntegrationConnection = {
        id:
          existingIndex >= 0
            ? db.integrations[existingIndex].id
            : uid("connection"),
        workspaceId: db.workspace.id,
        integrationId: id,
        status: "connected",
        accountLabel:
          id === "orcid"
            ? (input.config.orcidId ?? "ORCID (demo)")
            : id === "zotero"
              ? `${input.config.libraryId ?? "Zotero"} (demo library)`
              : id === "github"
                ? `${input.config.username ?? "GitHub"} (demo account)`
                : id === "google-drive"
                  ? (input.config.folderName ?? "Drive folder (demo)")
                  : definition.demoAccount,
        scopes: [...(input.scopes ?? definition.scopes)],
        connectedAt: now,
        connectedBy: actor.userId,
        data: {
          config: publicConfig(id, input.config, lastFour),
          secretLastFour: lastFour,
          syncState: "idle",
          lastSyncAt: null,
        },
      };
      if (existingIndex >= 0) {
        db.integrations[existingIndex] = connection;
      } else {
        db.integrations.push(connection);
      }
      logActivity(db, {
        category: "integration",
        action: "configured an integration (demo)",
        target: definition.name,
        detail: "Simulated configuration. No OAuth or network request was made.",
      });
      pushNotification(db, {
        kind: "integration",
        title: `${definition.name} configured (demo)`,
        description:
          "Provider settings were saved locally. No account was contacted.",
        href: "/app/settings/integrations",
      });
      return connection;
    });
  },

  updateConfig: async (
    id: IntegrationId,
    input: { scopes: string[] },
  ): Promise<IntegrationConnection> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === id,
      );
      if (!connection) throw new Error("Integration is not connected");
      if (input.scopes.length === 0) throw new Error("Keep at least one scope");
      connection.scopes = [...input.scopes];
      logActivity(db, {
        category: "integration",
        action: "updated integration scopes (demo)",
        target: integrationById(id).name,
      });
      return connection;
    });
  },

  /** Persist a new non-secret configuration without rebuilding the connection. */
  saveProviderConfig: async (
    id: IntegrationId,
    config: Record<string, string>,
  ): Promise<IntegrationConnection> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    const adapter = adapterById(id);
    const validation = adapter.validateConfig(config);
    if (!validation.ok) {
      const first = validation.issues[0];
      throw Object.assign(
        new Error(first?.message ?? "Invalid provider configuration"),
        { code: "invalid_config", field: first?.field },
      );
    }
    const lastFour = secretLastFourFor(id, config);
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === id,
      );
      if (!connection) throw new Error("Integration is not connected");
      connection.data = {
        ...(connection.data ?? { config: {} }),
        config: publicConfig(id, config, lastFour),
        secretLastFour: lastFour ?? connection.data?.secretLastFour,
      };
      logActivity(db, {
        category: "integration",
        action: "updated provider configuration (demo)",
        target: integrationById(id).name,
      });
      return connection;
    });
  },

  disconnect: async (id: IntegrationId): Promise<{ id: IntegrationId }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === id,
      );
      if (!connection) throw new Error("Integration is not connected");
      db.integrations = db.integrations.filter(
        (item) => item.id !== connection.id,
      );
      // Provider-linked records remain, but their connection is now detached.
      db.integrationExternalRecords = db.integrationExternalRecords.filter(
        (record) => record.connectionId !== connection.id,
      );
      logActivity(db, {
        category: "integration",
        action: "disconnected an integration (demo)",
        target: integrationById(id).name,
      });
      return { id };
    });
  },

  previewSync: async (
    id: IntegrationId,
    input: {
      projectId?: string | null;
      selection?: string[];
      folderId?: string | null;
      repository?: string | null;
    } = {},
  ): Promise<SyncPreview> => {
    assertIntegrationId(id);
    return readDb((db) => {
      const connection =
        db.integrations.find(
          (item) =>
            item.workspaceId === db.workspace.id && item.integrationId === id,
        ) ?? null;
      if (!connection) throw new Error("Integration is not connected");
      if (connection.status === "error") {
        throw new Error(connection.lastError ?? "Integration is in an error state");
      }
      const adapter = adapterById(id);
      const preview = adapter.previewSync(input, existingPaperContext(db.papers));
      if (input.selection && input.selection.length > 0) {
        const selected = new Set(input.selection);
        return {
          ...preview,
          items: preview.items.filter((item) => selected.has(item.externalId)),
        };
      }
      return preview;
    });
  },

  listSyncJobs: (providerId?: IntegrationId): Promise<IntegrationSyncJob[]> =>
    readDb((db) =>
      db.integrationSyncJobs
        .filter(
          (job) =>
            job.workspaceId === db.workspace.id &&
            (!providerId || job.providerId === providerId),
        )
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  listExternalRecords: (
    providerId?: IntegrationId,
    projectId?: string | null,
  ): Promise<IntegrationExternalRecord[]> =>
    readDb((db) =>
      db.integrationExternalRecords
        .filter(
          (record) =>
            record.workspaceId === db.workspace.id &&
            (!providerId || record.providerId === providerId) &&
            (projectId === undefined || record.projectId === projectId),
        )
        .sort((a, b) => b.linkedAt.localeCompare(a.linkedAt)),
    ),

  /**
   * Import selected Zotero items by reusing the existing import engine.
   * Duplicate handling is deterministic and the import job remains auditable.
   */
  importZotero: async (input: {
    selection: string[];
    projectId: string | null;
    folderId?: string | null;
    overwriteDuplicates?: boolean;
  }): Promise<{ syncJob: IntegrationSyncJob; preview: SyncPreview }> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    assertPermissionFor(identity, "integration:manage");
    const preview = await integrationsApi.previewSync("zotero", {
      projectId: input.projectId,
      selection: input.selection,
      folderId: input.folderId ?? null,
    });
    const selected = preview.items.filter(
      (item) => item.kind === "paper" && input.selection.includes(item.externalId),
    );
    if (selected.length === 0) {
      throw new Error("Select at least one Zotero item to import");
    }

    const valuesRecords: ParsedSourceRecord[] = selected.map((item, index) => {
      const metadata = item.metadata;
      return {
        sourceIndex: index,
        values: {
          title: item.title,
          authors: String(metadata.authors ?? ""),
          year: String(metadata.year ?? ""),
          journal: String(metadata.journal ?? ""),
          doi: String(metadata.doi ?? ""),
          tags: String(metadata.tags ?? ""),
          citation: String(metadata.citation ?? ""),
          url: item.sourceUrl ?? "",
          externalId: item.externalId,
        },
      };
    });
    const columns = detectColumns(valuesRecords);
    const mapping = defaultMapping(columns);
    const validation = await importApi.validateImport({
      records: valuesRecords,
      mapping,
      projectId: input.projectId,
    });
    const job = await importApi.createImportJob({
      source: "zotero",
      fileName: `${integrationById("zotero").name} demo library`,
      mapping,
      records: toImportRecords(validation.records),
    });
    const summary = await importApi.executeImport(job.id, {
      overwriteDuplicates: input.overwriteDuplicates,
    });

    const syncJob = await mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id &&
          item.integrationId === "zotero",
      );
      if (!connection) throw new Error("Zotero is not connected");
      const created = createSyncJob(
        db,
        {
          providerId: "zotero",
          kind: "import",
          status: "completed",
          simulated: true,
          summary: summarizeSync({
            total: summary.total,
            created: summary.imported,
            skipped: summary.skipped,
            failed: summary.failed,
          }),
          externalRecordIds: [],
          projectId: input.projectId,
        },
        actor.userId,
      );
      const externalIds: string[] = [];
      selected.forEach((item) => {
        const record = createExternalRecord(db, {
          providerId: "zotero",
          connectionId: connection.id,
          syncJobId: created.id,
          kind: "paper",
          externalId: item.externalId,
          title: item.title,
          projectId: input.projectId,
          metadata: item.metadata,
          sourceUrl: item.sourceUrl,
        });
        externalIds.push(record.id);
      });
      created.externalRecordIds = externalIds;
      connection.data = {
        ...(connection.data ?? { config: {} }),
        syncState: "idle",
        lastSyncAt: created.completedAt,
      };
      logActivity(db, {
        category: "integration",
        action: "completed a simulated Zotero import",
        target: integrationById("zotero").name,
        detail: `${summary.imported} imported · ${summary.skipped} skipped · ${summary.failed} failed`,
        projectId: input.projectId,
      });
      return created;
    });
    return { syncJob, preview };
  },

  /** Store ORCID profile, employment, education, and works as external records. */
  importOrcid: async (input: {
    selection: string[];
    projectId: string | null;
  }): Promise<IntegrationSyncJob> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    const preview = await integrationsApi.previewSync("orcid", {
      selection: input.selection,
    });
    if (preview.items.length === 0) {
      throw new Error("Select at least one ORCID record to import");
    }
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === "orcid",
      );
      if (!connection) throw new Error("ORCID is not connected");
      const syncJob = createSyncJob(
        db,
        {
          providerId: "orcid",
          kind: "profile",
          status: "completed",
          simulated: true,
          summary: summarizeSync({
            total: preview.items.length,
            created: preview.items.length,
          }),
          externalRecordIds: [],
          projectId: input.projectId,
        },
        actor.userId,
      );
      syncJob.externalRecordIds = preview.items.map((item) => {
        const record = createExternalRecord(db, {
          providerId: "orcid",
          connectionId: connection.id,
          syncJobId: syncJob.id,
          kind: item.kind,
          externalId: item.externalId,
          title: item.title,
          projectId: input.projectId,
          metadata: item.metadata,
          sourceUrl: item.sourceUrl,
        });
        return record.id;
      });
      connection.data = {
        ...(connection.data ?? { config: {} }),
        syncState: "idle",
        lastSyncAt: syncJob.completedAt,
      };
      logActivity(db, {
        category: "integration",
        action: "imported a simulated ORCID profile",
        target: integrationById("orcid").name,
        detail: `${preview.items.length} records stored as external identity metadata.`,
        projectId: input.projectId,
      });
      return syncJob;
    });
  },

  /** Import Drive file metadata only. No binary content is downloaded. */
  importDriveMetadata: async (input: {
    selection: string[];
    projectId: string | null;
  }): Promise<IntegrationSyncJob> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    assertPermissionFor(identity, "integration:manage");
    const preview = await integrationsApi.previewSync("google-drive", {
      selection: input.selection,
    });
    const files = preview.items.filter(
      (item) => item.kind === "file" && input.selection.includes(item.externalId),
    );
    if (files.length === 0) {
      throw new Error("Select at least one file to import metadata for");
    }
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id &&
          item.integrationId === "google-drive",
      );
      if (!connection) throw new Error("Google Drive is not connected");
      const existingIds = new Set(
        db.files
          .map((file) => file.provenance?.sourceExternalId)
          .filter((value): value is string => Boolean(value)),
      );
      const syncJob = createSyncJob(
        db,
        {
          providerId: "google-drive",
          kind: "file_metadata",
          status: "completed",
          simulated: true,
          summary: summarizeSync({ total: files.length }),
          externalRecordIds: [],
          projectId: input.projectId,
        },
        actor.userId,
      );
      const uploader = personFromDb(db);
      files.forEach((item) => {
        const duplicate = existingIds.has(item.externalId);
        if (duplicate) {
          syncJob.summary.skipped += 1;
          return;
        }
        const record = createExternalRecord(db, {
          providerId: "google-drive",
          connectionId: connection.id,
          syncJobId: syncJob.id,
          kind: "file",
          externalId: item.externalId,
          title: item.title,
          projectId: input.projectId,
          metadata: item.metadata,
          sourceUrl: item.sourceUrl,
        });
        syncJob.externalRecordIds.push(record.id);
        const mimeType = String(item.metadata.mimeType ?? "");
        const file: ResearchFile = {
          id: uid("file"),
          name: String(item.metadata.name ?? item.title),
          kind: fileKindFromMime(mimeType),
          size: Number(item.metadata.sizeBytes ?? 0),
          folderId: null,
          projectId: input.projectId,
          uploadedAt: nowIso(),
          uploadedBy: uploader,
          starred: false,
          description: `Metadata imported from Google Drive (demo). MIME type: ${mimeType}.`,
          provenance: {
            source: "google-drive",
            sourceExternalId: item.externalId,
            importedAt: nowIso(),
            syncJobId: syncJob.id,
            metadataOnly: true,
            sourceUrl: item.sourceUrl,
          },
        };
        db.files.unshift(file);
        syncJob.summary.created += 1;
        existingIds.add(item.externalId);
      });
      connection.data = {
        ...(connection.data ?? { config: {} }),
        syncState: "idle",
        lastSyncAt: syncJob.completedAt,
      };
      logActivity(db, {
        category: "integration",
        action: "imported Drive file metadata (simulated)",
        target: integrationById("google-drive").name,
        detail: `${syncJob.summary.created} file metadata records created. No files were downloaded.`,
        projectId: input.projectId,
      });
      pushNotification(db, {
        kind: "integration",
        title: "Drive metadata imported (demo)",
        description: `${syncJob.summary.created} file metadata records were added. No binary files were downloaded.`,
        href: "/app/files",
      });
      return syncJob;
    });
  },

  linkRepository: async (input: {
    projectId: string;
    externalId: string;
  }): Promise<IntegrationExternalRecord> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    assertPermissionFor(identity, "integration:manage");
    const preview = await integrationsApi.previewSync("github", {
      repository: input.externalId,
    });
    const item = preview.items.find(
      (candidate) => candidate.externalId === input.externalId,
    );
    if (!item) throw new Error("Repository was not found in the demo account");
    return mutateDb((db) => {
      if (!db.projects.some((project) => project.id === input.projectId)) {
        throw new Error("Project not found");
      }
      const connection = db.integrations.find(
        (entry) =>
          entry.workspaceId === db.workspace.id &&
          entry.integrationId === "github",
      );
      if (!connection) throw new Error("GitHub is not connected");
      const existing = db.integrationExternalRecords.find(
        (record) =>
          record.providerId === "github" &&
          record.externalId === input.externalId &&
          record.projectId === input.projectId,
      );
      if (existing) throw new Error("This repository is already linked to the project");
      const syncJob = createSyncJob(
        db,
        {
          providerId: "github",
          kind: "repository_link",
          status: "completed",
          simulated: true,
          summary: summarizeSync({ total: 1, created: 1 }),
          externalRecordIds: [],
          projectId: input.projectId,
        },
        actor.userId,
      );
      const record = createExternalRecord(db, {
        providerId: "github",
        connectionId: connection.id,
        syncJobId: syncJob.id,
        kind: "repository",
        externalId: item.externalId,
        title: item.title,
        projectId: input.projectId,
        metadata: item.metadata,
        sourceUrl: item.sourceUrl,
      });
      syncJob.externalRecordIds = [record.id];
      logActivity(db, {
        category: "integration",
        action: "linked a demo repository to a project",
        target: item.title,
        detail: `Commit ${String(item.metadata.commitSha ?? "unknown")} · ${String(item.metadata.defaultBranch ?? "main")}`,
        projectId: input.projectId,
      });
      pushNotification(db, {
        kind: "integration",
        title: "Repository linked (demo)",
        description: `${item.title} was linked to the project with demo GitHub metadata.`,
        href: `/app/projects/${input.projectId}`,
      });
      return record;
    });
  },

  unlinkExternalRecord: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:delete");
    return mutateDb((db) => {
      const record = db.integrationExternalRecords.find((item) => item.id === id);
      if (!record) throw new Error("Linked record not found");
      assertWorkspace(db, record.workspaceId);
      db.integrationExternalRecords = db.integrationExternalRecords.filter(
        (item) => item.id !== id,
      );
      logActivity(db, {
        category: "integration",
        action: "removed a linked provider record",
        target: record.title,
        projectId: record.projectId,
      });
      return { id };
    });
  },

  listApiKeys: (): Promise<DemoApiKey[]> =>
    readDb((db) =>
      db.apiKeys
        .filter((key) => key.workspaceId === db.workspace.id)
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  createDemoApiKey: async (
    input: DemoApiKeyInput,
  ): Promise<{ record: DemoApiKey; token: string }> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    const name = input.name.trim();
    if (name.length < 3) throw new Error("Give the key a name of at least 3 characters");
    if (input.scopes.length === 0) throw new Error("Select at least one scope");
    if (input.scopes.some((scope) => !apiKeyScopeOptions.includes(scope))) {
      throw new Error("Choose only supported demo scopes");
    }
    // Obvious nonfunctional token. Only the prefix and last four characters are
    // persisted; the full value is returned once and never logged.
    const token = `${DEMO_TOKEN_PREFIX}_${uid("token")}`;
    const now = new Date();
    const expiresAt =
      input.expiresInDays && input.expiresInDays > 0
        ? new Date(now.getTime() + input.expiresInDays * 86_400_000).toISOString()
        : null;
    const record = await mutateDb((db) => {
      const key: DemoApiKey = {
        id: uid("api_key"),
        workspaceId: db.workspace.id,
        name,
        prefix: DEMO_TOKEN_PREFIX,
        lastFour: token.slice(-4),
        scopes: [...input.scopes],
        createdBy: actor.userId,
        createdAt: now.toISOString(),
        revokedAt: null,
        expiresAt,
        lastUsedAt: null,
        usageCount: 0,
      };
      db.apiKeys.unshift(key);
      logActivity(db, {
        category: "integration",
        action: "created a demo API key",
        target: name,
        detail: "Nonfunctional demo credential. The full token is never stored.",
      });
      pushNotification(db, {
        kind: "integration",
        title: "Demo API key created",
        description: `${name} is a nonfunctional demo key for interface testing.`,
        href: "/app/settings/integrations",
      });
      return key;
    });
    return { record, token };
  },

  revokeApiKey: async (id: string): Promise<DemoApiKey> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const key = db.apiKeys.find((item) => item.id === id);
      if (!key) throw new Error("API key not found");
      assertWorkspace(db, key.workspaceId);
      if (key.revokedAt) throw new Error("This key is already revoked");
      key.revokedAt = new Date().toISOString();
      logActivity(db, {
        category: "integration",
        action: "revoked a demo API key",
        target: key.name,
      });
      return key;
    });
  },

  /** Simulated usage counter, so the UI can show last-used metadata honestly. */
  simulateApiKeyUsage: async (id: string): Promise<DemoApiKey> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const key = db.apiKeys.find((item) => item.id === id);
      if (!key) throw new Error("API key not found");
      assertWorkspace(db, key.workspaceId);
      if (key.revokedAt) throw new Error("Revoked keys cannot be used");
      if (key.expiresAt && new Date(key.expiresAt).getTime() < Date.now()) {
        throw new Error("This demo key has expired");
      }
      key.usageCount += 1;
      key.lastUsedAt = new Date().toISOString();
      logActivity(db, {
        category: "integration",
        action: "simulated demo API key usage",
        target: key.name,
        detail: "No API request was made. The usage counter is local only.",
      });
      return key;
    });
  },

  listWebhooks: (): Promise<WebhookConfig[]> =>
    readDb((db) =>
      db.webhooks
        .filter((webhook) => webhook.workspaceId === db.workspace.id)
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  createWebhook: async (input: WebhookInput): Promise<WebhookConfig> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    if (!input.url.startsWith("https://")) {
      throw new Error("Use an https:// endpoint");
    }
    if (input.events.length === 0) throw new Error("Select at least one event");
    return mutateDb((db) => {
      const now = nowIso();
      const webhook: WebhookConfig = {
        id: uid("webhook"),
        workspaceId: db.workspace.id,
        name: input.name.trim(),
        url: input.url.trim(),
        events: [...input.events],
        enabled: input.enabled,
        createdAt: now,
        updatedAt: now,
        lastTestedAt: null,
        lastTestResult: null,
      };
      db.webhooks.unshift(webhook);
      logActivity(db, {
        category: "integration",
        action: "created a demo webhook",
        target: webhook.name,
        detail: "No network delivery is configured in this local demo.",
      });
      return webhook;
    });
  },

  updateWebhook: async (
    id: string,
    input: Partial<WebhookInput>,
  ): Promise<WebhookConfig> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const webhook = db.webhooks.find((item) => item.id === id);
      if (!webhook) throw new Error("Webhook not found");
      assertWorkspace(db, webhook.workspaceId);
      if (input.url !== undefined && !input.url.startsWith("https://")) {
        throw new Error("Use an https:// endpoint");
      }
      if (input.events !== undefined && input.events.length === 0) {
        throw new Error("Select at least one event");
      }
      Object.assign(webhook, input, { updatedAt: nowIso() });
      logActivity(db, {
        category: "integration",
        action: "updated a demo webhook",
        target: webhook.name,
      });
      return webhook;
    });
  },

  listWebhookDeliveries: (webhookId?: string): Promise<WebhookDelivery[]> =>
    readDb((db) =>
      db.webhookDeliveries
        .filter(
          (delivery) =>
            delivery.workspaceId === db.workspace.id &&
            (!webhookId || delivery.webhookId === webhookId),
        )
        .sort((a, b) => b.requestedAt.localeCompare(a.requestedAt)),
    ),

  testWebhookDemo: async (
    id: string,
  ): Promise<{
    ok: true;
    simulated: true;
    message: string;
    webhook: WebhookConfig;
    delivery: WebhookDelivery;
  }> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const webhook = db.webhooks.find((item) => item.id === id);
      if (!webhook) throw new Error("Webhook not found");
      assertWorkspace(db, webhook.workspaceId);
      const now = nowIso();
      webhook.lastTestedAt = now;
      webhook.lastTestResult = "success";
      webhook.updatedAt = now;
      const eventType = webhook.events[0] ?? "review.approved";
      const delivery = createWebhookDelivery(db, {
        webhookId: webhook.id,
        eventType,
        status: "simulated_success",
        responseStatus: 200,
        attempt: 1,
        actorId: actor.userId,
        error: undefined,
      });
      logActivity(db, {
        category: "integration",
        action: "ran a simulated webhook test",
        target: webhook.name,
        detail: "No network request was sent.",
      });
      return {
        ok: true,
        simulated: true,
        message:
          "Simulated delivery succeeded. No network request was sent and no endpoint was contacted.",
        webhook,
        delivery,
      };
    });
  },

  retryWebhookDelivery: async (deliveryId: string): Promise<WebhookDelivery> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const original = db.webhookDeliveries.find(
        (item) => item.id === deliveryId,
      );
      if (!original) throw new Error("Delivery not found");
      assertWorkspace(db, original.workspaceId);
      const webhook = db.webhooks.find((item) => item.id === original.webhookId);
      if (!webhook) throw new Error("Webhook not found");
      if (!webhook.enabled) {
        throw new Error("Enable the webhook before retrying a simulated delivery");
      }
      const delivery = createWebhookDelivery(db, {
        webhookId: webhook.id,
        eventType: original.eventType,
        status: "simulated_success",
        responseStatus: 200,
        attempt: original.attempt + 1,
        actorId: actor.userId,
      });
      webhook.lastTestedAt = delivery.requestedAt;
      webhook.lastTestResult = "success";
      webhook.updatedAt = delivery.requestedAt;
      logActivity(db, {
        category: "integration",
        action: "retried a simulated webhook delivery",
        target: webhook.name,
        detail: `Attempt ${delivery.attempt}. No network request was sent.`,
      });
      return delivery;
    });
  },

  removeWebhook: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const webhook = db.webhooks.find((item) => item.id === id);
      if (!webhook) throw new Error("Webhook not found");
      assertWorkspace(db, webhook.workspaceId);
      db.webhooks = db.webhooks.filter((item) => item.id !== id);
      db.webhookDeliveries = db.webhookDeliveries.filter(
        (delivery) => delivery.webhookId !== id,
      );
      logActivity(db, {
        category: "integration",
        action: "deleted a demo webhook",
        target: webhook.name,
      });
      return { id };
    });
  },

  /** Export a typed event envelope preview; never sent to a network endpoint. */
  webhookPayloadPreview: (
    webhookId: string,
    eventType: string,
    workspaceId = "ws_northlight",
    actorId = "user_demo",
  ): Record<string, unknown> => {
    void webhookId;
    return {
      id: uid("event"),
      type: eventType,
      workspaceId,
      actorId,
      occurredAt: nowIso(),
      payload: {
        simulated: true,
        note: "Preview only. No request is sent to the configured URL.",
      },
    };
  },

  /** Convenience for error-boundary UI. */
  statusLabel: (id: IntegrationId, connection: IntegrationConnection | null) =>
    providerStatusLabels[
      deriveProviderStatus(connection ?? undefined, {
        configComplete: isConfigComplete(id, connection),
      })
    ],

  normalizeError: normalizeIntegrationError,
};

function createWebhookDelivery(
  db: {
    workspace: { id: string };
    webhookDeliveries: WebhookDelivery[];
  },
  input: {
    webhookId: string;
    eventType: string;
    status: WebhookDelivery["status"];
    responseStatus: number;
    attempt: number;
    actorId: string;
    error?: string;
  },
): WebhookDelivery {
  const requestedAt = nowIso();
  const delivery: WebhookDelivery = {
    id: uid("delivery"),
    workspaceId: db.workspace.id,
    webhookId: input.webhookId,
    eventType: input.eventType,
    status: input.status,
    responseStatus: input.responseStatus,
    attempt: input.attempt,
    simulated: true,
    requestedAt,
    completedAt: requestedAt,
    payloadPreview: JSON.stringify({
      id: uid("event"),
      type: input.eventType,
      workspaceId: db.workspace.id,
      actorId: input.actorId,
      occurredAt: requestedAt,
      payload: { simulated: true },
    }),
    error: input.error,
  };
  db.webhookDeliveries.unshift(delivery);
  return delivery;
}

export type { ExportScope };
