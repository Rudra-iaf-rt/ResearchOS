import {
  createSeedCitations,
  createSeedDatabase,
  createSeedGraphEdges,
  createSeedGraphNodes,
  createSeedResearchLog,
  createSeedReviewNotifications,
  createSeedSubtasks,
  createSeedTaskMilestoneAssignments,
} from "./seed";
import {
  createSeedDecisions,
  createSeedEvidence,
  createSeedExperiments,
  createSeedHypotheses,
  createSeedRuns,
  createSeedSnapshots,
  createSeedVersions,
} from "./reasoning-seed";
import { createSeedCollaboration } from "./collaboration-seed";
import { createSeedTemplates } from "./template-seed";
import { buildPersonDirectory } from "./directory";
import {
  DatabaseValidationError,
  MigrationError,
  PersistenceError,
  SerializationError,
  StorageQuotaError,
  StorageUnavailableError,
} from "@/lib/errors";
import type { ResearchDatabase } from "@/types";

const STORAGE_KEY = "researchos.demo.db.v1";
const CURRENT_VERSION = 8;

/**
 * Collections that carry workspace ownership. Phase 7.1 migration v8 backfills
 * `workspaceId` (and audit actor where meaningful) for every one of these.
 * System templates remain global and are deliberately excluded from the
 * workspace stamp, while user-created templates are workspace-owned.
 */
const WORKSPACE_OWNED_COLLECTIONS = [
  "projects",
  "tasks",
  "milestones",
  "notebooks",
  "papers",
  "files",
  "folders",
  "activity",
  "researchLog",
  "notifications",
  "graphNodes",
  "graphEdges",
  "citations",
  "experiments",
  "experimentRuns",
  "hypotheses",
  "evidence",
  "decisions",
  "snapshots",
  "versions",
  "shares",
  "shareLinks",
  "shareInvitations",
  "reviews",
  "comments",
  "integrations",
  "apiKeys",
  "webhooks",
  "importJobs",
  "trash",
  "members",
  "memberInvitations",
  "templates",
  "integrationSyncJobs",
  "integrationExternalRecords",
  "exportJobs",
  "backupManifests",
  "webhookDeliveries",
] as const;

const REQUIRED_COLLECTIONS = [
  "projects",
  "tasks",
  "milestones",
  "notebooks",
  "papers",
  "files",
  "folders",
  "activity",
  "researchLog",
  "notifications",
  "analytics",
  "graphNodes",
  "graphEdges",
  "citations",
  "experiments",
  "experimentRuns",
  "hypotheses",
  "evidence",
  "decisions",
  "snapshots",
  "versions",
  "shares",
  "shareLinks",
  "shareInvitations",
  "reviews",
  "comments",
  "integrations",
  "apiKeys",
  "webhooks",
  "importJobs",
  "trash",
  "members",
  "memberInvitations",
  "templates",
  "integrationSyncJobs",
  "integrationExternalRecords",
  "exportJobs",
  "backupManifests",
  "webhookDeliveries",
] as const;

function hasStorage() {
  return typeof window !== "undefined" && Boolean(window.localStorage);
}

function isQuotaError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const name = (error as { name?: string }).name;
  const code = (error as { code?: number }).code;
  return (
    name === "QuotaExceededError" ||
    name === "NS_ERROR_DOM_QUOTA_REACHED" ||
    code === 22 ||
    code === 1014
  );
}

function ownerIdFor(record: Record<string, unknown>, fallback: string): string {
  const candidates = [
    record.createdBy,
    (record.owner as { id?: unknown } | undefined)?.id,
    (record.author as { id?: unknown } | undefined)?.id,
    (record.uploadedBy as { id?: unknown } | undefined)?.id,
    (record.requester as { id?: unknown } | undefined)?.id,
    (record.deletedBy as { id?: unknown } | undefined)?.id,
    (record.reviewer as { id?: unknown } | undefined)?.id,
  ];
  const found = candidates.find(
    (value): value is string => typeof value === "string" && value.length > 0,
  );
  return found ?? fallback;
}

/**
 * Deterministic, idempotent ownership backfill. It only fills fields that are
 * missing so re-running migration never rewrites existing provenance.
 */
function backfillOwnership(db: ResearchDatabase): void {
  const workspaceId = db.workspace?.id;
  if (!workspaceId) {
    throw new MigrationError(
      "Workspace metadata is missing, so ownership metadata cannot be backfilled.",
    );
  }
  const fallbackUserId = db.user?.id ?? "user_unknown";
  const target = db as unknown as Record<string, unknown>;

  WORKSPACE_OWNED_COLLECTIONS.forEach((key) => {
    const value = target[key];
    if (!Array.isArray(value)) return;
    target[key] = value.map((entry) => {
      if (!entry || typeof entry !== "object") return entry;
      const record = entry as Record<string, unknown>;
      const next: Record<string, unknown> = { ...record };
      const isSystemTemplate = key === "templates" && record.system === true;
      if (!isSystemTemplate && !next.workspaceId) {
        next.workspaceId = workspaceId;
      }
      if (!isSystemTemplate) {
        if (!next.createdBy) next.createdBy = ownerIdFor(record, fallbackUserId);
        if (!next.updatedBy) next.updatedBy = next.createdBy;
      }
      return next;
    });
  });
}

/**
 * Upgrade a previously stored database in place. Existing projects, notes and
 * files are preserved; Phase 1–6 collections are added as needed, and the v8
 * step adds deterministic workspace/audit metadata without changing IDs.
 */
export function upgradeDatabase(db: ResearchDatabase): ResearchDatabase {
  if (db.version === 1) {
    if (!Array.isArray(db.researchLog)) {
      db.researchLog = createSeedResearchLog();
    }
    if (!db.notifications?.some((notification) => notification.kind === "review")) {
      db.notifications = [...(db.notifications ?? []), ...createSeedReviewNotifications()];
    }
    db.version = 2;
  }

  if (db.version === 2) {
    if (!Array.isArray(db.graphNodes)) db.graphNodes = createSeedGraphNodes();
    if (!Array.isArray(db.graphEdges)) db.graphEdges = createSeedGraphEdges();
    if (!Array.isArray(db.citations)) db.citations = createSeedCitations();

    // Existing tasks keep their content; only the tree relationships are added.
    const assignments = createSeedTaskMilestoneAssignments();
    db.tasks = (db.tasks ?? []).map((task) => ({
      ...task,
      milestoneId: task.milestoneId ?? assignments[task.id] ?? null,
      parentTaskId: task.parentTaskId ?? null,
    }));
    createSeedSubtasks().forEach((subtask) => {
      if (!db.tasks.some((task) => task.id === subtask.id)) db.tasks.push(subtask);
    });

    db.folders = (db.folders ?? []).map((folder) => ({
      ...folder,
      projectId:
        folder.projectId ?? (folder.id === "folder_eeg_raw" ? "proj_cortical" : null),
    }));

    db.version = 3;
  }

  if (db.version === 3) {
    if (!Array.isArray(db.experiments)) db.experiments = createSeedExperiments();
    if (!Array.isArray(db.experimentRuns)) db.experimentRuns = createSeedRuns();
    if (!Array.isArray(db.hypotheses)) db.hypotheses = createSeedHypotheses();
    if (!Array.isArray(db.evidence)) db.evidence = createSeedEvidence();
    if (!Array.isArray(db.decisions)) db.decisions = createSeedDecisions();
    if (!Array.isArray(db.snapshots)) db.snapshots = createSeedSnapshots();
    if (!Array.isArray(db.versions)) {
      db.versions = createSeedVersions({
        notebooks: db.notebooks ?? [],
        experiments: db.experiments,
        projects: db.projects ?? [],
      });
    }

    db.version = 4;
  }

  if (db.version === 4) {
    const collaboration = createSeedCollaboration({
      user: db.user,
      workspaceId: db.workspace.id,
      people: [...buildPersonDirectory(db).values()],
      notebooks: db.notebooks ?? [],
      experiments: db.experiments ?? [],
      decisions: db.decisions ?? [],
    });
    if (!Array.isArray(db.shares)) db.shares = collaboration.shares;
    if (!Array.isArray(db.shareLinks)) db.shareLinks = collaboration.shareLinks;
    if (!Array.isArray(db.shareInvitations)) {
      db.shareInvitations = collaboration.shareInvitations;
    }
    if (!Array.isArray(db.reviews)) db.reviews = collaboration.reviews;
    if (!Array.isArray(db.comments)) db.comments = collaboration.comments;
    if (!Array.isArray(db.integrations)) db.integrations = collaboration.integrations;
    if (!Array.isArray(db.apiKeys)) db.apiKeys = collaboration.apiKeys;
    if (!Array.isArray(db.webhooks)) db.webhooks = collaboration.webhooks;
    if (!Array.isArray(db.importJobs)) db.importJobs = collaboration.importJobs;
    if (!Array.isArray(db.trash)) db.trash = collaboration.trash;
    if (!Array.isArray(db.members)) db.members = collaboration.members;
    if (!Array.isArray(db.memberInvitations)) {
      db.memberInvitations = collaboration.memberInvitations;
    }

    db.version = 5;
  }

  if (db.version === 5) {
    if (!Array.isArray(db.templates)) db.templates = createSeedTemplates();
    db.preferences = {
      ...db.preferences,
      gettingStartedDismissedAt: db.preferences?.gettingStartedDismissedAt ?? null,
    };

    db.version = 6;
  }

  if (db.version === 6) {
    if (!Array.isArray(db.integrationSyncJobs)) db.integrationSyncJobs = [];
    if (!Array.isArray(db.integrationExternalRecords)) {
      db.integrationExternalRecords = [];
    }
    if (!Array.isArray(db.exportJobs)) db.exportJobs = [];
    if (!Array.isArray(db.backupManifests)) db.backupManifests = [];
    if (!Array.isArray(db.webhookDeliveries)) db.webhookDeliveries = [];

    // Phase 6 adds safe lifecycle fields to existing demo API keys. Tokens are
    // never stored, so there is nothing secret to migrate.
    db.apiKeys = (db.apiKeys ?? []).map((key) => ({
      ...key,
      expiresAt: key.expiresAt ?? null,
      lastUsedAt: key.lastUsedAt ?? null,
      usageCount: key.usageCount ?? 0,
    }));

    db.version = 7;
  }

  if (db.version === 7) {
    backfillOwnership(db);
    db.version = 8;
  }

  // Idempotent repair for a database already stamped v8 (or written by a
  // partial upgrade) that is still missing tenant metadata.
  if (db.version === 8) {
    backfillOwnership(db);
  }

  return db;
}

function validateDatabaseShape(db: ResearchDatabase): void {
  if (!db || typeof db !== "object") {
    throw new DatabaseValidationError(
      "The workspace could not be validated before it was saved.",
    );
  }
  if (typeof db.version !== "number" || !Number.isFinite(db.version)) {
    throw new DatabaseValidationError("The workspace schema version is missing.");
  }
  if (!db.workspace?.id || !db.user?.id) {
    throw new DatabaseValidationError(
      "The workspace or user identity is missing from the database.",
    );
  }
  const target = db as unknown as Record<string, unknown>;
  const missing = REQUIRED_COLLECTIONS.filter((key) => !Array.isArray(target[key]));
  if (missing.length > 0) {
    throw new DatabaseValidationError(
      `The workspace database is missing required collections: ${missing.join(", ")}.`,
    );
  }
}

function serializeDatabase(db: ResearchDatabase): string {
  try {
    return JSON.stringify(db);
  } catch (error) {
    throw new SerializationError(
      "The workspace could not be serialized for storage. No changes were saved.",
      { cause: error },
    );
  }
}

/**
 * Persist a database and report every failure. localStorage writes are atomic,
 * so a thrown error leaves the previous value intact. A read-back check catches
 * browsers that silently drop writes.
 */
function writeDatabase(db: ResearchDatabase, key = STORAGE_KEY): void {
  if (!hasStorage()) {
    throw new StorageUnavailableError(
      "Browser storage is unavailable, so changes cannot be saved.",
    );
  }
  validateDatabaseShape(db);
  const serialized = serializeDatabase(db);
  try {
    window.localStorage.setItem(key, serialized);
  } catch (error) {
    if (isQuotaError(error)) {
      throw new StorageQuotaError(
        "Browser storage is full. Your latest change was not saved; the previous data is unchanged.",
        { cause: error },
      );
    }
    throw new StorageUnavailableError(
      "Browser storage rejected the write. Your latest change was not saved.",
      { cause: error },
    );
  }
  try {
    if (window.localStorage.getItem(key) !== serialized) {
      throw new PersistenceError(
        "The write could not be verified. Your latest change was not saved.",
      );
    }
  } catch (error) {
    if (error instanceof PersistenceError) throw error;
    throw new PersistenceError(
      "The write could not be verified. Your latest change was not saved.",
      { cause: error },
    );
  }
}

function readDatabase(key: string, initialize: () => ResearchDatabase): ResearchDatabase {
  if (!hasStorage()) return initialize();

  let raw: string | null;
  try {
    raw = window.localStorage.getItem(key);
  } catch (error) {
    throw new StorageUnavailableError(
      "Browser storage could not be read. Changes cannot be loaded or saved.",
      { cause: error },
    );
  }

  if (!raw) {
    const seeded = initialize();
    writeDatabase(seeded, key);
    return seeded;
  }

  let parsed: ResearchDatabase;
  try {
    parsed = JSON.parse(raw) as ResearchDatabase;
  } catch (error) {
    if (key !== STORAGE_KEY) {
      throw new PersistenceError("The workspace mirror could not be decoded.", { cause: error });
    }
    // Never overwrite unreadable stored data. Return an in-memory seed and let
    // the user explicitly reset from Settings if they choose to.
    return initialize();
  }

  if (!parsed || typeof parsed.version !== "number" || parsed.version > CURRENT_VERSION) {
    if (key !== STORAGE_KEY) {
      throw new PersistenceError("The workspace mirror uses an unsupported schema.");
    }
    // A newer schema must not be downgraded or replaced.
    return initialize();
  }

  const previousVersion = parsed.version;
  const upgraded = upgradeDatabase(parsed);
  if (upgraded.version !== previousVersion) {
    try {
      writeDatabase(upgraded, key);
    } catch (error) {
      throw new MigrationError(
        "The workspace migration could not be saved. Your previous database was left untouched.",
        { cause: error },
      );
    }
  }
  return upgraded;
}

export function loadDatabase(): ResearchDatabase {
  return readDatabase(STORAGE_KEY, () => upgradeDatabase(createSeedDatabase()));
}

export function createWorkspaceMirror(scope: string, workspaceId: string) {
  const key = `researchos.cutover.mirror.v1:${scope}`;

  function initialize(): ResearchDatabase {
    const database = upgradeDatabase(createSeedDatabase());
    for (const collection of REQUIRED_COLLECTIONS) {
      if (collection !== "templates") database[collection].length = 0;
    }
    database.templates = database.templates.filter((template) => template.system);
    database.workspace = {
      ...database.workspace,
      id: workspaceId,
      name: "Research workspace",
      slug: workspaceId,
      description: "",
    };
    return database;
  }

  return {
    read() {
      const database = readDatabase(key, initialize);
      if (database.workspace.id !== workspaceId) {
        throw new PersistenceError("The browser mirror belongs to a different workspace.");
      }
      return database;
    },
    write(database: ResearchDatabase) {
      if (database.workspace.id !== workspaceId) {
        throw new PersistenceError("Cannot save a mirror for a different workspace.");
      }
      writeDatabase(database, key);
    },
  };
}

/** Persist a database. Throws a structured error when the write fails. */
export function saveDatabase(db: ResearchDatabase): void {
  writeDatabase(db);
}

export function resetDatabase(): ResearchDatabase {
  const seeded = upgradeDatabase(createSeedDatabase());
  writeDatabase(seeded);
  return seeded;
}

export const DEMO_DB_KEY = STORAGE_KEY;
export const DEMO_DB_VERSION = CURRENT_VERSION;
