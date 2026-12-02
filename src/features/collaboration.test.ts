import { beforeEach, describe, expect, it } from "vitest";
import {
  DEMO_DB_KEY,
  loadDatabase,
  saveDatabase,
} from "@/services/mock/storage";
import { sharingApi } from "@/features/sharing/api";
import { reviewsApi } from "@/features/reviews/api";
import { commentsApi } from "@/features/comments/api";
import { integrationsApi } from "@/features/integrations/api";
import {
  importApi,
  parseBibTeX,
  parseCSV,
  toImportRecords,
} from "@/features/import/api";
import { trashApi } from "@/features/trash/api";
import { membersApi } from "@/features/members/api";
import { projectsApi } from "@/features/projects/api";
import { libraryApi } from "@/features/library/api";

describe("Phase 4 collaboration and trust", () => {
  beforeEach(() => {
    window.localStorage.removeItem(DEMO_DB_KEY);
  });

  describe("sharing", () => {
    it("lists artifact access with the owner first", async () => {
      const shares = await sharingApi.listShares("project", "proj_cortical");
      expect(shares.length).toBeGreaterThan(1);
      expect(shares[0].role).toBe("owner");
      expect(shares.some((share) => share.personId === "person_arjun")).toBe(true);
    });

    it("adds access, prevents duplicates, and protects the last owner", async () => {
      const created = await sharingApi.createShare({
        artifactType: "project",
        artifactId: "proj_cortical",
        personId: "person_lena",
        role: "viewer",
      });
      expect(created.role).toBe("viewer");

      await expect(
        sharingApi.createShare({
          artifactType: "project",
          artifactId: "proj_cortical",
          personId: "person_lena",
          role: "editor",
        }),
      ).rejects.toThrow(/already has access/i);

      const owner = (await sharingApi.listShares("project", "proj_cortical")).find(
        (share) => share.role === "owner",
      );
      expect(owner).toBeTruthy();
      await expect(sharingApi.updateShare(owner!.id, "editor")).rejects.toThrow(
        /at least one owner/i,
      );
      await expect(sharingApi.removeShare(owner!.id)).rejects.toThrow(
        /at least one owner/i,
      );
    });

    it("creates pending demo invitations without sending email", async () => {
      const invitation = await sharingApi.createInvitation({
        artifactType: "notebook",
        artifactId: "nb_cortical_analysis",
        email: "New.Reviewer@Example.edu",
        role: "commenter",
      });
      expect(invitation.status).toBe("pending");
      expect(invitation.email).toBe("new.reviewer@example.edu");

      await expect(
        sharingApi.createInvitation({
          artifactType: "notebook",
          artifactId: "nb_cortical_analysis",
          email: "new.reviewer@example.edu",
          role: "viewer",
        }),
      ).rejects.toThrow(/already pending/i);

      await expect(
        sharingApi.createInvitation({
          artifactType: "notebook",
          artifactId: "nb_cortical_analysis",
          email: "not-an-email",
          role: "viewer",
        }),
      ).rejects.toThrow(/valid email/i);

      const pending = await sharingApi.listInvitations(
        "notebook",
        "nb_cortical_analysis",
      );
      expect(pending.some((item) => item.id === invitation.id)).toBe(true);
      await sharingApi.cancelInvitation(invitation.id);
      const afterCancel = await sharingApi.listInvitations(
        "notebook",
        "nb_cortical_analysis",
      );
      expect(
        afterCancel.find((item) => item.id === invitation.id)?.status,
      ).toBe("cancelled");
    });

    it("toggles a demo link with access and expiry", async () => {
      const expiresAt = new Date(Date.now() + 86_400_000).toISOString();
      const link = await sharingApi.upsertLink({
        artifactType: "experiment",
        artifactId: "exp_cortical_cohort_a",
        enabled: true,
        access: "comment",
        expiresAt,
      });
      expect(link.enabled).toBe(true);
      expect(link.access).toBe("comment");
      expect(link.token.startsWith("demo_share_")).toBe(true);

      const disabled = await sharingApi.upsertLink({
        artifactType: "experiment",
        artifactId: "exp_cortical_cohort_a",
        enabled: false,
        access: "view",
        expiresAt: null,
      });
      expect(disabled.id).toBe(link.id);
      expect(disabled.enabled).toBe(false);
      expect((await sharingApi.getLink("experiment", "exp_cortical_cohort_a"))?.enabled).toBe(
        false,
      );
    });
  });

  describe("reviews", () => {
    it("creates a review request and rejects self-review and duplicates", async () => {
      const review = await reviewsApi.create({
        artifactType: "experiment",
        artifactId: "exp_cortical_cohort_a",
        reviewerId: "person_arjun",
        message: "Please check the artifact rejection thresholds.",
      });
      expect(review.status).toBe("open");
      expect(review.reviewer.id).toBe("person_arjun");

      await expect(
        reviewsApi.create({
          artifactType: "experiment",
          artifactId: "exp_cortical_cohort_a",
          reviewerId: "person_arjun",
          message: "A second active request for the same reviewer.",
        }),
      ).rejects.toThrow(/already has an active review/i);

      await expect(
        reviewsApi.create({
          artifactType: "experiment",
          artifactId: "exp_cortical_cohort_a",
          reviewerId: "user_maya",
          message: "Reviewing my own work is not allowed.",
        }),
      ).rejects.toThrow(/self-review/i);
    });

    it("enforces the review lifecycle and records notifications", async () => {
      const dbBefore = loadDatabase();
      const notificationsBefore = dbBefore.notifications.length;

      await expect(reviewsApi.approve("review_experiment_batch4")).rejects.toThrow(
        /Cannot move/i,
      );

      const started = await reviewsApi.start("review_experiment_batch4");
      expect(started.status).toBe("in_review");

      const changes = await reviewsApi.requestChanges("review_experiment_batch4");
      expect(changes.status).toBe("changes_requested");
      expect(changes.completedAt).toBeTruthy();

      const reopened = await reviewsApi.reopen("review_experiment_batch4");
      expect(reopened.status).toBe("in_review");
      expect(reopened.completedAt).toBeNull();

      const approved = await reviewsApi.approve("review_experiment_batch4");
      expect(approved.status).toBe("approved");
      expect(approved.completedAt).toBeTruthy();

      const dbAfter = loadDatabase();
      expect(dbAfter.notifications.length).toBeGreaterThan(notificationsBefore);
      expect(
        dbAfter.activity.some((event) => event.category === "review"),
      ).toBe(true);
    });

    it("filters reviews into assigned, requested, and completed tabs", async () => {
      const reviews = await reviewsApi.list();
      expect(reviews.length).toBeGreaterThanOrEqual(4);
      expect(reviews.some((review) => review.status === "approved")).toBe(true);
      expect(
        reviews.some((review) => review.status === "changes_requested"),
      ).toBe(true);
    });
  });

  describe("comments", () => {
    it("anchors notebook comments to an entry and validates the range", async () => {
      const db = loadDatabase();
      const notebook = db.notebooks.find(
        (item) => item.id === "nb_cortical_analysis",
      );
      expect(notebook).toBeTruthy();
      const entry = notebook!.entries[0];

      const comment = await commentsApi.create({
        artifactType: "notebook",
        artifactId: notebook!.id,
        body: "This passage needs the cohort split called out.",
        anchor: { entryId: entry.id, from: 0, to: 12, quote: "Theta-gamma" },
      });
      expect(comment.anchor?.entryId).toBe(entry.id);

      await expect(
        commentsApi.create({
          artifactType: "notebook",
          artifactId: notebook!.id,
          body: "Missing entry anchor.",
          anchor: { entryId: "missing_entry", from: 0, to: 5, quote: "text" },
        }),
      ).rejects.toThrow(/entry no longer exists/i);

      await expect(
        commentsApi.create({
          artifactType: "notebook",
          artifactId: notebook!.id,
          body: "Invalid range.",
          anchor: { entryId: entry.id, from: 10, to: 10, quote: "text" },
        }),
      ).rejects.toThrow(/range is invalid/i);

      await expect(
        commentsApi.create({
          artifactType: "project",
          artifactId: "proj_cortical",
          body: "Projects do not support text anchors.",
          anchor: { entryId: entry.id, from: 0, to: 5, quote: "text" },
        }),
      ).rejects.toThrow(/only supported on notebook/i);
    });

    it("supports replies, resolve, reopen, and thread deletion", async () => {
      const root = await commentsApi.create({
        artifactType: "project",
        artifactId: "proj_cortical",
        body: "General project comment for the thread lifecycle test.",
      });
      const reply = await commentsApi.reply(root.id, "A reply in the same thread.");
      expect(reply.parentId).toBe(root.id);

      const resolved = await commentsApi.resolve(root.id);
      expect(resolved.resolved).toBe(true);
      await expect(commentsApi.resolve(reply.id)).rejects.toThrow(
        /thread, not an individual reply/i,
      );

      const reopened = await commentsApi.reopen(root.id);
      expect(reopened.resolved).toBe(false);

      await commentsApi.remove(root.id);
      const remaining = await commentsApi.listByArtifact("project", "proj_cortical");
      expect(remaining.some((item) => item.id === root.id)).toBe(false);
      expect(remaining.some((item) => item.id === reply.id)).toBe(false);
    });

    it("scopes graph-node comments by node id", async () => {
      const nodeComments = await commentsApi.listByArtifact(
        "graph_node",
        "hyp_cortical_theta",
      );
      expect(nodeComments.length).toBe(1);
      expect(nodeComments[0].artifactId).toBe("hyp_cortical_theta");

      const other = await commentsApi.listByArtifact(
        "graph_node",
        "exp_cortical_cohort_a",
      );
      expect(other.length).toBe(0);
    });
  });

  describe("integrations", () => {
    it("connects and disconnects a demo integration without OAuth", async () => {
      const connected = await integrationsApi.connectDemo("slack");
      expect(connected.status).toBe("connected");
      expect(connected.scopes.length).toBeGreaterThan(0);

      await expect(integrationsApi.connectDemo("slack")).rejects.toThrow(
        /already connected/i,
      );

      const updated = await integrationsApi.updateConfig("slack", {
        scopes: ["channels:read"],
      });
      expect(updated.scopes).toEqual(["channels:read"]);
      await expect(
        integrationsApi.updateConfig("slack", { scopes: [] }),
      ).rejects.toThrow(/at least one scope/i);

      await integrationsApi.disconnect("slack");
      expect(await integrationsApi.get("slack")).toBeNull();
    });

    it("creates a nonfunctional demo API key and never stores the token", async () => {
      const { record, token } = await integrationsApi.createDemoApiKey({
        name: "Analysis script",
        scopes: ["papers:read"],
      });
      expect(token.startsWith("demo_not_a_real_key_")).toBe(true);
      expect(record.prefix).toBe("demo_not_a_real_key");
      expect(record.lastFour).toBe(token.slice(-4));
      expect(JSON.stringify(record)).not.toContain(token);

      const keys = await integrationsApi.listApiKeys();
      expect(keys.some((key) => key.id === record.id)).toBe(true);
      expect(JSON.stringify(keys)).not.toContain(token);

      const revoked = await integrationsApi.revokeApiKey(record.id);
      expect(revoked.revokedAt).toBeTruthy();
      await expect(integrationsApi.revokeApiKey(record.id)).rejects.toThrow(
        /already revoked/i,
      );
    });

    it("validates webhooks and labels tests as simulated", async () => {
      await expect(
        integrationsApi.createWebhook({
          name: "Insecure",
          url: "http://example.com/hook",
          events: ["review.approved"],
          enabled: true,
        }),
      ).rejects.toThrow(/https/i);

      const webhook = await integrationsApi.createWebhook({
        name: "Review digest",
        url: "https://example.invalid/hooks/reviews",
        events: ["review.approved"],
        enabled: true,
      });
      const result = await integrationsApi.testWebhookDemo(webhook.id);
      expect(result.ok).toBe(true);
      expect(result.simulated).toBe(true);
      expect(result.webhook.lastTestResult).toBe("success");

      await integrationsApi.removeWebhook(webhook.id);
      const webhooks = await integrationsApi.listWebhooks();
      expect(webhooks.some((item) => item.id === webhook.id)).toBe(false);
    });
  });

  describe("import", () => {
    it("parses real BibTeX and CSV text", () => {
      const bib = parseBibTeX(`
        @article{chen2026,
          title = {Theta-gamma {coupling} in working memory},
          author = {Chen, Maya and Rao, Arjun},
          year = {2026},
          doi = {10.1234/phase4.bib}
        }
        @comment{ignored}
        @book{rao2025,
          title = "A {Nested} Title",
          year = 2025
        }
      `);
      expect(bib.errors).toEqual([]);
      expect(bib.records).toHaveLength(2);
      expect(bib.records[0].values.title).toBe(
        "Theta-gamma coupling in working memory",
      );
      expect(bib.records[0].values.author).toBe("Chen, Maya and Rao, Arjun");

      const csv = parseCSV(
        'Title,Authors,Year,Abstract\r\n"Commas, quotes",Maya Chen,2026,"Line one\nLine two"\r\n',
      );
      expect(csv.errors).toEqual([]);
      expect(csv.columns).toEqual(["Title", "Authors", "Year", "Abstract"]);
      expect(csv.records[0].values.Title).toBe("Commas, quotes");
      expect(csv.records[0].values.Abstract).toBe("Line one\nLine two");
    });

    it("validates required fields and duplicate DOIs", async () => {
      const validation = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: {
              Title: "Unique Phase 4 Import",
              DOI: "10.1234/phase4.unique",
            },
          },
          {
            sourceIndex: 1,
            values: { Title: "", DOI: "10.1234/phase4.unique" },
          },
          {
            sourceIndex: 2,
            values: { Title: "Duplicate DOI", DOI: "10.1234/phase4.unique" },
          },
        ],
        mapping: { title: "Title", doi: "DOI" },
        projectId: null,
      });
      expect(validation.summary.total).toBe(3);
      expect(validation.summary.invalid).toBe(1);
      expect(validation.summary.duplicates).toBe(1);
      expect(validation.summary.valid).toBe(1);
      expect(validation.warnings.length).toBeGreaterThan(0);
    });

    it("imports records and skips duplicates unless overwrite is confirmed", async () => {
      const firstValidation = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: {
              Title: "Phase 4 import target",
              DOI: "10.1234/phase4.import",
              Year: "2026",
            },
          },
        ],
        mapping: { title: "Title", doi: "DOI", year: "Year" },
        projectId: null,
      });
      const firstJob = await importApi.createImportJob({
        source: "bibtex",
        fileName: "phase4.bib",
        mapping: { title: "Title", doi: "DOI", year: "Year" },
        records: toImportRecords(firstValidation.records),
      });
      const firstSummary = await importApi.executeImport(firstJob.id);
      expect(firstSummary.imported).toBe(1);

      const libraryBefore = await libraryApi.list();
      const duplicateValidation = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: {
              Title: "Phase 4 import target (updated)",
              DOI: "10.1234/phase4.import",
            },
          },
        ],
        mapping: { title: "Title", doi: "DOI" },
        projectId: null,
      });
      expect(duplicateValidation.summary.duplicates).toBe(1);

      const skipJob = await importApi.createImportJob({
        source: "csv",
        fileName: "phase4.csv",
        mapping: { title: "Title", doi: "DOI" },
        records: toImportRecords(duplicateValidation.records),
      });
      const skipSummary = await importApi.executeImport(skipJob.id);
      expect(skipSummary.skipped).toBe(1);
      expect(skipSummary.imported).toBe(0);
      expect((await libraryApi.list()).length).toBe(libraryBefore.length);

      const overwriteValidation = await importApi.validateImport({
        records: [
          {
            sourceIndex: 0,
            values: {
              Title: "Phase 4 import target (updated)",
              DOI: "10.1234/phase4.import",
            },
          },
        ],
        mapping: { title: "Title", doi: "DOI" },
        projectId: null,
      });
      const overwriteJob = await importApi.createImportJob({
        source: "csv",
        fileName: "phase4-overwrite.csv",
        mapping: { title: "Title", doi: "DOI" },
        records: toImportRecords(overwriteValidation.records),
      });
      const overwriteSummary = await importApi.executeImport(overwriteJob.id, {
        overwriteDuplicates: true,
      });
      expect(overwriteSummary.imported).toBe(1);
      const updated = (await libraryApi.list()).find((paper) =>
        paper.doi.includes("phase4.import"),
      );
      expect(updated?.title).toBe("Phase 4 import target (updated)");

      const history = await importApi.listImportHistory();
      expect(history.some((job) => job.id === firstJob.id)).toBe(true);
    });
  });

  describe("trash", () => {
    it("soft deletes a project with relationships and restores it losslessly", async () => {
      const before = loadDatabase();
      const project = before.projects.find((item) => item.id === "proj_cortical");
      const taskIds = before.tasks
        .filter((task) => task.projectId === "proj_cortical")
        .map((task) => task.id);
      expect(project).toBeTruthy();
      expect(taskIds.length).toBeGreaterThan(0);

      await projectsApi.remove("proj_cortical");
      const trash = await trashApi.list();
      const item = trash.find(
        (entry) =>
          entry.artifactType === "project" &&
          entry.artifactId === "proj_cortical",
      );
      expect(item).toBeTruthy();
      expect((item!.related.tasks ?? []).length).toBe(taskIds.length);

      const afterDelete = loadDatabase();
      expect(afterDelete.projects.some((entry) => entry.id === "proj_cortical")).toBe(
        false,
      );
      expect(afterDelete.tasks.some((task) => taskIds.includes(task.id))).toBe(false);

      await trashApi.restore(item!.id);
      const restored = loadDatabase();
      expect(restored.projects.some((entry) => entry.id === "proj_cortical")).toBe(
        true,
      );
      expect(restored.tasks.filter((task) => taskIds.includes(task.id)).length).toBe(
        taskIds.length,
      );
      expect((await trashApi.list()).some((entry) => entry.id === item!.id)).toBe(
        false,
      );
    });

    it("restores papers, permanently deletes on confirmation, and cleans expired items", async () => {
      const paper = (await libraryApi.list())[0];
      await libraryApi.remove(paper.id);
      const trashItem = (await trashApi.list()).find(
        (item) => item.artifactId === paper.id,
      );
      expect(trashItem).toBeTruthy();

      await trashApi.restore(trashItem!.id);
      expect((await libraryApi.list()).some((item) => item.id === paper.id)).toBe(
        true,
      );

      await libraryApi.remove(paper.id);
      const secondItem = (await trashApi.list()).find(
        (item) => item.artifactId === paper.id,
      );
      await trashApi.removePermanently(secondItem!.id);
      await expect(trashApi.get(secondItem!.id)).rejects.toThrow(/not found/i);

      const db = loadDatabase();
      const expired = db.trash[0];
      db.trash = [
        { ...expired, id: "trash_expired_test", expiresAt: "2020-01-01T00:00:00.000Z" },
        ...db.trash,
      ];
      saveDatabase(db);
      const result = await trashApi.cleanupExpired();
      expect(result.removed).toBe(1);
      const afterCleanup = await trashApi.list();
      expect(afterCleanup.some((item) => item.id === "trash_expired_test")).toBe(
        false,
      );
    });

    it("does not create duplicate trash records for the same artifact", async () => {
      await projectsApi.remove("proj_cortical");
      await projectsApi.remove("proj_cortical");
      const items = (await trashApi.list()).filter(
        (item) =>
          item.artifactType === "project" && item.artifactId === "proj_cortical",
      );
      expect(items).toHaveLength(1);
    });
  });

  describe("members", () => {
    it("invites members, prevents duplicates, and manages pending invitations", async () => {
      const invitation = await membersApi.invite({
        email: "Phase4.Member@Example.edu",
        role: "editor",
      });
      expect(invitation.status).toBe("pending");
      expect(invitation.email).toBe("phase4.member@example.edu");

      await expect(
        membersApi.invite({ email: "phase4.member@example.edu", role: "viewer" }),
      ).rejects.toThrow(/already pending/i);
      await expect(
        membersApi.invite({
          email: "maya.chen@northlight.edu",
          role: "viewer",
        }),
      ).rejects.toThrow(/already belongs/i);

      const pending = await membersApi.listPendingInvitations();
      expect(pending.some((item) => item.id === invitation.id)).toBe(true);

      const resent = await membersApi.resendInvitationDemo(invitation.id);
      expect(resent.resendCount).toBe(1);
      expect(resent.lastSentAt).toBeTruthy();

      const cancelled = await membersApi.cancelInvitation(invitation.id);
      expect(cancelled.status).toBe("cancelled");
      const afterCancel = await membersApi.listPendingInvitations();
      expect(afterCancel.some((item) => item.id === invitation.id)).toBe(false);
    });

    it("changes roles and protects the last owner", async () => {
      const members = await membersApi.list();
      expect(members[0].role).toBe("owner");
      const arjun = members.find((member) => member.userId === "person_arjun");
      expect(arjun).toBeTruthy();

      const updated = await membersApi.updateRole(arjun!.id, "viewer");
      expect(updated.role).toBe("viewer");

      const currentOwner = members.find((member) => member.userId === "user_maya");
      expect(currentOwner).toBeTruthy();
      await expect(
        membersApi.updateRole(currentOwner!.id, "editor"),
      ).rejects.toThrow(/at least one owner/i);
      await expect(membersApi.remove(currentOwner!.id)).rejects.toThrow(
        /own membership/i,
      );
    });

    it("keeps workspaces isolated", async () => {
      const db = loadDatabase();
      db.members.push({
        ...db.members[0],
        id: "member_foreign",
        workspaceId: "ws_other",
        userId: "person_foreign",
        email: "foreign@example.org",
        name: "Foreign Member",
      });
      saveDatabase(db);

      const members = await membersApi.list();
      expect(members.some((member) => member.id === "member_foreign")).toBe(false);
      await expect(membersApi.get("member_foreign")).rejects.toThrow(/not found/i);
    });
  });
});
