import type {
  ImportJob,
  ImportMappedRecord,
  ImportRecord,
  ImportSource,
  ImportSummary,
  Paper,
} from "@/types";
import { uid } from "@/lib/format";
import {
  logActivity,
  mutateDb,
  pushNotification,
  readDb,
  wait,
} from "@/services/mock/client";
import {
  assertPermissionFor,
  getCollaborationContext,
} from "@/features/collaboration/access";
import {
  normalizeDoi,
  validateMappedRecords,
  type ParsedSourceRecord,
  type ValidatedRecord,
  type ValidationResult,
} from "./lib/mapping";

export { parseBibTeX } from "./lib/parsers";
export { parseCSV } from "./lib/parsers";
export type { ParsedSourceRecord } from "./lib/mapping";
export {
  defaultMapping,
  demoZoteroRecords,
  detectColumns,
  importTargetFields,
} from "./lib/mapping";

export interface ValidateImportInput {
  records: ParsedSourceRecord[];
  mapping: Record<string, string>;
  projectId: string | null;
}

export interface CreateImportJobInput {
  source: ImportSource;
  fileName: string;
  mapping: Record<string, string>;
  records: ImportRecord[];
}

export interface ExecuteImportOptions {
  overwriteDuplicates?: boolean;
  onProgress?: (processed: number, total: number) => void;
}

const cancelledJobs = new Set<string>();

function emptySummary(total = 0): ImportSummary {
  return {
    total,
    valid: 0,
    invalid: 0,
    duplicates: 0,
    imported: 0,
    skipped: 0,
    failed: 0,
  };
}

export function toImportRecords(records: ValidatedRecord[]): ImportRecord[] {
  return records.map((record) => ({
    id: uid("import_record"),
    sourceIndex: record.sourceIndex,
    values: record.values,
    mapped: record.mapped,
    status: record.status,
    messages: record.messages,
  }));
}

function summarize(records: ImportRecord[]): ImportSummary {
  const summary = emptySummary(records.length);
  records.forEach((record) => {
    if (record.status === "valid") summary.valid += 1;
    if (record.status === "invalid") summary.invalid += 1;
    if (record.status === "duplicate") summary.duplicates += 1;
    if (record.status === "imported") summary.imported += 1;
    if (record.status === "skipped") summary.skipped += 1;
    if (record.status === "failed") summary.failed += 1;
  });
  return summary;
}

function titleKey(title: string): string {
  return title.toLowerCase().replace(/[^a-z0-9]+/g, "");
}

function findExistingPaper(db: { papers: Paper[] }, mapped: ImportMappedRecord) {
  if (mapped.doi) {
    const doi = normalizeDoi(mapped.doi).toLowerCase();
    const byDoi = db.papers.find(
      (paper) => paper.doi && normalizeDoi(paper.doi).toLowerCase() === doi,
    );
    if (byDoi) return byDoi;
  }
  const key = titleKey(mapped.title);
  return db.papers.find((paper) => titleKey(paper.title) === key);
}

function paperFromMapped(
  mapped: ImportMappedRecord,
  source: ImportSource,
  fileName: string,
  jobId: string,
  projectId: string | null,
): Paper {
  return {
    id: uid("paper"),
    title: mapped.title,
    authors: mapped.authors,
    year: mapped.year ?? new Date().getFullYear(),
    journal: mapped.journal,
    doi: mapped.doi,
    abstract: mapped.abstract,
    tags: mapped.tags,
    projectId,
    readStatus: "unread",
    favorite: false,
    citations: 0,
    addedAt: new Date().toISOString(),
    notes: mapped.notes || undefined,
    provenance: {
      source,
      sourceFile: fileName,
      importedAt: new Date().toISOString(),
      importJobId: jobId,
    },
  };
}

export const importApi = {
  validateImport: async (input: ValidateImportInput): Promise<ValidationResult> => {
    const papers = await readDb((db) => db.papers);
    return validateMappedRecords(
      input.records,
      input.mapping,
      input.projectId,
      papers,
    );
  },

  createImportJob: async (input: CreateImportJobInput): Promise<ImportJob> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    if (input.records.length === 0) {
      throw new Error("No records are ready to import");
    }
    return mutateDb((db) => {
      const job: ImportJob = {
        id: uid("import"),
        workspaceId: db.workspace.id,
        source: input.source,
        fileName: input.fileName,
        status: "ready",
        mapping: { ...input.mapping },
        records: structuredClone(input.records),
        summary: summarize(input.records),
        createdBy: actor.userId,
        createdAt: new Date().toISOString(),
        completedAt: null,
        overwriteDuplicates: false,
      };
      db.importJobs.unshift(job);
      return job;
    });
  },

  getImportJob: (id: string): Promise<ImportJob> =>
    readDb((db) => {
      const job = db.importJobs.find((item) => item.id === id);
      if (!job) throw new Error("Import job not found");
      return job;
    }),

  listImportHistory: (): Promise<ImportJob[]> =>
    readDb((db) =>
      db.importJobs
        .filter((job) => job.workspaceId === db.workspace.id)
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  executeImport: async (
    jobId: string,
    options: ExecuteImportOptions = {},
  ): Promise<ImportSummary> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    cancelledJobs.delete(jobId);
    const initial = await readDb((db) => {
      const job = db.importJobs.find((item) => item.id === jobId);
      if (!job) throw new Error("Import job not found");
      return job;
    });
    if (initial.status === "completed") return initial.summary;
    if (initial.status === "cancelled") return initial.summary;

    await mutateDb((db) => {
      const job = db.importJobs.find((item) => item.id === jobId);
      if (!job) throw new Error("Import job not found");
      job.status = "importing";
      job.overwriteDuplicates = Boolean(options.overwriteDuplicates);
      job.records = job.records.map((record) =>
        record.status === "imported" || record.status === "skipped"
          ? record
          : { ...record, status: record.status === "failed" ? "failed" : record.status },
      );
      return job;
    });

    const total = initial.records.length;
    let processed = 0;

    for (const record of initial.records) {
      if (cancelledJobs.has(jobId)) break;
      processed += 1;
      options.onProgress?.(processed, total);
      await wait(15);
      await mutateDb((db) => {
        const job = db.importJobs.find((item) => item.id === jobId);
        if (!job) throw new Error("Import job not found");
        const current = job.records.find((item) => item.id === record.id);
        if (!current) return;
        if (current.status === "imported" || current.status === "skipped") return;
        if (current.status === "invalid") {
          current.status = "skipped";
          current.messages = [...current.messages, "Skipped during import."];
          return;
        }
        const projectId =
          current.mapped.projectId &&
          db.projects.some((project) => project.id === current.mapped.projectId)
            ? current.mapped.projectId
            : null;
        if (current.status === "duplicate") {
          if (!options.overwriteDuplicates) {
            current.status = "skipped";
            current.messages = [
              ...current.messages,
              "Duplicate skipped. No existing paper was changed.",
            ];
            return;
          }
          const existing = findExistingPaper(db, current.mapped);
          if (!existing) {
            current.status = "failed";
            current.messages = [
              ...current.messages,
              "The duplicate could not be matched for overwrite.",
            ];
            return;
          }
          existing.title = current.mapped.title || existing.title;
          existing.authors = current.mapped.authors;
          existing.year = current.mapped.year ?? existing.year;
          existing.journal = current.mapped.journal || existing.journal;
          existing.doi = current.mapped.doi || existing.doi;
          existing.abstract = current.mapped.abstract || existing.abstract;
          existing.tags = current.mapped.tags;
          existing.projectId = projectId;
          existing.notes = current.mapped.notes || existing.notes;
          existing.provenance = {
            source: job.source,
            sourceFile: job.fileName,
            importedAt: new Date().toISOString(),
            importJobId: job.id,
          };
          current.status = "imported";
          current.messages = [...current.messages, "Existing paper overwritten after confirmation."];
          return;
        }
        if (current.status === "valid") {
          db.papers.unshift(
            paperFromMapped(
              current.mapped,
              job.source,
              job.fileName,
              job.id,
              projectId,
            ),
          );
          current.status = "imported";
          return;
        }
        current.status = "skipped";
      });
    }

    const cancelled = cancelledJobs.has(jobId);
    const summary = await mutateDb((db) => {
      const job = db.importJobs.find((item) => item.id === jobId);
      if (!job) throw new Error("Import job not found");
      job.records.forEach((record) => {
        if (
          record.status === "valid" ||
          record.status === "duplicate" ||
          record.status === "invalid"
        ) {
          record.status = "skipped";
          if (!record.messages.some((message) => message.includes("Skipped"))) {
            record.messages = [...record.messages, "Skipped during import."];
          }
        }
      });
      job.summary = summarize(job.records);
      job.status = cancelled ? "cancelled" : "completed";
      job.completedAt = new Date().toISOString();
      logActivity(db, {
        category: "import",
        action: cancelled ? "cancelled an import" : "completed an import",
        target: job.fileName,
        detail: `${job.summary.imported} imported · ${job.summary.skipped} skipped · ${job.summary.failed} failed`,
      });
      pushNotification(db, {
        kind: "import",
        title: cancelled ? "Import cancelled" : "Import completed",
        description: `${job.fileName}: ${job.summary.imported} imported, ${job.summary.skipped} skipped, ${job.summary.failed} failed.`,
        href: "/app/library",
      });
      return job.summary;
    });
    cancelledJobs.delete(jobId);
    return summary;
  },

  cancelImport: async (jobId: string): Promise<ImportJob> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    cancelledJobs.add(jobId);
    return mutateDb((db) => {
      const job = db.importJobs.find((item) => item.id === jobId);
      if (!job) throw new Error("Import job not found");
      if (job.status === "completed") return job;
      job.status = "cancelled";
      job.completedAt = new Date().toISOString();
      job.summary = summarize(job.records);
      return job;
    });
  },

  /** Exposed for tests: no record is overwritten unless explicitly confirmed. */
  emptySummary,
};
