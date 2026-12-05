import { z } from "zod";
import type { ResearchDatabase } from "@/types";

/**
 * Phase 7.1 backup format.
 *
 * A full workspace backup is `kind: researchos.backup` with `scope: workspace`,
 * `complete: true`, and every persisted collection in the payload. Partial
 * JSON exports use `researchos.export` and never claim to be a full backup.
 */
export const BACKUP_KIND = "researchos.backup";
export const PARTIAL_EXPORT_KIND = "researchos.export";
export const BACKUP_FORMAT = "researchos.backup.v1";
export const BACKUP_SCHEMA_VERSION = 8;

export const FULL_BACKUP_COLLECTIONS = [
  "projects",
  "tasks",
  "milestones",
  "notebooks",
  "papers",
  "files",
  "folders",
  "experiments",
  "experimentRuns",
  "hypotheses",
  "evidence",
  "decisions",
  "snapshots",
  "versions",
  "graphNodes",
  "graphEdges",
  "citations",
  "comments",
  "reviews",
  "shares",
  "shareLinks",
  "shareInvitations",
  "activity",
  "researchLog",
  "notifications",
  "trash",
  "members",
  "memberInvitations",
  "templates",
  "integrations",
  "integrationSyncJobs",
  "integrationExternalRecords",
  "apiKeys",
  "webhooks",
  "webhookDeliveries",
  "importJobs",
  "exportJobs",
  "backupManifests",
] as const;

export type BackupCollection = (typeof FULL_BACKUP_COLLECTIONS)[number];

/** Collections intentionally omitted from a full workspace backup. */
export const EXCLUDED_COLLECTIONS = [
  "analytics", // derived dashboard series
  "user", // personal account profile, not workspace content
  "workspace", // represented safely in manifest.workspace
  "preferences", // per-browser preferences, not portable records
] as const;

/** Field names that must never be written into a backup payload. */
export const SENSITIVE_FIELD_NAMES = [
  "apiKey",
  "apiSecret",
  "clientSecret",
  "secret",
  "password",
  "accessToken",
  "refreshToken",
  "authToken",
  "bearerToken",
  "privateKey",
  "signingKey",
  "webhookSecret",
  "token",
  "authorization",
] as const;

const sensitive = new Set<string>(SENSITIVE_FIELD_NAMES);

export interface SanitizeResult {
  payload: Record<string, unknown[]>;
  excludedFields: Record<string, string[]>;
}

/**
 * Deep-copy a payload while removing credential-shaped fields. The excluded
 * field names are recorded in the manifest so restore can explain what is
 * missing and require re-authentication/configuration.
 */
export function sanitizePayload(
  payload: Record<string, unknown[]>,
): SanitizeResult {
  const excludedFields: Record<string, string[]> = {};

  const walk = (value: unknown, path: string): unknown => {
    if (Array.isArray(value)) return value.map((item) => walk(item, path));
    if (!value || typeof value !== "object") return value;
    const result: Record<string, unknown> = {};
    Object.entries(value as Record<string, unknown>).forEach(([key, entry]) => {
      if (sensitive.has(key)) {
        excludedFields[path] = [...(excludedFields[path] ?? []), key];
        return;
      }
      result[key] = walk(entry, path);
    });
    return result;
  };

  const sanitized: Record<string, unknown[]> = {};
  Object.entries(payload).forEach(([collection, records]) => {
    sanitized[collection] = records.map((record) =>
      walk(record, collection),
    ) as unknown[];
  });
  return { payload: sanitized, excludedFields };
}

const idRecord = z.object({ id: z.string().min(1) }).passthrough();
const optionalWorkspace = { workspaceId: z.string().min(1).optional() };

const recordSchemas: Partial<Record<string, z.ZodType<unknown>>> = {
  projects: idRecord.extend({
    title: z.string().min(1),
    status: z.enum(["active", "planning", "on-hold", "completed"]),
    ...optionalWorkspace,
  }),
  tasks: idRecord.extend({
    title: z.string().min(1),
    status: z.enum(["todo", "in-progress", "completed"]),
    priority: z.enum(["low", "medium", "high", "urgent"]),
    projectId: z.string().nullable().optional(),
    ...optionalWorkspace,
  }),
  milestones: idRecord.extend({
    projectId: z.string().min(1),
    title: z.string().min(1),
    status: z.enum(["upcoming", "in-progress", "completed", "at-risk"]).optional(),
    ...optionalWorkspace,
  }),
  notebooks: idRecord.extend({
    title: z.string().min(1),
    projectId: z.string().nullable().optional(),
    entries: z.array(z.unknown()),
    ...optionalWorkspace,
  }),
  papers: idRecord.extend({
    title: z.string().min(1),
    projectId: z.string().nullable().optional(),
    ...optionalWorkspace,
  }),
  files: idRecord.extend({
    name: z.string().min(1),
    projectId: z.string().nullable().optional(),
    folderId: z.string().nullable().optional(),
    ...optionalWorkspace,
  }),
  folders: idRecord.extend({
    name: z.string().min(1),
    parentId: z.string().nullable().optional(),
    projectId: z.string().nullable().optional(),
    ...optionalWorkspace,
  }),
  experiments: idRecord.extend({
    projectId: z.string().min(1),
    title: z.string().min(1),
    hypothesisId: z.string().nullable().optional(),
    status: z.enum(["draft", "queued", "running", "succeeded", "failed"]).optional(),
    ...optionalWorkspace,
  }),
  experimentRuns: idRecord.extend({
    experimentId: z.string().min(1),
    projectId: z.string().min(1),
    ...optionalWorkspace,
  }),
  hypotheses: idRecord.extend({
    projectId: z.string().min(1),
    statement: z.string().min(1),
    ...optionalWorkspace,
  }),
  evidence: idRecord.extend({
    hypothesisId: z.string().min(1),
    stance: z.enum(["supports", "contradicts", "neutral"]),
    ...optionalWorkspace,
  }),
  decisions: idRecord.extend({
    projectId: z.string().min(1),
    title: z.string().min(1),
    ...optionalWorkspace,
  }),
  snapshots: idRecord.extend({
    projectId: z.string().min(1),
    label: z.string().min(1),
    ...optionalWorkspace,
  }),
  versions: idRecord.extend({
    artifactType: z.enum(["notebook", "experiment", "project", "document"]),
    artifactId: z.string().min(1),
    versionNumber: z.number(),
    ...optionalWorkspace,
  }),
  comments: idRecord.extend({
    artifactType: z.enum([
      "notebook",
      "experiment",
      "decision",
      "project",
      "graph_node",
      "review",
    ]),
    artifactId: z.string().min(1),
    parentId: z.string().nullable().optional(),
    body: z.string(),
    ...optionalWorkspace,
  }),
  reviews: idRecord.extend({
    artifactType: z.enum(["notebook", "experiment", "decision", "project"]),
    artifactId: z.string().min(1),
    status: z.enum(["open", "in_review", "approved", "changes_requested"]),
    ...optionalWorkspace,
  }),
  shares: idRecord.extend({
    artifactType: z.enum(["project", "notebook", "experiment", "decision"]),
    artifactId: z.string().min(1),
    role: z.enum(["owner", "editor", "commenter", "viewer"]),
    ...optionalWorkspace,
  }),
  shareInvitations: idRecord.extend({
    artifactType: z.enum(["project", "notebook", "experiment", "decision"]),
    artifactId: z.string().min(1),
    status: z.enum(["pending", "cancelled", "accepted"]),
    ...optionalWorkspace,
  }),
  members: idRecord.extend({
    workspaceId: z.string().min(1),
    userId: z.string().min(1),
    role: z.enum(["owner", "editor", "commenter", "viewer"]),
  }),
  memberInvitations: idRecord.extend({
    workspaceId: z.string().min(1),
    email: z.string().min(1),
    role: z.enum(["owner", "editor", "commenter", "viewer"]),
    status: z.enum(["pending", "cancelled", "accepted"]),
  }),
  templates: idRecord.extend({
    kind: z.enum(["project", "notebook", "protocol", "experiment"]),
    name: z.string().min(1),
    system: z.boolean(),
    ...optionalWorkspace,
  }),
  graphNodes: idRecord.extend({
    type: z.enum([
      "project",
      "experiment",
      "run",
      "hypothesis",
      "paper",
      "notebook",
      "dataset",
      "decision",
    ]),
    label: z.string(),
    ...optionalWorkspace,
  }),
  graphEdges: idRecord.extend({
    from: z.string().min(1),
    to: z.string().min(1),
    ...optionalWorkspace,
  }),
  citations: idRecord.extend({
    from: z.string().min(1),
    to: z.string().min(1),
    ...optionalWorkspace,
  }),
  activity: idRecord.extend({
    action: z.string(),
    target: z.string(),
    ...optionalWorkspace,
  }),
  researchLog: idRecord.extend({
    workspaceId: z.string().min(1),
    actorId: z.string().min(1),
    occurredAt: z.string().min(1),
  }),
  notifications: idRecord.extend({
    kind: z.string().min(1),
    title: z.string().min(1),
    ...optionalWorkspace,
  }),
  trash: idRecord.extend({
    workspaceId: z.string().min(1),
    artifactType: z.enum([
      "project",
      "notebook",
      "experiment",
      "decision",
      "paper",
      "file",
      "task",
      "hypothesis",
    ]),
    artifactId: z.string().min(1),
  }),
  integrations: idRecord.extend({
    workspaceId: z.string().min(1),
    integrationId: z.string().min(1),
    status: z.enum(["connected", "error", "disconnected"]),
  }),
  apiKeys: idRecord.extend({
    workspaceId: z.string().min(1),
    name: z.string().min(1),
    prefix: z.string().min(1),
  }),
  webhooks: idRecord.extend({
    workspaceId: z.string().min(1),
    name: z.string().min(1),
    url: z.string().min(1),
    events: z.array(z.string()),
  }),
  webhookDeliveries: idRecord.extend({
    workspaceId: z.string().min(1),
    webhookId: z.string().min(1),
    eventType: z.string().min(1),
  }),
  importJobs: idRecord.extend({
    workspaceId: z.string().min(1),
    source: z.string().min(1),
    status: z.string().min(1),
  }),
  exportJobs: idRecord.extend({
    workspaceId: z.string().min(1),
    scope: z.string().min(1),
    format: z.enum(["json", "csv", "bibtex", "markdown"]),
  }),
  integrationSyncJobs: idRecord.extend({
    workspaceId: z.string().min(1),
    providerId: z.string().min(1),
    status: z.string().min(1),
  }),
  integrationExternalRecords: idRecord.extend({
    workspaceId: z.string().min(1),
    providerId: z.string().min(1),
    connectionId: z.string().min(1),
    syncJobId: z.string().min(1),
    externalId: z.string().min(1),
  }),
};

export function recordSchemaFor(collection: string): z.ZodType<unknown> {
  return recordSchemas[collection] ?? idRecord;
}

const manifestSchema = z
  .object({
    id: z.string().min(1),
    exportJobId: z.string(),
    workspaceId: z.string().min(1),
    schemaVersion: z.number().int().min(1),
    appVersion: z.string(),
    checksum: z.string().min(1),
    checksumAlgorithm: z.literal("SHA-256"),
    fileName: z.string(),
    includedCollections: z.array(z.string()),
    recordCounts: z.record(z.number().nonnegative()),
    bytes: z.number().nonnegative(),
    createdBy: z.string(),
    createdAt: z.string().min(1),
    scope: z.string().optional(),
    complete: z.boolean().optional(),
    format: z.string().optional(),
    workspace: z
      .object({
        id: z.string().min(1),
        name: z.string(),
        slug: z.string(),
      })
      .optional(),
    excludedCollections: z.array(z.string()).optional(),
    excludedFields: z.record(z.array(z.string())).optional(),
    collectionChecksums: z.record(z.string()).optional(),
  })
  .passthrough();

const envelopeSchema = z
  .object({
    kind: z.enum([BACKUP_KIND, PARTIAL_EXPORT_KIND]),
    schemaVersion: z.number().int().min(1),
    appVersion: z.string(),
    manifest: manifestSchema,
    payload: z.record(z.array(z.unknown())),
  })
  .passthrough();

export type BackupEnvelopeInput = z.infer<typeof envelopeSchema>;

export interface RecordValidationResult {
  errors: string[];
  warnings: string[];
}

export function validateBackupRecords(
  payload: Record<string, unknown[]>,
): RecordValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];
  Object.entries(payload).forEach(([collection, records]) => {
    if (!FULL_BACKUP_COLLECTIONS.includes(collection as BackupCollection)) {
      warnings.push(`Collection "${collection}" is not part of the supported backup format.`);
    }
    const schema = recordSchemaFor(collection);
    const seen = new Set<string>();
    records.forEach((record, index) => {
      const result = schema.safeParse(record);
      if (!result.success) {
        const issue = result.error.issues[0];
        const path = issue?.path.length ? issue.path.join(".") : "record";
        errors.push(
          `${collection}[${index}].${path}: ${issue?.message ?? "invalid record"}`,
        );
        return;
      }
      const id = (record as { id?: unknown }).id;
      if (typeof id !== "string" || !id) {
        errors.push(`${collection}[${index}]: missing record id`);
        return;
      }
      if (seen.has(id)) {
        errors.push(`${collection}: duplicate record id "${id}"`);
      }
      seen.add(id);
    });
  });
  return { errors, warnings };
}

const artifactCollectionFor = (
  artifactType: string,
): string | null => {
  switch (artifactType) {
    case "project":
      return "projects";
    case "notebook":
      return "notebooks";
    case "experiment":
      return "experiments";
    case "decision":
      return "decisions";
    case "review":
      return "reviews";
    case "graph_node":
      return "graphNodes";
    default:
      return null;
  }
};

export interface RelationshipValidationResult {
  errors: string[];
  warnings: string[];
  repairs: Array<{ collection: string; id: string; field: string }>;
}

/**
 * Validate foreign-key-like references between restored collections. Missing
 * optional references are repaired by unlinking with a warning. Missing
 * required references and any cross-workspace target are rejected.
 */
export function validateRestoreRelationships(
  payload: Record<string, unknown[]>,
  db: ResearchDatabase,
  strategy: "merge" | "clean",
): RelationshipValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];
  const repairs: Array<{ collection: string; id: string; field: string }> = [];

  const incomingIds = new Map<string, Set<string>>();
  Object.entries(payload).forEach(([collection, records]) => {
    incomingIds.set(
      collection,
      new Set(
        records
          .map((record) => (record as { id?: unknown }).id)
          .filter((id): id is string => typeof id === "string" && Boolean(id)),
      ),
    );
  });

  const existingIds = (collection: string): Set<string> => {
    const value = (db as unknown as Record<string, unknown>)[collection];
    if (!Array.isArray(value)) return new Set();
    return new Set(
      value
        .filter((record) => {
          const workspaceId = (record as { workspaceId?: string }).workspaceId;
          return !workspaceId || workspaceId === db.workspace.id;
        })
        .map((record) => (record as { id?: string }).id)
        .filter((id): id is string => Boolean(id)),
    );
  };

  const foreignEntries = (collection: string, id: string): unknown | undefined => {
    const value = (db as unknown as Record<string, unknown>)[collection];
    if (!Array.isArray(value)) return undefined;
    return value.find((record) => {
      const row = record as { id?: string; workspaceId?: string };
      return row.id === id && row.workspaceId && row.workspaceId !== db.workspace.id;
    });
  };

  const hasReference = (collection: string, id: string): boolean => {
    if (incomingIds.get(collection)?.has(id)) return true;
    if (strategy === "merge" && existingIds(collection).has(id)) return true;
    return false;
  };

  const requireRef = (
    collection: string,
    record: Record<string, unknown>,
    field: string,
    target: string,
  ) => {
    const value = record[field];
    if (typeof value !== "string" || !value) return;
    if (foreignEntries(target, value)) {
      errors.push(
        `${collection}.${String(record.id)}.${field}: references a record in another workspace`,
      );
      return;
    }
    if (!hasReference(target, value)) {
      errors.push(
        `${collection}.${String(record.id)}.${field}: missing referenced ${target} record "${value}"`,
      );
    }
  };

  const optionalRef = (
    collection: string,
    record: Record<string, unknown>,
    field: string,
    target: string,
  ) => {
    const value = record[field];
    if (typeof value !== "string" || !value) return;
    if (foreignEntries(target, value)) {
      errors.push(
        `${collection}.${String(record.id)}.${field}: references a record in another workspace`,
      );
      return;
    }
    if (!hasReference(target, value)) {
      warnings.push(
        `${collection}.${String(record.id)}.${field}: missing ${target} record "${value}"; the link will be cleared.`,
      );
      repairs.push({
        collection,
        id: String(record.id),
        field,
      });
    }
  };

  const each = (
    collection: string,
    visit: (record: Record<string, unknown>) => void,
  ) => {
    (payload[collection] ?? []).forEach((record) => {
      if (record && typeof record === "object") {
        visit(record as Record<string, unknown>);
      }
    });
  };

  each("tasks", (record) => optionalRef("tasks", record, "projectId", "projects"));
  each("milestones", (record) =>
    requireRef("milestones", record, "projectId", "projects"),
  );
  each("notebooks", (record) =>
    optionalRef("notebooks", record, "projectId", "projects"),
  );
  each("papers", (record) => optionalRef("papers", record, "projectId", "projects"));
  each("files", (record) => {
    optionalRef("files", record, "projectId", "projects");
    optionalRef("files", record, "folderId", "folders");
  });
  each("folders", (record) => {
    optionalRef("folders", record, "projectId", "projects");
    optionalRef("folders", record, "parentId", "folders");
  });
  each("experiments", (record) => {
    requireRef("experiments", record, "projectId", "projects");
    optionalRef("experiments", record, "hypothesisId", "hypotheses");
  });
  each("experimentRuns", (record) => {
    requireRef("experimentRuns", record, "experimentId", "experiments");
    requireRef("experimentRuns", record, "projectId", "projects");
  });
  each("hypotheses", (record) =>
    requireRef("hypotheses", record, "projectId", "projects"),
  );
  each("evidence", (record) =>
    requireRef("evidence", record, "hypothesisId", "hypotheses"),
  );
  each("decisions", (record) =>
    requireRef("decisions", record, "projectId", "projects"),
  );
  each("snapshots", (record) =>
    requireRef("snapshots", record, "projectId", "projects"),
  );
  each("versions", (record) => {
    const artifactType = String(record.artifactType ?? "");
    const target = artifactCollectionFor(artifactType);
    if (target) requireRef("versions", record, "artifactId", target);
  });
  each("comments", (record) => {
    const target = artifactCollectionFor(String(record.artifactType ?? ""));
    if (target) requireRef("comments", record, "artifactId", target);
    optionalRef("comments", record, "parentId", "comments");
  });
  each("reviews", (record) => {
    const target = artifactCollectionFor(String(record.artifactType ?? ""));
    if (target) requireRef("reviews", record, "artifactId", target);
    optionalRef("reviews", record, "projectId", "projects");
  });
  each("shares", (record) => {
    const target = artifactCollectionFor(String(record.artifactType ?? ""));
    if (target) requireRef("shares", record, "artifactId", target);
  });
  each("shareInvitations", (record) => {
    const target = artifactCollectionFor(String(record.artifactType ?? ""));
    if (target) requireRef("shareInvitations", record, "artifactId", target);
  });
  each("graphEdges", (record) => {
    optionalRef("graphEdges", record, "from", "graphNodes");
    optionalRef("graphEdges", record, "to", "graphNodes");
  });
  each("citations", (record) => {
    optionalRef("citations", record, "from", "papers");
    optionalRef("citations", record, "to", "papers");
  });
  each("webhookDeliveries", (record) =>
    optionalRef("webhookDeliveries", record, "webhookId", "webhooks"),
  );
  each("integrationExternalRecords", (record) => {
    optionalRef("integrationExternalRecords", record, "connectionId", "integrations");
    optionalRef("integrationExternalRecords", record, "syncJobId", "integrationSyncJobs");
  });

  return { errors, warnings, repairs };
}

/** Validate manifest accuracy and integrity checksums. */
export function validateManifest(
  envelope: {
    kind?: string;
    manifest: {
      checksum: string;
      includedCollections: string[];
      recordCounts: Record<string, number | undefined>;
      collectionChecksums?: Record<string, string>;
      complete?: boolean;
      scope?: string;
    };
    payload: Record<string, unknown[]>;
  },
  recomputedChecksum: string,
  collectionChecksums: (collection: string) => string,
): RecordValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];
  const { manifest, payload } = envelope;

  if (manifest.checksum !== recomputedChecksum) {
    errors.push(
      "Backup checksum does not match. The file may be incomplete or was modified.",
    );
  }

  const payloadKeys = Object.keys(payload);
  manifest.includedCollections.forEach((collection) => {
    if (!(collection in payload)) {
      errors.push(
        `Backup manifest lists "${collection}" but the payload does not contain it.`,
      );
    }
  });
  payloadKeys.forEach((collection) => {
    if (!manifest.includedCollections.includes(collection)) {
      errors.push(
        `Backup payload contains "${collection}" but the manifest does not list it.`,
      );
    }
    const count = manifest.recordCounts[collection];
    if (typeof count === "number" && count !== payload[collection].length) {
      errors.push(
        `Backup manifest count for "${collection}" is ${count}, but the payload contains ${payload[collection].length}.`,
      );
    }
  });

  if (manifest.collectionChecksums) {
    Object.entries(manifest.collectionChecksums).forEach(([collection, checksum]) => {
      if (!(collection in payload)) {
        errors.push(`Checksum listed for missing collection "${collection}".`);
        return;
      }
      if (checksum !== collectionChecksums(collection)) {
        errors.push(`Checksum for collection "${collection}" does not match.`);
      }
    });
  }

  const complete = manifest.complete ?? envelope.kind === BACKUP_KIND;
  if (complete) {
    FULL_BACKUP_COLLECTIONS.forEach((collection) => {
      if (!Array.isArray(payload[collection])) {
        errors.push(
          `This is marked as a complete backup but is missing the "${collection}" collection.`,
        );
      }
    });
    if (manifest.scope && manifest.scope !== "workspace") {
      errors.push("A complete backup must use the workspace scope.");
    }
  } else if (envelope.kind === BACKUP_KIND) {
    warnings.push(
      "This backup predates complete-coverage tracking; missing collections will be left unchanged.",
    );
  }

  return { errors, warnings };
}

export function parseBackupEnvelope(parsed: unknown): BackupEnvelopeInput {
  const result = envelopeSchema.safeParse(parsed);
  if (!result.success) {
    const issue = result.error.issues[0];
    const path = issue?.path.length ? issue.path.join(".") : "backup";
    throw new Error(`${path}: ${issue?.message ?? "invalid backup envelope"}`);
  }
  return result.data;
}

export function envelopeSchemaForTests() {
  return envelopeSchema;
}
