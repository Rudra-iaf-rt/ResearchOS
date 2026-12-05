import type {
  ArtifactType,
  EvidenceStance,
  HypothesisEvidence,
} from "@/types";
import { uid } from "@/lib/format";
import { resolveArtifact } from "@/features/artifacts/lib";
import { logActivity, pushNotification } from "@/services/domain/events";
import { transport } from "@/services/transport";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";

export interface EvidenceInput {
  stance: EvidenceStance;
  description: string;
  artifactType?: ArtifactType | null;
  artifactId?: string | null;
}

export const evidenceApi = {
  list: (hypothesisId: string) =>
    transport.read((db) =>
      db.evidence
        .filter(
          (item) =>
            item.hypothesisId === hypothesisId && isActiveWorkspaceRecord(db, item),
        )
        .sort((a, b) => a.createdAt.localeCompare(b.createdAt)),
    ),

  listAll: () =>
    transport.read((db) =>
      db.evidence.filter((item) => isActiveWorkspaceRecord(db, item)),
    ),

  create: (hypothesisId: string, input: EvidenceInput) =>
    mutateAuthorized("artifact:write", (db) => {
      const hypothesis = db.hypotheses.find((item) => item.id === hypothesisId);
      if (!hypothesis) throw new Error("Hypothesis not found");
      assertActiveWorkspaceRecord(db, hypothesis);
      const artifact = resolveArtifact(db, input.artifactType, input.artifactId);
      if (input.artifactId && !artifact) {
        throw new Error("The linked artifact is no longer available");
      }
      const now = new Date().toISOString();
      const evidence: HypothesisEvidence = {
        id: uid("ev"),
        workspaceId: db.workspace.id,
        hypothesisId,
        stance: input.stance,
        description: input.description.trim(),
        artifact,
        createdBy: db.user.id,
        createdAt: now,
        updatedAt: now,
      };
      db.evidence.push(evidence);
      logActivity(db, {
        category: "hypothesis",
        action:
          input.stance === "supports"
            ? "added supporting evidence"
            : input.stance === "contradicts"
              ? "added contradicting evidence"
              : "added neutral evidence",
        target: hypothesis.statement,
        detail: evidence.description,
        projectId: hypothesis.projectId,
        artifact,
      });
      pushNotification(db, {
        kind: "system",
        title: "Evidence recorded",
        description: `${input.stance === "supports" ? "Supporting" : input.stance === "contradicts" ? "Contradicting" : "Neutral"} evidence was added to “${hypothesis.statement}”.`,
        href: "/app/hypotheses",
      });
      return evidence;
    }),

  remove: (evidenceId: string) =>
    mutateAuthorized("artifact:delete", (db) => {
      const evidence = db.evidence.find((item) => item.id === evidenceId);
      if (!evidence) throw new Error("Evidence not found");
      assertActiveWorkspaceRecord(db, evidence);
      const hypothesis = db.hypotheses.find((item) => item.id === evidence.hypothesisId);
      db.evidence = db.evidence.filter((item) => item.id !== evidenceId);
      if (hypothesis) {
        logActivity(db, {
          category: "hypothesis",
          action: "removed evidence",
          target: hypothesis.statement,
          detail: evidence.description,
          projectId: hypothesis.projectId,
        });
      }
      return { id: evidenceId };
    }),
};
