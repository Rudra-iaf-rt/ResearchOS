import type {
  BackupManifest,
  ExportFormat,
  ExportJob,
  ExportRecordCounts,
  ExportScope,
  Paper,
  ResearchDatabase,
} from "@/types";
import { uid } from "@/lib/format";
import { sha256 } from "@/lib/checksum";
import { toCsv } from "@/lib/csv";
import { RestoreValidationError } from "@/lib/errors";
import { logActivity, pushNotification } from "@/services/domain/events";
import { transport } from "@/services/transport";
import {
  assertPermissionFor,
  getCollaborationContext,
  mutateAuthorized,
} from "@/features/collaboration/access";
import {
  BACKUP_FORMAT,
  BACKUP_KIND,
  BACKUP_SCHEMA_VERSION,
  EXCLUDED_COLLECTIONS,
  FULL_BACKUP_COLLECTIONS,
  PARTIAL_EXPORT_KIND,
  parseBackupEnvelope,
  sanitizePayload,
  validateBackupRecords,
  validateManifest,
  validateRestoreRelationships,
  type BackupCollection,
} from "./backup-schema";

export const APP_VERSION = "0.1.0";
export { BACKUP_KIND, BACKUP_SCHEMA_VERSION };

type ExportPayload = Record<string, unknown[]>;

export interface ExportRequest {
  scope: ExportScope;
  format: ExportFormat;
  projectId?: string | null;
}

export interface ExportResult {
  job: ExportJob;
  content: string;
  mimeType: string;
  fileName: string;
  manifest?: BackupManifest;
}

export interface BackupEnvelope {
  kind: string;
  schemaVersion: number;
  appVersion: string;
  manifest: BackupManifest;
  payload: ExportPayload;
}

export interface RestorePreview {
  schemaVersion: number;
  appVersion: string;
  checksumVerified: boolean;
  collections: Array<{ name: string; incoming: number; collisions: number }>;
  counts: ExportRecordCounts;
  totalRecords: number;
  collisionCount: number;
  duplicatePapers: number;
  warnings: string[];
  complete: boolean;
  workspaceMatch: boolean;
}

export interface RestoreOptions {
  /** Explicitly import a backup from another workspace into the active one. */
  remapWorkspace?: boolean;
}

export interface RestoreResult {
  strategy: "merge" | "clean";
  imported: number;
  skipped: number;
  collections: string[];
  warnings: string[];
  remappedWorkspace: boolean;
}

function byteLength(content: string): number {
  return typeof TextEncoder !== "undefined"
    ? new TextEncoder().encode(content).length
    : content.length;
}

function isActiveRecord(
  db: ResearchDatabase,
  record: unknown,
): boolean {
  if (!record || typeof record !== "object") return false;
  const workspaceId = (record as { workspaceId?: string }).workspaceId;
  return !workspaceId || workspaceId === db.workspace.id;
}

function activeList<T>(db: ResearchDatabase, collection: string): T[] {
  const value = (db as unknown as Record<string, unknown>)[collection];
  if (!Array.isArray(value)) return [];
  return value.filter((record) => isActiveRecord(db, record)) as T[];
}

function collectWorkspacePayload(db: ResearchDatabase): ExportPayload {
  const payload: ExportPayload = {};
  FULL_BACKUP_COLLECTIONS.forEach((collection) => {
    if (collection === "templates") {
      payload[collection] = structuredClone(
        (db.templates ?? []).filter(
          (template) =>
            template.system ||
            !template.workspaceId ||
            template.workspaceId === db.workspace.id,
        ),
      );
      return;
    }
    payload[collection] = structuredClone(activeList(db, collection));
  });
  return payload;
}

function collectForScope(
  db: ResearchDatabase,
  scope: ExportScope,
  projectId: string | null,
): ExportPayload {
  if (scope === "workspace") return collectWorkspacePayload(db);

  const project = projectId
    ? db.projects.find(
        (item) => item.id === projectId && isActiveRecord(db, item),
      )
    : null;
  if (projectId && !project) throw new Error("Project not found");

  switch (scope) {
    case "project": {
      const id = projectId as string;
      const notebooks = activeList<ResearchDatabase["notebooks"][number]>(
        db,
        "notebooks",
      ).filter((item) => item.projectId === id);
      const experiments = activeList<ResearchDatabase["experiments"][number]>(
        db,
        "experiments",
      ).filter((item) => item.projectId === id);
      const experimentIds = new Set(experiments.map((item) => item.id));
      const hypotheses = activeList<ResearchDatabase["hypotheses"][number]>(
        db,
        "hypotheses",
      ).filter((item) => item.projectId === id);
      const hypothesisIds = new Set(hypotheses.map((item) => item.id));
      const decisions = activeList<ResearchDatabase["decisions"][number]>(
        db,
        "decisions",
      ).filter((item) => item.projectId === id);
      const graphNodes = activeList<ResearchDatabase["graphNodes"][number]>(
        db,
        "graphNodes",
      ).filter((node) => node.metadata?.projectId === id);
      const graphNodeIds = new Set(graphNodes.map((node) => node.id));
      return {
        projects: activeList<ResearchDatabase["projects"][number]>(
          db,
          "projects",
        ).filter((item) => item.id === id),
        tasks: activeList<ResearchDatabase["tasks"][number]>(
          db,
          "tasks",
        ).filter((item) => item.projectId === id),
        milestones: activeList<ResearchDatabase["milestones"][number]>(
          db,
          "milestones",
        ).filter((item) => item.projectId === id),
        notebooks,
        papers: activeList<ResearchDatabase["papers"][number]>(
          db,
          "papers",
        ).filter((item) => item.projectId === id),
        files: activeList<ResearchDatabase["files"][number]>(
          db,
          "files",
        ).filter((item) => item.projectId === id),
        folders: activeList<ResearchDatabase["folders"][number]>(
          db,
          "folders",
        ).filter((item) => item.projectId === id),
        experiments,
        experimentRuns: activeList<ResearchDatabase["experimentRuns"][number]>(
          db,
          "experimentRuns",
        ).filter(
          (item) =>
            item.projectId === id || experimentIds.has(item.experimentId),
        ),
        hypotheses,
        evidence: activeList<ResearchDatabase["evidence"][number]>(
          db,
          "evidence",
        ).filter((item) => hypothesisIds.has(item.hypothesisId)),
        decisions,
        snapshots: activeList<ResearchDatabase["snapshots"][number]>(
          db,
          "snapshots",
        ).filter((item) => item.projectId === id),
        versions: activeList<ResearchDatabase["versions"][number]>(
          db,
          "versions",
        ).filter(
          (item) =>
            (item.artifactType === "project" && item.artifactId === id) ||
            (item.artifactType === "experiment" &&
              experimentIds.has(item.artifactId)),
        ),
        graphNodes,
        graphEdges: activeList<ResearchDatabase["graphEdges"][number]>(
          db,
          "graphEdges",
        ).filter(
          (item) => graphNodeIds.has(item.from) || graphNodeIds.has(item.to),
        ),
        comments: activeList<ResearchDatabase["comments"][number]>(
          db,
          "comments",
        ).filter(
          (item) =>
            (item.artifactType === "project" && item.artifactId === id) ||
            (item.artifactType === "experiment" &&
              experimentIds.has(item.artifactId)) ||
            (item.artifactType === "decision" &&
              decisions.some((decision) => decision.id === item.artifactId)) ||
            (item.artifactType === "notebook" &&
              notebooks.some((notebook) => notebook.id === item.artifactId)),
        ),
        reviews: activeList<ResearchDatabase["reviews"][number]>(
          db,
          "reviews",
        ).filter((item) => item.projectId === id),
        shares: activeList<ResearchDatabase["shares"][number]>(
          db,
          "shares",
        ).filter(
          (item) =>
            (item.artifactType === "project" && item.artifactId === id) ||
            (item.artifactType === "experiment" &&
              experimentIds.has(item.artifactId)) ||
            (item.artifactType === "decision" &&
              decisions.some((decision) => decision.id === item.artifactId)),
        ),
        activity: activeList<ResearchDatabase["activity"][number]>(
          db,
          "activity",
        ).filter((item) => item.projectId === id),
        researchLog: activeList<ResearchDatabase["researchLog"][number]>(
          db,
          "researchLog",
        ).filter((item) => item.projectId === id),
      };
    }
    case "library":
      return {
        papers: structuredClone(activeList(db, "papers")),
        citations: structuredClone(activeList(db, "citations")),
      };
    case "notebook":
      return { notebooks: structuredClone(activeList(db, "notebooks")) };
    case "experiments":
      return {
        experiments: structuredClone(activeList(db, "experiments")),
        experimentRuns: structuredClone(activeList(db, "experimentRuns")),
      };
    case "hypotheses":
      return {
        hypotheses: structuredClone(activeList(db, "hypotheses")),
        evidence: structuredClone(activeList(db, "evidence")),
      };
    case "decisions":
      return { decisions: structuredClone(activeList(db, "decisions")) };
    case "snapshots":
      return { snapshots: structuredClone(activeList(db, "snapshots")) };
    case "comments":
      return {
        comments: structuredClone(activeList(db, "comments")),
        reviews: structuredClone(activeList(db, "reviews")),
      };
    case "files":
      return {
        files: structuredClone(activeList(db, "files")),
        folders: structuredClone(activeList(db, "folders")),
      };
    case "activity":
      return {
        activity: structuredClone(activeList(db, "activity")),
        researchLog: structuredClone(activeList(db, "researchLog")),
      };
    default: {
      const exhaustive: never = scope;
      throw new Error(`Unsupported export scope: ${String(exhaustive)}`);
    }
  }
}

function countsForPayload(payload: ExportPayload): ExportRecordCounts {
  const counts: ExportRecordCounts = {};
  Object.entries(payload).forEach(([collection, records]) => {
    counts[collection] = records.length;
  });
  return counts;
}

function totalCount(counts: ExportRecordCounts): number {
  return Object.values(counts).reduce<number>(
    (sum, value) => sum + (value ?? 0),
    0,
  );
}

function normalizeTitle(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, "");
}

function papersToCsv(papers: Paper[]): string {
  const header = [
    "Title",
    "Authors",
    "Year",
    "Journal",
    "DOI",
    "Tags",
    "Project",
    "Read status",
    "Added",
  ];
  const rows = papers.map((paper) => [
    paper.title,
    paper.authors.join("; "),
    String(paper.year),
    paper.journal,
    paper.doi,
    paper.tags.join("; "),
    paper.projectId ?? "",
    paper.readStatus,
    paper.addedAt,
  ]);
  return toCsv([header, ...rows]);
}

function papersToBibTeX(papers: Paper[]): string {
  return papers
    .map((paper) => {
      const key = normalizeTitle(paper.title).slice(0, 24) || paper.id;
      const fields: Array<[string, string]> = [
        ["title", paper.title],
        ["author", paper.authors.join(" and ")],
        ["year", String(paper.year)],
        ["journal", paper.journal],
        ["doi", paper.doi],
        ["abstract", paper.abstract],
        ["keywords", paper.tags.join(", ")],
        ["url", paper.url ?? ""],
      ];
      const body = fields
        .filter(([, value]) => value.trim())
        .map(([name, value]) => `  ${name} = {${value}}`)
        .join(",\n");
      return `@article{${key},\n${body}\n}`;
    })
    .join("\n\n");
}

function notebooksToMarkdown(
  notebooks: ResearchDatabase["notebooks"],
): string {
  const stripHtml = (value: string) =>
    value
      .replace(/<[^>]+>/g, " ")
      .replace(/&nbsp;/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  return notebooks
    .map((notebook) => {
      const entries = notebook.entries
        .map(
          (entry) =>
            `### ${entry.title}\n\n${stripHtml(entry.content)}\n\n_Updated ${entry.updatedAt}_`,
        )
        .join("\n\n");
      return `# ${notebook.title}\n\n${notebook.description}\n\n${entries}`;
    })
    .join("\n\n---\n\n");
}

function buildContent(
  payload: ExportPayload,
  format: ExportFormat,
): { content: string; mimeType: string; extension: string } {
  if (format === "csv") {
    return {
      content: papersToCsv((payload.papers ?? []) as Paper[]),
      mimeType: "text/csv",
      extension: "csv",
    };
  }
  if (format === "bibtex") {
    return {
      content: papersToBibTeX((payload.papers ?? []) as Paper[]),
      mimeType: "application/x-bibtex",
      extension: "bib",
    };
  }
  return {
    content: notebooksToMarkdown(
      (payload.notebooks ?? []) as ResearchDatabase["notebooks"],
    ),
    mimeType: "text/markdown",
    extension: "md",
  };
}

function fileBase(scope: ExportScope, projectId: string | null): string {
  const stamp = new Date().toISOString().slice(0, 10);
  if (scope === "project" && projectId) return `researchos-project-${projectId}-${stamp}`;
  return `researchos-${scope}-${stamp}`;
}

function collectionChecksums(payload: ExportPayload): Record<string, string> {
  const checksums: Record<string, string> = {};
  Object.entries(payload).forEach(([collection, records]) => {
    checksums[collection] = sha256(JSON.stringify(records));
  });
  return checksums;
}

export async function createExport(request: ExportRequest): Promise<ExportResult> {
  const { identity, actor } = await getCollaborationContext();
  assertPermissionFor(identity, "data:export");
  if (request.scope === "project" && !request.projectId) {
    throw new Error("Choose a project to export");
  }
  return mutateAuthorized("data:export", (db) => {
    const rawPayload = collectForScope(db, request.scope, request.projectId ?? null);
    const sanitized = sanitizePayload(rawPayload);
    const payload = sanitized.payload;
    const counts = countsForPayload(payload);
    if (request.format !== "json") {
      const many =
        request.format === "markdown" ? payload.notebooks : payload.papers;
      if (!many || many.length === 0) {
        throw new Error(
          request.format === "markdown"
            ? "This scope has no notebooks to export as Markdown."
            : "This scope has no library papers to export as CSV or BibTeX.",
        );
      }
    }
    const base = fileBase(request.scope, request.projectId ?? null);
    const now = new Date().toISOString();
    let envelope: BackupEnvelope | null = null;
    let content: string;
    let mimeType: string;
    let extension: string;

    if (request.format === "json") {
      const complete = request.scope === "workspace";
      const manifest: BackupManifest = {
        id: uid("backup"),
        exportJobId: "",
        workspaceId: db.workspace.id,
        schemaVersion: BACKUP_SCHEMA_VERSION,
        appVersion: APP_VERSION,
        checksum: sha256(JSON.stringify(payload)),
        checksumAlgorithm: "SHA-256",
        fileName: `${base}.json`,
        includedCollections: Object.keys(payload),
        recordCounts: counts,
        bytes: 0,
        createdBy: actor.userId,
        createdAt: now,
        scope: request.scope,
        complete,
        format: BACKUP_FORMAT,
        workspace: {
          id: db.workspace.id,
          name: db.workspace.name,
          slug: db.workspace.slug,
        },
        excludedCollections: complete ? [...EXCLUDED_COLLECTIONS] : [],
        excludedFields: sanitized.excludedFields,
        collectionChecksums: collectionChecksums(payload),
      };
      envelope = {
        kind: complete ? BACKUP_KIND : PARTIAL_EXPORT_KIND,
        schemaVersion: BACKUP_SCHEMA_VERSION,
        appVersion: APP_VERSION,
        manifest,
        payload,
      };
      content = JSON.stringify(envelope, null, 2);
      mimeType = "application/json";
      extension = "json";
    } else {
      const built = buildContent(payload, request.format);
      content = built.content;
      mimeType = built.mimeType;
      extension = built.extension;
    }

    const fileName = `${base}.${extension}`;
    const job: ExportJob = {
      id: uid("export"),
      workspaceId: db.workspace.id,
      scope: request.scope,
      format: request.format,
      fileName,
      includedCollections: Object.keys(payload),
      recordCounts: counts,
      bytes: byteLength(content),
      checksum: sha256(content),
      createdBy: actor.userId,
      createdAt: now,
      simulated: true,
    };
    if (envelope) {
      envelope.manifest.exportJobId = job.id;
      envelope.manifest.bytes = job.bytes;
      envelope.manifest.fileName = fileName;
      content = JSON.stringify(envelope, null, 2);
      db.backupManifests.unshift(structuredClone(envelope.manifest));
    }
    db.exportJobs.unshift(job);
    logActivity(db, {
      category: "integration",
      action:
        request.scope === "workspace"
          ? "exported the workspace"
          : `exported ${request.scope} data`,
      target: fileName,
      detail: `${totalCount(counts)} records · ${request.format.toUpperCase()} · ${job.bytes} bytes`,
      projectId: request.projectId ?? null,
    });
    pushNotification(db, {
      kind: "system",
      title: "Export completed",
      description: `${fileName} is ready to download. ${totalCount(counts)} records included.`,
      href: "/app/settings/data",
    });
    return {
      job,
      content,
      mimeType,
      fileName,
      manifest: envelope?.manifest,
    };
  });
}

export async function createBackup(): Promise<ExportResult> {
  return createExport({ scope: "workspace", format: "json" });
}

export function listExportJobs(): Promise<ExportJob[]> {
  return transport.read((db) =>
    db.exportJobs
      .filter((job) => job.workspaceId === db.workspace.id)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
  );
}

export function listBackupManifests(): Promise<BackupManifest[]> {
  return transport.read((db) =>
    db.backupManifests
      .filter((manifest) => manifest.workspaceId === db.workspace.id)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
  );
}

interface ParsedBackup {
  envelope: BackupEnvelope;
  warnings: string[];
  repairs: Array<{ collection: string; id: string; field: string }>;
  remappedWorkspace: boolean;
}

function collectForeignWorkspaces(envelope: BackupEnvelope): Set<string> {
  const found = new Set<string>();
  const consider = (value: unknown) => {
    if (typeof value === "string" && value) found.add(value);
  };
  consider(envelope.manifest.workspaceId);
  consider(envelope.manifest.workspace?.id);
  Object.values(envelope.payload).forEach((records) => {
    records.forEach((record) => {
      if (record && typeof record === "object") {
        consider((record as { workspaceId?: string }).workspaceId);
      }
    });
  });
  return found;
}

function parseBackupText(
  text: string,
  db: ResearchDatabase,
  strategy: "merge" | "clean",
  options: RestoreOptions,
): ParsedBackup {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (error) {
    throw new RestoreValidationError("Backup must be valid JSON.", [
      error instanceof Error ? error.message : "could not parse backup",
    ]);
  }
  if (!parsed || typeof parsed !== "object") {
    throw new RestoreValidationError("Backup must be a JSON object.", []);
  }

  let envelope: BackupEnvelope;
  try {
    envelope = parseBackupEnvelope(parsed) as BackupEnvelope;
  } catch (error) {
    throw new RestoreValidationError("Backup envelope is invalid.", [
      error instanceof Error ? error.message : "invalid envelope",
    ]);
  }

  const errors: string[] = [];
  const warnings: string[] = [];
  if (envelope.schemaVersion > BACKUP_SCHEMA_VERSION) {
    errors.push(
      `Unsupported backup schema version ${envelope.schemaVersion}. This build supports up to v${BACKUP_SCHEMA_VERSION}.`,
    );
  }
  if (envelope.manifest.schemaVersion !== envelope.schemaVersion) {
    errors.push("Backup schema version and manifest schema version do not match.");
  }

  const checksum = sha256(JSON.stringify(envelope.payload));
  const manifestResult = validateManifest(envelope, checksum, (collection) =>
    sha256(JSON.stringify(envelope.payload[collection] ?? [])),
  );
  const recordResult = validateBackupRecords(envelope.payload);
  errors.push(...manifestResult.errors, ...recordResult.errors);
  warnings.push(...manifestResult.warnings, ...recordResult.warnings);

  const foreignWorkspaces = collectForeignWorkspaces(envelope);
  const foreign = [...foreignWorkspaces].filter(
    (workspaceId) => workspaceId !== db.workspace.id,
  );
  let remappedWorkspace = false;
  if (foreign.length > 0) {
    if (options.remapWorkspace) {
      remappedWorkspace = true;
      warnings.push(
        `Records from workspace ${foreign.join(", ")} will be imported into the active workspace.`,
      );
    } else {
      errors.push(
        `This backup belongs to workspace ${foreign.join(", ")}. Enable workspace remapping to restore it into the active workspace.`,
      );
    }
  }

  const complete = Boolean(envelope.manifest.complete) || envelope.kind === BACKUP_KIND;
  const relationshipStrategy: "merge" | "clean" =
    strategy === "clean" && complete ? "clean" : "merge";
  const relationships = validateRestoreRelationships(
    envelope.payload,
    db,
    relationshipStrategy,
  );
  errors.push(...relationships.errors);
  warnings.push(...relationships.warnings);

  if (errors.length > 0) {
    throw new RestoreValidationError(
      `Backup validation failed: ${errors[0]}`,
      errors,
    );
  }

  return {
    envelope,
    warnings,
    repairs: relationships.repairs,
    remappedWorkspace,
  };
}

function collectionsFor(payload: ExportPayload): string[] {
  return Object.keys(payload).filter((key) =>
    (FULL_BACKUP_COLLECTIONS as readonly string[]).includes(key),
  );
}

export async function previewRestore(
  text: string,
  options: RestoreOptions = {},
): Promise<RestorePreview> {
  return transport.read((db) => {
    const parsed = parseBackupText(text, db, "clean", options);
    const { envelope, warnings, remappedWorkspace } = parsed;
    const collections = Object.entries(envelope.payload).map(
      ([name, incoming]) => {
        const target = (db as unknown as Record<string, unknown[]>)[name];
        const incomingIds = new Set(
          (incoming as Array<{ id?: string }>)
            .map((item) => item.id)
            .filter((value): value is string => Boolean(value)),
        );
        const collisions = Array.isArray(target)
          ? target
              .filter((item) => isActiveRecord(db, item))
              .filter((item) => {
                const id = (item as { id?: string }).id;
                return Boolean(id && incomingIds.has(id));
              }).length
          : 0;
        return {
          name,
          incoming: (incoming as unknown[]).length,
          collisions,
        };
      },
    );
    const counts = countsForPayload(envelope.payload);
    const incomingPapers = (envelope.payload.papers ?? []) as Paper[];
    const normalizedTitles = new Set(
      db.papers.map((paper) => normalizeTitle(paper.title)),
    );
    const normalizedDois = new Set(
      db.papers.map((paper) => paper.doi.toLowerCase()).filter(Boolean),
    );
    const duplicatePapers = incomingPapers.filter(
      (paper) =>
        (paper.doi && normalizedDois.has(paper.doi.toLowerCase())) ||
        normalizedTitles.has(normalizeTitle(paper.title)),
    ).length;
    const collisionCount = collections.reduce(
      (sum, item) => sum + item.collisions,
      0,
    );
    const previewWarnings = [...warnings];
    if (collisionCount > 0) {
      previewWarnings.push(
        `${collisionCount} incoming record${collisionCount === 1 ? "" : "s"} share an ID with existing data. Merge assigns new IDs; clean restore replaces the selected collections.`,
      );
    }
    if (duplicatePapers > 0) {
      previewWarnings.push(
        `${duplicatePapers} incoming paper${duplicatePapers === 1 ? "" : "s"} may duplicate existing library entries by DOI or title.`,
      );
    }
    if (envelope.schemaVersion < BACKUP_SCHEMA_VERSION) {
      previewWarnings.push(
        `Backup schema v${envelope.schemaVersion} predates v${BACKUP_SCHEMA_VERSION}; collections missing from the backup stay unchanged.`,
      );
    }
    return {
      schemaVersion: envelope.schemaVersion,
      appVersion: envelope.appVersion,
      checksumVerified: true,
      collections,
      counts,
      totalRecords: totalCount(counts),
      collisionCount,
      duplicatePapers,
      warnings: previewWarnings,
      complete:
        Boolean(envelope.manifest.complete) || envelope.kind === BACKUP_KIND,
      workspaceMatch:
        envelope.manifest.workspaceId === db.workspace.id && !remappedWorkspace,
    };
  });
}

const referenceMapByKey: Record<string, string> = {
  projectId: "projects",
  milestoneId: "milestones",
  parentTaskId: "tasks",
  notebookId: "notebooks",
  experimentId: "experiments",
  hypothesisId: "hypotheses",
  decisionId: "decisions",
  paperId: "papers",
  fileId: "files",
  folderId: "folders",
  snapshotId: "snapshots",
  taskId: "tasks",
  reviewId: "reviews",
  shareId: "shares",
  webhookId: "webhooks",
  connectionId: "integrations",
  syncJobId: "integrationSyncJobs",
  importJobId: "importJobs",
  exportJobId: "exportJobs",
  artifactId: "",
};

const artifactTypeToCollection: Record<string, string> = {
  project: "projects",
  notebook: "notebooks",
  experiment: "experiments",
  decision: "decisions",
  review: "reviews",
  graph_node: "graphNodes",
  paper: "papers",
  file: "files",
  snapshot: "snapshots",
  dataset: "files",
};

function remapRecordReferences(
  record: unknown,
  maps: Map<string, Map<string, string>>,
): void {
  if (Array.isArray(record)) {
    record.forEach((item) => remapRecordReferences(item, maps));
    return;
  }
  if (!record || typeof record !== "object") return;
  const row = record as Record<string, unknown>;
  Object.entries(row).forEach(([key, value]) => {
    if (typeof value === "string") {
      const collection = referenceMapByKey[key];
      const map = collection ? maps.get(collection) : undefined;
      if (map?.has(value)) row[key] = map.get(value);
      return;
    }
    if (value && typeof value === "object") {
      remapRecordReferences(value, maps);
    }
  });

  // Reference shapes such as `{ type, id }` and `{ artifactType, artifactId }`.
  const refType =
    typeof row.type === "string"
      ? row.type
      : typeof row.artifactType === "string"
        ? row.artifactType
        : null;
  if (refType) {
    const collection = artifactTypeToCollection[refType];
    const map = collection ? maps.get(collection) : undefined;
    const idKey = typeof row.artifactId === "string" ? "artifactId" : "id";
    const idValue = row[idKey];
    if (map && typeof idValue === "string" && map.has(idValue)) {
      row[idKey] = map.get(idValue);
    }
  }
}

function applyRepairs(
  payload: ExportPayload,
  repairs: Array<{ collection: string; id: string; field: string }>,
): void {
  repairs.forEach((repair) => {
    const record = (payload[repair.collection] ?? []).find(
      (item) => (item as { id?: string }).id === repair.id,
    );
    if (record && typeof record === "object") {
      (record as Record<string, unknown>)[repair.field] = null;
    }
  });
}

function normalizeRestoredWorkspace(
  payload: ExportPayload,
  workspaceId: string,
  remap: boolean,
): void {
  Object.entries(payload).forEach(([collection, records]) => {
    records.forEach((record) => {
      if (!record || typeof record !== "object") return;
      const row = record as Record<string, unknown>;
      if (collection === "templates" && row.system === true) return;
      if (remap || !row.workspaceId) {
        row.workspaceId = workspaceId;
      }
      if (collection === "shareLinks" && !row.token) {
        row.token = `demo_share_restored_${String(row.id ?? "link")}`;
      }
    });
  });
}

function assertUniqueIds(db: ResearchDatabase): void {
  const issues: string[] = [];
  FULL_BACKUP_COLLECTIONS.forEach((collection) => {
    const value = (db as unknown as Record<string, unknown>)[collection];
    if (!Array.isArray(value)) {
      issues.push(`Collection "${collection}" is not an array after restore.`);
      return;
    }
    const seen = new Set<string>();
    value.forEach((record, index) => {
      const id = (record as { id?: unknown }).id;
      if (typeof id !== "string" || !id) {
        issues.push(`${collection}[${index}] is missing an id after restore.`);
        return;
      }
      if (seen.has(id)) issues.push(`${collection} contains duplicate id "${id}".`);
      seen.add(id);
    });
  });
  if (issues.length > 0) {
    throw new RestoreValidationError(
      "The restored database failed integrity verification.",
      issues,
    );
  }
}

export async function restoreBackup(
  text: string,
  strategy: "merge" | "clean",
  options: RestoreOptions = {},
): Promise<RestoreResult> {
  const { identity, actor } = await getCollaborationContext();
  assertPermissionFor(identity, "data:restore");
  return transport.mutate((db) => {
    const parsed = parseBackupText(text, db, strategy, options);
    const { envelope, warnings, repairs, remappedWorkspace } = parsed;
    const payload = structuredClone(envelope.payload) as ExportPayload;
    applyRepairs(payload, repairs);
    normalizeRestoredWorkspace(payload, db.workspace.id, remappedWorkspace);

    const collectionNames = collectionsFor(payload);
    let imported = 0;
    let skipped = 0;

    if (strategy === "clean") {
      collectionNames.forEach((key) => {
        const target = db as unknown as Record<string, unknown[]>;
        target[key] = structuredClone(payload[key]) as unknown[];
        imported += target[key].length;
      });
    } else {
      const maps = new Map<string, Map<string, string>>();
      const added = new Map<string, Array<Record<string, unknown>>>();
      collectionNames.forEach((key) => {
        const target = (db as unknown as Record<string, unknown[]>)[key] ?? [];
        const existingIds = new Set(
          target.map((item) => (item as { id?: string }).id).filter(Boolean) as string[],
        );
        const map = new Map<string, string>();
        const pending: Array<Record<string, unknown>> = [];
        (payload[key] ?? []).forEach((item) => {
          const record = structuredClone(item) as { id?: string; system?: boolean };
          if (key === "templates" && record.system && record.id && existingIds.has(record.id)) {
            skipped += 1;
            return;
          }
          if (record.id && existingIds.has(record.id)) {
            const newId = uid("merged");
            map.set(record.id, newId);
            record.id = newId;
          }
          if (record.id) existingIds.add(record.id);
          pending.push(record as Record<string, unknown>);
        });
        maps.set(key, map);
        added.set(key, pending);
        (db as unknown as Record<string, unknown[]>)[key] = [
          ...target,
          ...pending,
        ];
        imported += pending.length;
      });
      collectionNames.forEach((key) => {
        added.get(key)?.forEach((record) => remapRecordReferences(record, maps));
      });
    }

    assertUniqueIds(db);

    const now = new Date().toISOString();
    const manifest: BackupManifest = {
      ...envelope.manifest,
      id: uid("backup"),
      workspaceId: db.workspace.id,
      createdBy: actor.userId,
      createdAt: now,
      complete: false,
      format: envelope.manifest.format ?? BACKUP_FORMAT,
    };
    db.backupManifests.unshift(manifest);
    logActivity(db, {
      category: "integration",
      action:
        strategy === "clean"
          ? "restored a clean workspace backup"
          : "merged a workspace backup",
      target: envelope.manifest.fileName,
      detail: `${imported} records restored from schema v${envelope.schemaVersion}.`,
    });
    pushNotification(db, {
      kind: "system",
      title: strategy === "clean" ? "Backup restored" : "Backup merged",
      description: `${imported} records restored from ${envelope.manifest.fileName}.`,
      href: "/app/settings/data",
    });
    return {
      strategy,
      imported,
      skipped,
      collections: collectionNames,
      warnings,
      remappedWorkspace,
    };
  });
}

export async function readWorkspaceForExport() {
  return transport.read((db) => ({
    ...db,
    ...collectWorkspacePayload(db),
  }));
}

export type { BackupCollection };
