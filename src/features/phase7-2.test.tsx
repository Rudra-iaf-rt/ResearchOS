import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AppProviders } from "@/app/providers";
import { queryClient } from "@/app/query-client";
import {
  DEMO_DB_KEY,
  loadDatabase,
  saveDatabase,
} from "@/services/mock/storage";
import {
  resetIdentityProvider,
  setIdentityProvider,
} from "@/services/identity";
import { createStaticIdentityProvider } from "@/services/identity/test-provider";
import { PermissionError, ValidationError, WorkspaceScopeError } from "@/lib/errors";
import { createExport } from "@/features/settings/data-api";
import { parseBibTeX, parseCSV } from "@/features/import/lib/parsers";
import { libraryApi } from "@/features/library/api";
import { projectsApi } from "@/features/projects/api";
import { useUiStore } from "@/store/ui-store";

function paperInput(title: string) {
  return {
    title,
    authors: ["Ada Lovelace"],
    year: 2026,
    journal: "Journal of Reproducible Systems",
    doi: "10.1000/example",
    abstract: "An abstract.",
    tags: ["safety"],
    projectId: null,
  };
}

describe("Phase 7.2 portability, accessibility, and safety regressions", () => {
  beforeEach(() => {
    window.localStorage.removeItem(DEMO_DB_KEY);
    resetIdentityProvider();
    queryClient.clear();
    useUiStore.setState({ commandOpen: false });
  });

  afterEach(() => {
    resetIdentityProvider();
    queryClient.clear();
  });

  describe("CSV export safety and round-trip", () => {
    it("guards formula-injection titles and restores them on import", async () => {
      const title = "=cmd|' /C calc'!A0";
      await libraryApi.create(paperInput(title));

      const csv = await createExport({ scope: "library", format: "csv" });
      expect(csv.content).toContain(`"'=cmd`);

      const parsed = parseCSV(csv.content);
      expect(parsed.errors).toEqual([]);
      const row = parsed.records.find((record) => record.values.Title === title);
      expect(row).toBeTruthy();
      expect(row?.values.Year).toBe("2026");
    });

    it("keeps ordinary titles byte-for-byte identical through CSV", async () => {
      const title = 'A "quoted", comma-separated title';
      await libraryApi.create(paperInput(title));

      const csv = await createExport({ scope: "library", format: "csv" });
      const parsed = parseCSV(csv.content);
      const row = parsed.records.find((record) => record.values.Title === title);
      expect(row).toBeTruthy();
    });
  });

  describe("BibTeX round-trip", () => {
    it("preserves title, author, and year", async () => {
      const title = "Attention Is All You Need";
      await libraryApi.create({
        ...paperInput(title),
        authors: ["Ashish Vaswani"],
        year: 2017,
      });

      const bib = await createExport({ scope: "library", format: "bibtex" });
      const parsed = parseBibTeX(bib.content);
      const record = parsed.records.find(
        (entry) => entry.values.title === title,
      );
      expect(record?.values.author).toBe("Ashish Vaswani");
      expect(record?.values.year).toBe("2017");
    });
  });

  describe("command palette semantics", () => {
    it("exposes a combobox, a listbox, and arrow-key active option state", async () => {
      useUiStore.setState({ commandOpen: true });

      render(
        <MemoryRouter
          initialEntries={["/app/projects"]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <AppProviders>
            <div />
          </AppProviders>
        </MemoryRouter>,
      );

      const combobox = await screen.findByRole("combobox", {
        name: /search workspace/i,
      });
      expect(combobox).toHaveAttribute("aria-controls", "command-palette-listbox");
      expect(combobox).toHaveAttribute("aria-expanded", "true");

      const listbox = screen.getByRole("listbox", {
        name: /commands and search results/i,
      });
      const options = within(listbox).getAllByRole("option");
      expect(options.length).toBeGreaterThan(1);
      expect(combobox.getAttribute("aria-activedescendant")).toBe(options[0].id);

      fireEvent.keyDown(combobox, { key: "ArrowDown" });

      await waitFor(() =>
        expect(combobox.getAttribute("aria-activedescendant")).toBe(options[1].id),
      );
      expect(options[0]).toHaveAttribute("aria-selected", "false");
      expect(options[1]).toHaveAttribute("aria-selected", "true");
    });
  });

  describe("reduced motion", () => {
    it("applies the reduce-motion class from workspace preferences", async () => {
      const db = loadDatabase();
      db.preferences.reduceMotion = true;
      saveDatabase(db);

      render(
        <MemoryRouter
          initialEntries={["/app/projects"]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <AppProviders>
            <div />
          </AppProviders>
        </MemoryRouter>,
      );

      await waitFor(() =>
        expect(document.documentElement).toHaveClass("reduce-motion"),
      );
    });
  });

  describe("pagination and validation", () => {
    it("paginates and sorts projects through the allow-listed contract", async () => {
      const page = await projectsApi.listPage({
        page: 1,
        pageSize: 2,
        sortBy: "title",
        sortOrder: "asc",
      });

      expect(page.pageSize).toBe(2);
      expect(page.items.length).toBeLessThanOrEqual(2);
      expect(page.totalItems).toBeGreaterThan(0);
      const titles = page.items.map((project) => project.title);
      expect([...titles].sort((a, b) => a.localeCompare(b))).toEqual(titles);
    });

    it("rejects sort fields that are not allow-listed", async () => {
      await expect(
        projectsApi.listPage({ sortBy: "createdBy" }),
      ).rejects.toBeInstanceOf(ValidationError);
    });
  });

  describe("permission and workspace isolation", () => {
    it("denies library mutations to viewers at the service boundary", async () => {
      setIdentityProvider(createStaticIdentityProvider({ role: "viewer" }));

      await expect(
        libraryApi.create(paperInput("Viewer paper")),
      ).rejects.toBeInstanceOf(PermissionError);
    });

    it("hides and protects foreign-workspace papers", async () => {
      const db = loadDatabase();
      const foreign = {
        ...structuredClone(db.papers[0]),
        id: "paper_foreign",
        workspaceId: "ws_foreign",
        title: "Foreign secret paper",
      };
      db.papers.push(foreign);
      saveDatabase(db);

      const page = await libraryApi.listPage({ search: "foreign secret" });
      expect(page.items).toHaveLength(0);

      await expect(
        libraryApi.update("paper_foreign", { title: "Hijacked paper" }),
      ).rejects.toBeInstanceOf(WorkspaceScopeError);
    });
  });
});
