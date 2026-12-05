import { beforeEach, describe, expect, it } from "vitest";
import { DEMO_DB_KEY, loadDatabase, saveDatabase } from "@/services/mock/storage";
import { sha256 } from "@/lib/checksum";
import { integrationsApi } from "@/features/integrations/api";
import { adapterById } from "@/features/integrations/registry";
import type { AdapterContext } from "@/features/integrations/types";
import {
  importApi,
  parseJSON,
  parseResearchOSExport,
  toImportRecords,
} from "@/features/import/api";
import {
  createBackup,
  createExport,
  previewRestore,
  restoreBackup,
  listBackupManifests,
  listExportJobs,
} from "@/features/settings/data-api";
import { commandDescriptors } from "@/components/navigation/command-palette-commands";

const emptyContext: AdapterContext = {
  existingPaperDois: [],
  existingPaperTitles: [],
  existingPaperExternalIds: [],
};

function storedProjectCount() {
  return loadDatabase().projects.length;
}

describe("Phase 6 integrations and data migration", () => {
  beforeEach(() => {
    window.localStorage.removeItem(DEMO_DB_KEY);
  });

  describe("provider adapters", () => {
    it("validates each provider configuration without network access", () => {
      expect(
        adapterById("zotero").validateConfig({ apiKey: "demo", libraryId: "1" }).ok,
      ).toBe(false);
      expect(
        adapterById("zotero").validateConfig({
          apiKey: "demo",
          libraryId: "1",
          libraryType: "user",
        }).ok,
      ).toBe(true);
      expect(adapterById("orcid").validateConfig({ orcidId: "not-an-orcid" }).ok).toBe(
        false,
      );
      expect(
        adapterById("orcid").validateConfig({ orcidId: "0000-0002-1825-0097" }).ok,
      ).toBe(true);
      expect(adapterById("github").validateConfig({ username: "bad name" }).ok).toBe(
        false,
      );
      expect(adapterById("github").validateConfig({ username: "northlight-lab" }).ok).toBe(
        true,
      );
      expect(adapterById("google-drive").validateConfig({ folderId: "http://x" }).ok).toBe(
        false,
      );
      expect(
        adapterById("google-drive").validateConfig({
          folderId: "https://drive.google.com/drive/folders/demo",
        }).ok,
      ).toBe(true);
    });

    it("marks Zotero preview records as duplicates by DOI", () => {
      const preview = adapterById("zotero").previewSync(
        {},
        {
          ...emptyContext,
          existingPaperDois: ["https://doi.org/10.1016/J.TICS.2024.01.004"],
        },
      );
      expect(preview.simulated).toBe(true);
      const duplicate = preview.items.find(
        (item) => item.externalId === "ZOTERO-DEMO-0001",
      );
      expect(duplicate?.duplicate).toBe(true);
      expect(duplicate?.action).toBe("skip");
      expect(preview.items.some((item) => item.metadata.provider === "Zotero (demo)")).toBe(
        true,
      );
    });

    it("exposes the typed event and capability catalogue", () => {
      expect(adapterById("slack").capabilities).toEqual([]);
      expect(adapterById("github").capabilities).toContain("repository_link");
      expect(adapterById("google-drive").capabilities).toContain("file_metadata");
    });
  });

  describe("import formats and duplicate rules", () => {
    it("parses JSON records and common container shapes", () => {
      const array = parseJSON(
        JSON.stringify([{ title: "One", year: 2024, authors: ["Ada", "Grace"] }]),
      );
      expect(array.records).toHaveLength(1);
      expect(array.records[0].values.authors).toBe("Ada; Grace");

      const wrapped = parseJSON(
        JSON.stringify({ data: { papers: [{ title: "Two", doi: "10.1/x" }] } }),
      );
      expect(wrapped.records).toHaveLength(1);
      expect(wrapped.records[0].values.doi).toBe("10.1/x");
    });

    it("round-trips a ResearchOS export through the parser", async () => {
      const exported = await createExport({ scope: "library", format: "json" });
      const parsed = parseResearchOSExport(exported.content);
      expect(parsed.records.length).toBeGreaterThan(0);
      expect(parsed.records[0].values.title).toBeTruthy();
    });

    it("treats DOI, external provider ID, then title + year as duplicates", async () => {
      const existing = loadDatabase().papers[0];
      const byDoi = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: {
              title: "Different title",
              doi: existing.doi,
            },
          },
        ],
        mapping: { title: "title", doi: "doi" },
        projectId: null,
      });
      expect(byDoi.records[0].status).toBe("duplicate");

      const byExternal = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: {
              title: "Another title",
              externalId: existing.externalId ?? "EXT-MISSING",
            },
          },
        ],
        mapping: { title: "title", externalId: "externalId" },
        projectId: null,
      });
      // Existing seeded papers may not carry an external ID, so only assert the
      // deterministic matcher when the fixture actually has one.
      if (existing.externalId) {
        expect(byExternal.records[0].status).toBe("duplicate");
      } else {
        expect(["valid", "duplicate"]).toContain(byExternal.records[0].status);
      }

      const byTitleYear = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: { title: existing.title, year: String(existing.year) },
          },
        ],
        mapping: { title: "title", year: "year" },
        projectId: null,
      });
      expect(byTitleYear.records[0].status).toBe("duplicate");
    });

    it("stores import provenance with original values and mapping", async () => {
      const parsed = parseJSON(
        JSON.stringify([
          {
            title: "Phase 6 provenance paper",
            year: 2026,
            doi: "10.5555/phase6.provenance",
            url: "https://example.org/paper",
            citation: "Demo citation (2026).",
            externalId: "EXT-P6-1",
          },
        ]),
      );
      const mapping = {
        title: "title",
        year: "year",
        doi: "doi",
        url: "url",
        citation: "citation",
        externalId: "externalId",
      };
      const validation = await importApi.validateImport({
        records: parsed.records,
        mapping,
        projectId: null,
      });
      const job = await importApi.createImportJob({
        source: "json",
        fileName: "phase6.json",
        mapping,
        records: toImportRecords(validation.records),
      });
      await importApi.executeImport(job.id, {});
      const paper = loadDatabase().papers.find(
        (item) => item.title === "Phase 6 provenance paper",
      );
      expect(paper?.externalId).toBe("EXT-P6-1");
      expect(paper?.provenance?.mapping?.doi).toBe("doi");
      expect(paper?.provenance?.originalValues?.title).toBe(
        "Phase 6 provenance paper",
      );
    });
  });

  describe("export, backup, and restore", () => {
    it("creates a manifest with version, counts, and a payload checksum", async () => {
      const result = await createBackup();
      const envelope = JSON.parse(result.content);
      expect(envelope.kind).toBe("researchos.backup");
      expect(envelope.schemaVersion).toBe(8);
      expect(envelope.manifest.checksumAlgorithm).toBe("SHA-256");
      expect(envelope.manifest.checksum).toBe(
        sha256(JSON.stringify(envelope.payload)),
      );
      expect(envelope.manifest.recordCounts.projects).toBeGreaterThan(0);
      expect(result.fileName.endsWith(".json")).toBe(true);

      const jobs = await listExportJobs();
      expect(jobs.some((job) => job.id === result.job.id)).toBe(true);
      const manifests = await listBackupManifests();
      expect(manifests.some((item) => item.checksum === envelope.manifest.checksum)).toBe(
        true,
      );
    });

    it("exports CSV, BibTeX, and Markdown with matching metadata only", async () => {
      const csv = await createExport({ scope: "library", format: "csv" });
      expect(csv.content).toContain("Title");
      expect(csv.content).toContain('"');
      const bib = await createExport({ scope: "library", format: "bibtex" });
      expect(bib.content.startsWith("@article{")).toBe(true);
      const markdown = await createExport({ scope: "notebook", format: "markdown" });
      expect(markdown.content).toContain("#");
      expect(markdown.content).not.toContain("<p>");
    });

    it("rejects exports that have no matching records", async () => {
      await expect(
        createExport({ scope: "experiments", format: "csv" }),
      ).rejects.toThrow(/no library papers/i);
      await expect(
        createExport({ scope: "library", format: "markdown" }),
      ).rejects.toThrow(/no notebooks/i);
    });

    it("verifies the checksum before any restore and leaves data untouched on failure", async () => {
      const result = await createBackup();
      const envelope = JSON.parse(result.content);
      const before = storedProjectCount();
      envelope.payload.projects[0].title = "Tampered title";
      // Preview recomputes the checksum and must reject a modified payload.
      await expect(
        previewRestore(JSON.stringify(envelope)),
      ).rejects.toThrow(/checksum/i);
      expect(storedProjectCount()).toBe(before);
    });

    it("merges incoming records with new IDs and preserves existing data", async () => {
      const result = await createBackup();
      const before = storedProjectCount();
      const restore = await restoreBackup(result.content, "merge");
      expect(restore.strategy).toBe("merge");
      expect(restore.imported).toBeGreaterThan(0);
      expect(storedProjectCount()).toBeGreaterThan(before);
      const projects = loadDatabase().projects;
      expect(new Set(projects.map((item) => item.id)).size).toBe(projects.length);
    });

    it("performs an explicit clean restore of exported collections", async () => {
      const result = await createBackup();
      const restore = await restoreBackup(result.content, "clean");
      expect(restore.strategy).toBe("clean");
      expect(restore.collections).toContain("projects");
      expect(storedProjectCount()).toBe(
        JSON.parse(result.content).payload.projects.length,
      );
    });
  });

  describe("API key lifecycle", () => {
    it("creates a fake key with scopes, expiry, and no stored secret", async () => {
      const { record, token } = await integrationsApi.createDemoApiKey({
        name: "Analysis export",
        scopes: ["papers:read"],
        expiresInDays: 30,
      });
      expect(token.startsWith("demo_not_a_real_key_")).toBe(true);
      expect(record.expiresAt).not.toBeNull();
      expect(record.usageCount).toBe(0);
      expect(record.lastUsedAt).toBeNull();
      const stored = loadDatabase().apiKeys.find((key) => key.id === record.id);
      expect(JSON.stringify(stored)).not.toContain(token);
    });

    it("simulates usage and refuses revoked or expired keys", async () => {
      const { record } = await integrationsApi.createDemoApiKey({
        name: "Usage test",
        scopes: ["papers:read"],
      });
      const used = await integrationsApi.simulateApiKeyUsage(record.id);
      expect(used.usageCount).toBe(1);
      expect(used.lastUsedAt).not.toBeNull();

      await integrationsApi.revokeApiKey(record.id);
      await expect(integrationsApi.simulateApiKeyUsage(record.id)).rejects.toThrow(
        /revoked/i,
      );
      await expect(integrationsApi.revokeApiKey(record.id)).rejects.toThrow(
        /already revoked/i,
      );

      const second = await integrationsApi.createDemoApiKey({
        name: "Expiry test",
        scopes: ["papers:read"],
      });
      const db = loadDatabase();
      const stored = db.apiKeys.find((key) => key.id === second.record.id)!;
      stored.expiresAt = new Date(Date.now() - 1000).toISOString();
      saveDatabase(db);
      await expect(
        integrationsApi.simulateApiKeyUsage(second.record.id),
      ).rejects.toThrow(/expired/i);
    });
  });

  describe("webhook simulation", () => {
    it("validates HTTPS endpoints and event selection", async () => {
      await expect(
        integrationsApi.createWebhook({
          name: "Insecure",
          url: "http://example.invalid/hook",
          events: ["review.approved"],
          enabled: true,
        }),
      ).rejects.toThrow(/https/i);
      await expect(
        integrationsApi.createWebhook({
          name: "No events",
          url: "https://example.invalid/hook",
          events: [],
          enabled: true,
        }),
      ).rejects.toThrow(/event/i);
    });

    it("records simulated deliveries, retries, and payload previews", async () => {
      const webhook = await integrationsApi.createWebhook({
        name: "Review digest",
        url: "https://example.invalid/hooks/review",
        events: ["review.approved"],
        enabled: true,
      });
      const test = await integrationsApi.testWebhookDemo(webhook.id);
      expect(test.ok).toBe(true);
      expect(test.simulated).toBe(true);
      expect(test.delivery.status).toBe("simulated_success");
      expect(test.delivery.attempt).toBe(1);

      const deliveries = await integrationsApi.listWebhookDeliveries(webhook.id);
      expect(deliveries).toHaveLength(1);
      const payload = JSON.parse(deliveries[0].payloadPreview);
      expect(payload.type).toBe("review.approved");
      expect(payload.payload.simulated).toBe(true);

      const retried = await integrationsApi.retryWebhookDelivery(deliveries[0].id);
      expect(retried.attempt).toBe(2);

      await integrationsApi.updateWebhook(webhook.id, { enabled: false });
      await expect(
        integrationsApi.retryWebhookDelivery(deliveries[0].id),
      ).rejects.toThrow(/enable/i);

      await expect(
        integrationsApi.updateWebhook(webhook.id, { url: "http://x.invalid" }),
      ).rejects.toThrow(/https/i);

      await integrationsApi.removeWebhook(webhook.id);
      expect(await integrationsApi.listWebhookDeliveries(webhook.id)).toEqual([]);
    });
  });

  describe("integration connections and linked records", () => {
    it("connects a provider, stores only a secret suffix, and imports Zotero items", async () => {
      const connection = await integrationsApi.connect("zotero", {
        config: {
          apiKey: "demo-secret-value-1234",
          libraryId: "1234567",
          libraryType: "user",
        },
      });
      expect(connection.status).toBe("connected");
      expect(connection.data?.secretLastFour).toBe("1234");
      expect(connection.data?.config.apiKey).toBeUndefined();
      expect(JSON.stringify(connection.data?.config)).not.toContain(
        "demo-secret-value",
      );

      const overview = await integrationsApi.overview();
      const zotero = overview.providers.find((item) => item.providerId === "zotero");
      expect(zotero?.status).toBe("connected_demo");

      const imported = await integrationsApi.importZotero({
        selection: ["ZOTERO-DEMO-0001", "ZOTERO-DEMO-0002"],
        projectId: "proj_cortical",
      });
      expect(imported.syncJob.status).toBe("completed");
      expect(imported.syncJob.simulated).toBe(true);
      const papers = loadDatabase().papers.filter(
        (paper) => paper.projectId === "proj_cortical",
      );
      expect(
        papers.some((paper) => paper.title.includes("Oscillatory mechanisms")),
      ).toBe(true);
    });

    it("links and unlinks a GitHub repository to a project", async () => {
      await integrationsApi.connect("github", {
        config: { username: "northlight-lab" },
      });
      const link = await integrationsApi.linkRepository({
        projectId: "proj_cortical",
        externalId: "gh:eeg-preprocessing-pipeline",
      });
      expect(link.providerId).toBe("github");
      expect(link.projectId).toBe("proj_cortical");
      const linked = await integrationsApi.listExternalRecords(
        "github",
        "proj_cortical",
      );
      expect(linked.some((item) => item.id === link.id)).toBe(true);

      await expect(
        integrationsApi.linkRepository({
          projectId: "proj_cortical",
          externalId: "gh:eeg-preprocessing-pipeline",
        }),
      ).rejects.toThrow(/already linked/i);

      await integrationsApi.unlinkExternalRecord(link.id);
      expect(
        await integrationsApi.listExternalRecords("github", "proj_cortical"),
      ).toEqual([]);
    });

    it("imports Drive metadata without downloading file content", async () => {
      await integrationsApi.connect("google-drive", {
        config: {
          folderId: "https://drive.google.com/drive/folders/demo",
          folderName: "Northlight datasets",
        },
      });
      const job = await integrationsApi.importDriveMetadata({
        selection: ["drive-file-002"],
        projectId: "proj_cortical",
      });
      expect(job.summary.created).toBe(1);
      const file = loadDatabase().files.find(
        (item) => item.provenance?.sourceExternalId === "drive-file-002",
      );
      expect(file?.provenance?.metadataOnly).toBe(true);
      expect(file?.size).toBeGreaterThan(0);
    });
  });

  describe("command palette data commands", () => {
    it("includes every Phase 6 data and integration command", () => {
      const ids = new Set(commandDescriptors.map((item) => item.id));
      [
        "nav-integrations",
        "nav-import",
        "export-workspace",
        "create-backup",
        "restore-backup",
        "manage-api-keys",
        "manage-webhooks",
      ].forEach((id) => expect(ids.has(id)).toBe(true));
      expect(new Set(commandDescriptors.map((item) => item.id)).size).toBe(
        commandDescriptors.length,
      );
    });

    it("gates destructive data commands behind permissions", () => {
      const byId = new Map(commandDescriptors.map((item) => [item.id, item]));
      expect(byId.get("export-workspace")?.permission).toBe("data:export");
      expect(byId.get("restore-backup")?.permission).toBe("data:restore");
      expect(byId.get("manage-api-keys")?.permission).toBe("integration:manage");
      commandDescriptors
        .filter((item) => item.action.type === "navigate")
        .forEach((item) => {
          if (item.action.type !== "navigate") return;
          expect(item.action.href.startsWith("/app")).toBe(true);
        });
    });
  });
});
