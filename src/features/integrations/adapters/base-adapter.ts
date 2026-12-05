import type {
  ExternalRecordKind,
  IntegrationId,
  IntegrationSyncKind,
  ProviderStatus,
} from "@/types";
import type {
  AdapterContext,
  SyncPreview,
  SyncPreviewItem,
  ValidationIssue,
  ValidationResult,
} from "../types";

export interface DemoRawItem {
  externalId: string;
  title: string;
  kind: ExternalRecordKind;
  metadata: Record<string, string | number | boolean | null>;
  sourceUrl?: string;
  collection?: string;
  doi?: string;
}

export function isValidHttpUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:";
  } catch {
    return false;
  }
}

export function normalizeTitle(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, "");
}

export function normalizeDoi(value: string): string {
  return value
    .trim()
    .replace(/^https?:\/\/(dx\.)?doi\.org\//i, "")
    .replace(/^doi:\s*/i, "")
    .trim()
    .toLowerCase();
}

export function requiredConfig(
  config: Record<string, string>,
  fields: Array<{ key: string; label: string; required?: boolean; secret?: boolean }>,
): ValidationResult {
  const issues: ValidationIssue[] = [];
  fields.forEach((field) => {
    if (!field.required) return;
    const value = (config[field.key] ?? "").trim();
    if (!value) {
      issues.push({ field: field.key, message: `${field.label} is required.` });
    }
  });
  return { ok: issues.length === 0, issues };
}

export function duplicateFor(
  item: DemoRawItem,
  context: AdapterContext,
): boolean {
  if (
    context.existingPaperExternalIds
      .map((value) => value.trim())
      .includes(item.externalId)
  ) {
    return true;
  }
  if (item.doi) {
    const doi = normalizeDoi(item.doi);
    if (context.existingPaperDois.map(normalizeDoi).includes(doi)) return true;
  }
  const title = normalizeTitle(item.title);
  return context.existingPaperTitles.map(normalizeTitle).includes(title);
}

export function buildPreview(input: {
  providerId: IntegrationId;
  kind: IntegrationSyncKind;
  label: string;
  collections?: string[];
  library?: { name: string; itemCount: number; collectionCount: number };
  raw: DemoRawItem[];
  context: AdapterContext;
  warnings?: string[];
  /** ORCID/profile style records are never considered duplicate papers. */
  checkDuplicates?: boolean;
}): SyncPreview {
  const items: SyncPreviewItem[] = input.raw.map((item) => {
    const duplicate =
      input.checkDuplicates === false ? false : duplicateFor(item, input.context);
    return {
      externalId: item.externalId,
      title: item.title,
      kind: item.kind,
      metadata: item.metadata,
      sourceUrl: item.sourceUrl,
      collection: item.collection,
      duplicate,
      action: duplicate ? "skip" : "create",
    };
  });
  const warnings = [...(input.warnings ?? [])];
  if (items.some((item) => item.duplicate)) {
    warnings.push(
      "Some records already exist in the library. They are skipped by default and are never overwritten silently.",
    );
  }
  return {
    providerId: input.providerId,
    kind: input.kind,
    simulated: true,
    label: input.label,
    collections: input.collections ?? [],
    library: input.library,
    items,
    warnings,
  };
}

export const simulatedSyncNotice =
  "Simulated preview from bundled demo data. No provider API or account was contacted.";

export function statusSupports(status: ProviderStatus): ProviderStatus {
  return status;
}
