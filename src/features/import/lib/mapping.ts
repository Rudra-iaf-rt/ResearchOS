import type { ImportMappedRecord, Paper } from "@/types";

export interface ParsedSourceRecord {
  sourceIndex: number;
  values: Record<string, string>;
}

export interface ParseResult {
  records: ParsedSourceRecord[];
  errors: string[];
  columns: string[];
}

export const importTargetFields = [
  { key: "title", label: "Paper title", required: true },
  { key: "authors", label: "Authors", required: false },
  { key: "year", label: "Publication year", required: false },
  { key: "journal", label: "Journal / venue", required: false },
  { key: "doi", label: "DOI", required: false },
  { key: "abstract", label: "Abstract", required: false },
  { key: "tags", label: "Tags", required: false },
  { key: "notes", label: "Notes", required: false },
  { key: "url", label: "URL / link", required: false },
  { key: "citation", label: "Citation text", required: false },
  { key: "externalId", label: "External provider ID", required: false },
] as const;

export type ImportTargetField = (typeof importTargetFields)[number]["key"];

const fieldAliases: Record<ImportTargetField, string[]> = {
  title: ["title", "name", "paper title", "article title"],
  authors: ["author", "authors", "creator", "creators", "contributors"],
  year: ["year", "publication year", "date", "published"],
  journal: ["journal", "venue", "publication", "publisher", "journaltitle"],
  doi: ["doi", "identifier", "digital object identifier"],
  abstract: ["abstract", "summary"],
  tags: ["tags", "keywords", "keyword", "subjects"],
  notes: ["notes", "note", "comment", "comments"],
  url: ["url", "link", "uri", "handle"],
  citation: ["citation", "citation text", "reference"],
  externalId: ["externalid", "external id", "item key", "itemkey", "id"],
};

function normalizeHeader(value: string): string {
  return value.trim().toLowerCase();
}

export function detectColumns(records: ParsedSourceRecord[]): string[] {
  const columns = new Set<string>();
  records.forEach((record) => {
    Object.keys(record.values).forEach((key) => columns.add(key));
  });
  return [...columns];
}

export function defaultMapping(columns: string[]): Record<string, string> {
  const mapping: Record<string, string> = {};
  const normalized = columns.map((column) => ({
    column,
    normalized: normalizeHeader(column),
  }));
  (Object.keys(fieldAliases) as ImportTargetField[]).forEach((target) => {
    const match = normalized.find((item) =>
      fieldAliases[target].includes(item.normalized),
    );
    if (match) mapping[target] = match.column;
  });
  return mapping;
}

function splitList(value: string): string[] {
  return value
    .split(/\s*(?:;|\||\n|,\s*(?=[A-Z][a-z]))\s*/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function normalizeAuthors(value: string): string[] {
  if (!value.trim()) return [];
  return value
    .split(/\s+and\s+|;/i)
    .map((author) => author.trim())
    .filter(Boolean)
    .map((author) => {
      if (!author.includes(",")) return author;
      const [last, ...rest] = author.split(",");
      return `${rest.join(" ").trim()} ${last.trim()}`.trim();
    });
}

export function normalizeDoi(value: string): string {
  return value
    .trim()
    .replace(/^https?:\/\/(dx\.)?doi\.org\//i, "")
    .replace(/^doi:\s*/i, "")
    .trim();
}

export function mapRecord(
  values: Record<string, string>,
  mapping: Record<string, string>,
  projectId: string | null,
): ImportMappedRecord {
  const read = (field: ImportTargetField): string => {
    const column = mapping[field];
    return column ? (values[column] ?? "").trim() : "";
  };
  const yearValue = read("year");
  const yearMatch = yearValue.match(/\d{4}/);
  return {
    title: read("title"),
    authors: normalizeAuthors(read("authors")),
    year: yearMatch ? Number(yearMatch[0]) : null,
    journal: read("journal"),
    doi: normalizeDoi(read("doi")),
    abstract: read("abstract"),
    tags: splitList(read("tags")),
    projectId,
    notes: read("notes"),
    url: read("url"),
    citation: read("citation"),
    externalId: read("externalId"),
  };
}

export interface ValidatedRecord {
  sourceIndex: number;
  values: Record<string, string>;
  mapped: ImportMappedRecord;
  status: "valid" | "invalid" | "duplicate";
  messages: string[];
}

export interface ValidationResult {
  records: ValidatedRecord[];
  summary: {
    total: number;
    valid: number;
    invalid: number;
    duplicates: number;
    imported: number;
    skipped: number;
    failed: number;
  };
  warnings: string[];
}

function titleYearKey(title: string, year: number | null): string {
  return `title:${title.toLowerCase().replace(/[^a-z0-9]+/g, "")}:${year ?? ""}`;
}

/**
 * Deterministic candidate keys in priority order: DOI, external provider ID,
 * then normalized title + publication year. Matching any existing key means a
 * duplicate; nothing is overwritten without an explicit confirmation.
 */
function duplicateKeys(mapped: ImportMappedRecord): string[] {
  const keys: string[] = [];
  if (mapped.doi) keys.push(`doi:${normalizeDoi(mapped.doi).toLowerCase()}`);
  if (mapped.externalId) keys.push(`ext:${mapped.externalId.trim()}`);
  if (mapped.title) keys.push(titleYearKey(mapped.title, mapped.year));
  return keys;
}

function existingKeys(papers: Paper[]): Set<string> {
  const keys = new Set<string>();
  papers.forEach((paper) => {
    if (paper.doi) keys.add(`doi:${normalizeDoi(paper.doi).toLowerCase()}`);
    if (paper.externalId) keys.add(`ext:${paper.externalId.trim()}`);
    if (paper.title) keys.add(titleYearKey(paper.title, paper.year));
  });
  return keys;
}

/**
 * Validate mapped records against required fields and existing papers.
 * Duplicate detection uses normalized DOI first, then normalized title.
 */
export function validateMappedRecords(
  sourceRecords: ParsedSourceRecord[],
  mapping: Record<string, string>,
  projectId: string | null,
  existingPapers: Paper[],
): ValidationResult {
  const keys = existingKeys(existingPapers);
  const batchKeys = new Set<string>();
  const warnings: string[] = [];
  const records: ValidatedRecord[] = sourceRecords.map((source) => {
    const mapped = mapRecord(source.values, mapping, projectId);
    const messages: string[] = [];
    if (!mapped.title) messages.push("Title is required.");
    if (mapped.year !== null && (mapped.year < 1800 || mapped.year > 2100)) {
      messages.push("Publication year must be between 1800 and 2100.");
    }
    if (mapped.doi && !/^10\.\d{4,9}\/\S+$/i.test(mapped.doi)) {
      messages.push("DOI does not look like a valid DOI (10.xxxx/...).");
    }
    if (messages.length > 0) {
      return {
        sourceIndex: source.sourceIndex,
        values: source.values,
        mapped,
        status: "invalid",
        messages,
      };
    }
    const candidates = duplicateKeys(mapped);
    const existingMatch = candidates.find((key) => keys.has(key));
    const batchMatch = candidates.find((key) => batchKeys.has(key));
    if (existingMatch || batchMatch) {
      return {
        sourceIndex: source.sourceIndex,
        values: source.values,
        mapped,
        status: "duplicate",
        messages: [
          existingMatch
            ? "A matching paper already exists in the library."
            : "A matching record appears earlier in this import.",
        ],
      };
    }
    candidates.forEach((key) => batchKeys.add(key));
    return {
      sourceIndex: source.sourceIndex,
      values: source.values,
      mapped,
      status: "valid",
      messages: [],
    };
  });
  const summary = {
    total: records.length,
    valid: records.filter((record) => record.status === "valid").length,
    invalid: records.filter((record) => record.status === "invalid").length,
    duplicates: records.filter((record) => record.status === "duplicate").length,
    imported: 0,
    skipped: 0,
    failed: 0,
  };
  if (summary.invalid > 0) {
    warnings.push(
      `${summary.invalid} record${summary.invalid === 1 ? "" : "s"} need correction or will be skipped.`,
    );
  }
  if (summary.duplicates > 0) {
    warnings.push(
      `${summary.duplicates} duplicate record${summary.duplicates === 1 ? "" : "s"} will be skipped unless you explicitly allow overwrite.`,
    );
  }
  return { records, summary, warnings };
}

export function demoZoteroRecords(): ParsedSourceRecord[] {
  return [
    {
      sourceIndex: 0,
      values: {
        title: "Oscillatory mechanisms of visual working memory",
        authors: "Jensen, Ole; Bonnefond, Mathilde",
        year: "2024",
        journal: "Trends in Cognitive Sciences",
        doi: "10.1016/j.tics.2024.01.004",
        abstract:
          "A review of oscillatory signatures supporting visual working-memory maintenance. Demo Zotero record.",
        keywords: "working memory; oscillations; review",
      },
    },
    {
      sourceIndex: 1,
      values: {
        title: "A reproducible pipeline for high-density EEG preprocessing",
        authors: "Rao, Arjun; Chen, Maya",
        year: "2025",
        journal: "Journal of Neuroscience Methods",
        doi: "10.1016/j.jneumeth.2025.110012",
        abstract:
          "An open preprocessing pipeline with deterministic ICA settings. Demo Zotero record.",
        keywords: "EEG; preprocessing; reproducibility",
      },
    },
    {
      sourceIndex: 2,
      values: {
        title: "Urban heat exposure and canopy intervention priorities",
        authors: "Nair, Priya; Alvarez, Tomas",
        year: "2026",
        journal: "Urban Climate",
        doi: "10.1016/j.uclim.2026.100221",
        abstract:
          "A ward-level heat priority index for Bengaluru. Demo Zotero record.",
        keywords: "urban heat; remote sensing; climate",
      },
    },
    {
      sourceIndex: 3,
      values: {
        title: "Photocatalytic hydrogen evolution on doped oxide heterostructures",
        authors: "Fischer, Lena; Okafor, Samuel",
        year: "2025",
        journal: "ACS Catalysis",
        doi: "10.1021/acscatal.5b00421",
        abstract:
          "Screening of earth-abundant oxide heterostructures. Demo Zotero record.",
        keywords: "catalysis; hydrogen; materials",
      },
    },
  ];
}
