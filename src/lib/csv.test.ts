import { describe, expect, it } from "vitest";
import {
  escapeCsvCell,
  restoreCsvCell,
  sanitizeCsvCell,
  toCsv,
} from "./csv";

describe("CSV formula-injection protection", () => {
  it("guards every spreadsheet formula prefix", () => {
    for (const value of ["=SUM(A1:A2)", "+1+1", "-1+1", "@cmd", "\tvalue", "\rvalue"]) {
      expect(sanitizeCsvCell(value)).toBe(`'${value}`);
    }
  });

  it("leaves ordinary text untouched", () => {
    expect(sanitizeCsvCell("Alpha study")).toBe("Alpha study");
    expect(sanitizeCsvCell("2026-01-01")).toBe("2026-01-01");
    expect(sanitizeCsvCell("")).toBe("");
  });

  it("quotes and doubles embedded quotes", () => {
    expect(escapeCsvCell('A "quoted" title')).toBe('"A ""quoted"" title"');
    expect(escapeCsvCell("=cmd|' /C calc'!A0")).toBe(`"'=cmd|' /C calc'!A0"`);
  });

  it("round-trips a guarded value without changing genuine apostrophes", () => {
    const dangerous = "=HYPERLINK(\"https://example.test\")";
    expect(restoreCsvCell(sanitizeCsvCell(dangerous))).toBe(dangerous);
    expect(restoreCsvCell("'quoted prose")).toBe("'quoted prose");
    expect(restoreCsvCell("O'Brien")).toBe("O'Brien");
  });

  it("builds CRLF-delimited rows", () => {
    expect(
      toCsv([
        ["Title", "Year"],
        ["=cmd", "2026"],
      ]),
    ).toBe('"Title","Year"\r\n"\'=cmd","2026"');
  });
});
