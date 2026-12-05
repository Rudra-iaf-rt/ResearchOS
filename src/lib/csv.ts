/**
 * CSV cell encoding with spreadsheet formula-injection protection.
 *
 * Spreadsheet applications interpret cells beginning with `=`, `+`, `-`, `@`,
 * a tab, or a carriage return as formulas. Prefixing such a cell with a single
 * apostrophe forces it to be treated as text. ResearchOS also strips the guard
 * on import so an exported file round-trips to the original value.
 */

const FORMULA_START = /^[=+\-@\t\r]/;
const GUARDED_FORMULA = /^'[=+\-@\t\r]/;

/** Add the apostrophe guard to a cell that would otherwise be a formula. */
export function sanitizeCsvCell(value: string): string {
  return FORMULA_START.test(value) ? `'${value}` : value;
}

/** Remove a guard that ResearchOS itself added, leaving genuine values intact. */
export function restoreCsvCell(value: string): string {
  return GUARDED_FORMULA.test(value) ? value.slice(1) : value;
}

/** Sanitize and quote a single CSV cell. */
export function escapeCsvCell(value: string): string {
  const safe = sanitizeCsvCell(value);
  return `"${safe.replace(/"/g, '""')}"`;
}

/** Build CRLF-delimited CSV text from rows of raw values. */
export function toCsv(rows: ReadonlyArray<ReadonlyArray<string>>): string {
  return rows.map((row) => row.map(escapeCsvCell).join(",")).join("\r\n");
}
