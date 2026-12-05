import type { ParseResult, ParsedSourceRecord } from "./mapping";
import { restoreCsvCell } from "@/lib/csv";

function cleanValue(value: string): string {
  return value
    .replace(/[{}]/g, "")
    .replace(/\\&/g, "&")
    .replace(/\s+/g, " ")
    .trim();
}

function readBalanced(
  text: string,
  start: number,
  open: string,
  close: string,
): { value: string; end: number } | null {
  let depth = 0;
  let value = "";
  for (let index = start; index < text.length; index += 1) {
    const char = text[index];
    if (char === "\\") {
      value += char;
      if (index + 1 < text.length) {
        value += text[index + 1];
        index += 1;
      }
      continue;
    }
    if (char === open) {
      depth += 1;
      if (depth === 1) continue;
    }
    if (char === close) {
      depth -= 1;
      if (depth === 0) return { value, end: index };
    }
    value += char;
  }
  return null;
}

function parseBibFields(body: string): Record<string, string> {
  const fields: Record<string, string> = {};
  let index = 0;
  let depth = 0;
  // Skip the citation key up to the first top-level comma.
  while (index < body.length) {
    const char = body[index];
    if (char === "{") depth += 1;
    if (char === "}") depth -= 1;
    if (char === "," && depth === 0) {
      index += 1;
      break;
    }
    index += 1;
  }
  while (index < body.length) {
    while (index < body.length && /[\s,]/.test(body[index])) index += 1;
    if (index >= body.length) break;
    const nameStart = index;
    while (index < body.length && /[A-Za-z0-9_-]/.test(body[index])) index += 1;
    const name = body.slice(nameStart, index).trim().toLowerCase();
    while (index < body.length && /\s/.test(body[index])) index += 1;
    if (body[index] !== "=") {
      // Skip malformed field content up to the next top-level comma.
      while (index < body.length && body[index] !== ",") index += 1;
      continue;
    }
    index += 1;
    while (index < body.length && /\s/.test(body[index])) index += 1;
    let value = "";
    if (body[index] === "{") {
      const balanced = readBalanced(body, index, "{", "}");
      if (balanced) {
        value = balanced.value;
        index = balanced.end + 1;
      } else {
        value = body.slice(index + 1);
        index = body.length;
      }
    } else if (body[index] === '"') {
      index += 1;
      while (index < body.length && body[index] !== '"') {
        if (body[index] === "\\" && index + 1 < body.length) {
          value += body[index + 1];
          index += 2;
        } else {
          value += body[index];
          index += 1;
        }
      }
      index += 1;
    } else {
      const start = index;
      while (index < body.length && body[index] !== ",") index += 1;
      value = body.slice(start, index);
    }
    if (name) fields[name] = cleanValue(value);
    while (index < body.length && body[index] !== ",") index += 1;
    if (body[index] === ",") index += 1;
  }
  return fields;
}

/**
 * Parse real BibTeX text. Supports braced and quoted field values, nested
 * braces, @string/@comment/@preamble skipping, and reports malformed entries.
 */
export function parseBibTeX(text: string): ParseResult {
  const source = text.replace(/^\uFEFF/, "");
  if (!source.trim()) {
    return { records: [], errors: ["The file is empty."], columns: [] };
  }
  const records: ParsedSourceRecord[] = [];
  const errors: string[] = [];
  const columns = new Set<string>();
  let index = 0;
  let sourceIndex = 0;

  while (index < source.length) {
    const at = source.indexOf("@", index);
    if (at === -1) break;
    let cursor = at + 1;
    while (cursor < source.length && /[A-Za-z]/.test(source[cursor])) cursor += 1;
    const type = source.slice(at + 1, cursor).trim().toLowerCase();
    while (cursor < source.length && /\s/.test(source[cursor])) cursor += 1;
    const opener = source[cursor];
    if (opener !== "{" && opener !== "(") {
      index = at + 1;
      continue;
    }
    const closer = opener === "{" ? "}" : ")";
    const balanced = readBalanced(source, cursor, opener, closer);
    if (!balanced) {
      errors.push(`Unclosed BibTeX entry starting at character ${at}.`);
      break;
    }
    index = balanced.end + 1;
    if (type === "comment" || type === "string" || type === "preamble") continue;
    if (!type) {
      errors.push("Found a BibTeX block without an entry type.");
      continue;
    }
    const fields = parseBibFields(balanced.value);
    if (Object.keys(fields).length === 0) {
      errors.push(`BibTeX entry ${sourceIndex + 1} has no fields.`);
      continue;
    }
    Object.keys(fields).forEach((key) => columns.add(key));
    records.push({ sourceIndex, values: fields });
    sourceIndex += 1;
  }

  if (records.length === 0 && errors.length === 0) {
    errors.push("No BibTeX entries were found in this file.");
  }
  return { records, errors, columns: [...columns] };
}

/**
 * Parse real CSV text with quoted fields, escaped quotes, embedded newlines,
 * and CRLF line endings. The first row is treated as the header.
 */
export function parseCSV(text: string): ParseResult {
  const source = text.replace(/^\uFEFF/, "");
  if (!source.trim()) {
    return { records: [], errors: ["The file is empty."], columns: [] };
  }
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let inQuotes = false;
  let unclosed = false;
  const errors: string[] = [];

  for (let index = 0; index < source.length; index += 1) {
    const char = source[index];
    if (inQuotes) {
      if (char === '"') {
        if (source[index + 1] === '"') {
          field += '"';
          index += 1;
        } else {
          inQuotes = false;
        }
      } else {
        field += char;
      }
      continue;
    }
    if (char === '"') {
      inQuotes = true;
    } else if (char === ",") {
      row.push(field);
      field = "";
    } else if (char === "\n") {
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else if (char === "\r") {
      // Ignore CR; LF terminates the row.
    } else {
      field += char;
    }
  }
  if (inQuotes) unclosed = true;
  if (field.length > 0 || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  if (unclosed) errors.push("The CSV contains an unclosed quoted field.");

  const nonEmpty = rows.filter((items) => items.some((item) => item.trim() !== ""));
  if (nonEmpty.length === 0) {
    return { records: [], errors: [...errors, "The CSV has no rows."], columns: [] };
  }
  const rawHeaders = nonEmpty[0].map((header, index) => {
    const trimmed = header.trim();
    return trimmed || `Column ${index + 1}`;
  });
  const seen = new Map<string, number>();
  const headers = rawHeaders.map((header) => {
    const count = seen.get(header) ?? 0;
    seen.set(header, count + 1);
    return count === 0 ? header : `${header} (${count + 1})`;
  });

  const records: ParsedSourceRecord[] = [];
  nonEmpty.slice(1).forEach((items, sourceIndex) => {
    if (items.length > headers.length) {
      errors.push(
        `Row ${sourceIndex + 2} has ${items.length} values for ${headers.length} columns.`,
      );
    }
    const values: Record<string, string> = {};
    headers.forEach((header, index) => {
      values[header] = restoreCsvCell((items[index] ?? "").trim());
    });
    records.push({ sourceIndex, values });
  });

  if (records.length === 0) {
    errors.push("The CSV has a header but no data rows.");
  }
  return { records, errors, columns: headers };
}

function flattenJsonValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) {
    return value
      .map((item) => flattenJsonValue(item))
      .filter(Boolean)
      .join("; ");
  }
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    const name =
      record.name ??
      record.title ??
      record.family ??
      record.value ??
      record.doi ??
      record.id;
    if (name !== undefined && typeof name !== "object") {
      const given = record.given ?? record.firstName;
      return [given, name]
        .filter((part) => typeof part === "string" && part.trim())
        .join(" ")
        .trim();
    }
    return JSON.stringify(value);
  }
  return String(value);
}

function jsonRecordsToParsed(rows: unknown[], errors: string[]): ParseResult {
  const records: ParsedSourceRecord[] = [];
  const columns = new Set<string>();
  rows.forEach((row, index) => {
    if (row === null || typeof row !== "object" || Array.isArray(row)) {
      errors.push(`Record ${index + 1} is not an object and was skipped.`);
      return;
    }
    const values: Record<string, string> = {};
    Object.entries(row as Record<string, unknown>).forEach(([key, value]) => {
      if (key === "provenance" || key === "mapped") return;
      const flattened = flattenJsonValue(value);
      if (flattened) {
        values[key] = flattened;
        columns.add(key);
      }
    });
    if (Object.keys(values).length > 0) {
      records.push({ sourceIndex: index, values });
    }
  });
  if (records.length === 0 && errors.length === 0) {
    errors.push("No usable records were found in this JSON file.");
  }
  return { records, errors, columns: [...columns] };
}

/**
 * Parse a JSON array of records, or common container shapes such as
 * `{ papers: [...] }`, `{ items: [...] }`, `{ records: [...] }`, or a
 * ResearchOS export with `{ data: { papers: [...] } }`.
 */
export function parseJSON(text: string): ParseResult {
  const source = text.replace(/^\uFEFF/, "").trim();
  if (!source) {
    return { records: [], errors: ["The file is empty."], columns: [] };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(source);
  } catch (error) {
    return {
      records: [],
      errors: [
        `Malformed JSON: ${error instanceof Error ? error.message : "could not parse file"}.`,
      ],
      columns: [],
    };
  }

  if (Array.isArray(parsed)) {
    return jsonRecordsToParsed(parsed, []);
  }
  if (parsed && typeof parsed === "object") {
    const container = parsed as Record<string, unknown>;
    const candidates = [
      container.papers,
      container.items,
      container.records,
      container.library,
      (container.data as Record<string, unknown> | undefined)?.papers,
      (container.data as Record<string, unknown> | undefined)?.library,
      (container.payload as Record<string, unknown> | undefined)?.papers,
      (container.payload as Record<string, unknown> | undefined)?.library,
      (container.payload as Record<string, unknown> | undefined)?.items,
    ];
    const list = candidates.find((candidate) => Array.isArray(candidate));
    if (Array.isArray(list)) {
      const errors: string[] = [];
      if (container.version !== undefined) {
        errors.push(`Detected export schema version ${String(container.version)}.`);
      }
      return jsonRecordsToParsed(list, errors);
    }
    return {
      records: [],
      errors: [
        "JSON did not contain a papers, items, records, library, or data.papers array.",
      ],
      columns: [],
    };
  }
  return {
    records: [],
    errors: ["JSON must be an array of records or an object containing one."],
    columns: [],
  };
}

/**
 * Parse a ResearchOS JSON export/backup. Papers are extracted from the export
 * payload and mapped onto the same source-record shape as other imports.
 */
export function parseResearchOSExport(text: string): ParseResult {
  const result = parseJSON(text);
  if (result.errors.some((error) => error.startsWith("Malformed JSON"))) {
    return result;
  }
  if (result.records.length === 0) {
    return {
      ...result,
      errors: [
        ...result.errors,
        "No research library records were found in this ResearchOS export.",
      ],
    };
  }
  return result;
}
