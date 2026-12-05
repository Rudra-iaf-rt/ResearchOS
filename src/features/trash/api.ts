import type {
  CommentArtifactType,
  Experiment,
  Folder,
  GraphEdge,
  GraphNode,
  Hypothesis,
  Notebook,
  Paper,
  Project,
  ResearchDatabase,
  ResearchDecision,
  ResearchFile,
  ResearchSnapshot,
  ReviewRequest,
  Share,
  ShareArtifactType,
  ShareInvitation,
  ShareLink,
  Task,
  TrashArtifactType,
  TrashItem,
  TrashRelatedRecords,
} from "@/types";
import { uid } from "@/lib/format";
import { ValidationError, WorkspaceScopeError } from "@/lib/errors";
import { currentPerson, logActivity } from "@/services/domain/events";
import { mutateDb, readDb } from "@/services/transport";
import {
  assertActiveWorkspaceRecord,
  assertPermissionFor,
  assertWorkspace,
  getCollaborationContext,
  isActiveWorkspaceRecord,
} from "@/features/collaboration/access";

const RETENTION_DAYS = 30;
const DAY_MS = 24 * 60 * 60 * 1000;

const reviewTypes: ShareArtifactType[] = [
  "project",
  "notebook",
  "experiment",
  "decision",
];

function expiresFrom(deletedAt: string): string {
  return new Date(new Date(deletedAt).getTime() + RETENTION_DAYS * DAY_MS).toISOString();
}

function supportsReviewAndShare(type: TrashArtifactType): boolean {
  return (reviewTypes as string[]).includes(type);
}

function genericRelated(
  db: ResearchDatabase,
  type: TrashArtifactType,
  id: string,
): TrashRelatedRecords {
  const related: TrashRelatedRecords = {};
  if (supportsReviewAndShare(type)) {
    related.reviews = db.reviews.filter(
      (review) => review.artifactType === type && review.artifactId === id,
    );
    related.shares = db.shares.filter(
      (share) => share.artifactType === type && share.artifactId === id,
    );
    related.shareLinks = db.shareLinks.filter(
      (link) => link.artifactType === type && link.artifactId === id,
    );
    related.shareInvitations = db.shareInvitations.filter(
      (invitation) =>
        invitation.artifactType === type && invitation.artifactId === id,
    );
  }
  related.comments = db.comments.filter(
    (comment) =>
      comment.artifactType === (type as CommentArtifactType) &&
      comment.artifactId === id,
  );
  if (related.reviews?.length === 0) delete related.reviews;
  if (related.shares?.length === 0) delete related.shares;
  if (related.shareLinks?.length === 0) delete related.shareLinks;
  if (related.shareInvitations?.length === 0) delete related.shareInvitations;
  if (related.comments?.length === 0) delete related.comments;
  return related;
}

function removeRelated(
  db: ResearchDatabase,
  related: TrashRelatedRecords,
  artifactType: TrashArtifactType,
  artifactId: string,
) {
  const commentIds = new Set((related.comments ?? []).map((item) => item.id));
  const reviewIds = new Set((related.reviews ?? []).map((item) => item.id));
  const shareIds = new Set((related.shares ?? []).map((item) => item.id));
  const linkIds = new Set((related.shareLinks ?? []).map((item) => item.id));
  const inviteIds = new Set((related.shareInvitations ?? []).map((item) => item.id));
  db.comments = db.comments.filter((item) => !commentIds.has(item.id));
  db.reviews = db.reviews.filter((item) => !reviewIds.has(item.id));
  db.shares = db.shares.filter((item) => !shareIds.has(item.id));
  db.shareLinks = db.shareLinks.filter((item) => !linkIds.has(item.id));
  db.shareInvitations = db.shareInvitations.filter((item) => !inviteIds.has(item.id));
  // Defensive cleanup for records created between capture and removal.
  if (supportsReviewAndShare(artifactType)) {
    db.shares = db.shares.filter(
      (item) =>
        !(item.artifactType === artifactType && item.artifactId === artifactId),
    );
    db.shareLinks = db.shareLinks.filter(
      (item) =>
        !(item.artifactType === artifactType && item.artifactId === artifactId),
    );
    db.shareInvitations = db.shareInvitations.filter(
      (item) =>
        !(item.artifactType === artifactType && item.artifactId === artifactId),
    );
    db.reviews = db.reviews.filter(
      (item) =>
        !(item.artifactType === artifactType && item.artifactId === artifactId),
    );
  }
  db.comments = db.comments.filter(
    (item) =>
      !(
        item.artifactType === (artifactType as CommentArtifactType) &&
        item.artifactId === artifactId
      ),
  );
}

function trashActivity(
  db: ResearchDatabase,
  action: string,
  label: string,
  projectId: string | null,
  detail?: string,
) {
  logActivity(db, {
    category: "trash",
    action,
    target: label,
    detail,
    projectId,
  });
}

/**
 * Move one supported artifact into Trash. This is the single soft-delete path
 * used by existing remove APIs; it preserves the original record and every
 * owned relationship needed for a lossless restore.
 */
export function softDeleteArtifact(
  db: ResearchDatabase,
  artifactType: TrashArtifactType,
  artifactId: string,
): TrashItem | null {
  const existing = db.trash.find(
    (item) => item.artifactType === artifactType && item.artifactId === artifactId,
  );
  if (existing) return existing;

  let label = "";
  let projectId: string | null = null;
  let artifact: unknown = null;
  const related = genericRelated(db, artifactType, artifactId);

  switch (artifactType) {
    case "project": {
      const project = db.projects.find((item) => item.id === artifactId);
      if (!project) return null;
      label = project.title;
      projectId = project.id;
      artifact = structuredClone(project);

      const experiments: Experiment[] = db.experiments.filter(
        (item) => item.projectId === artifactId,
      );
      const hypotheses: Hypothesis[] = db.hypotheses.filter(
        (item) => item.projectId === artifactId,
      );
      const decisions: ResearchDecision[] = db.decisions.filter(
        (item) => item.projectId === artifactId,
      );
      const snapshots: ResearchSnapshot[] = db.snapshots.filter(
        (item) => item.projectId === artifactId,
      );
      const experimentIds = new Set(experiments.map((item) => item.id));
      const hypothesisIds = new Set(hypotheses.map((item) => item.id));
      const folders: Folder[] = db.folders.filter(
        (folder) => folder.projectId === artifactId,
      );

      // Records owned by the project move to Trash with it. Notebooks, papers,
      // files, and folders are shared library artifacts: they are unlinked, not
      // deleted, so another project or the library keeps using them.
      const deletedArtifactRefs: Array<{ type: CommentArtifactType; id: string }> = [
        { type: "project", id: artifactId },
        ...experiments.map((item) => ({
          type: "experiment" as CommentArtifactType,
          id: item.id,
        })),
        ...decisions.map((item) => ({
          type: "decision" as CommentArtifactType,
          id: item.id,
        })),
      ];
      const shareableRefs = deletedArtifactRefs.filter((ref) =>
        (reviewTypes as string[]).includes(ref.type),
      );

      related.experiments = experiments;
      related.runs = db.experimentRuns.filter(
        (run) => run.projectId === artifactId || experimentIds.has(run.experimentId),
      );
      related.hypotheses = hypotheses;
      related.evidence = db.evidence.filter((item) =>
        hypothesisIds.has(item.hypothesisId),
      );
      related.decisions = decisions;
      related.snapshots = snapshots;
      related.tasks = db.tasks.filter((task) => task.projectId === artifactId);
      related.milestones = db.milestones.filter(
        (milestone) => milestone.projectId === artifactId,
      );
      related.versions = db.versions.filter(
        (version) =>
          (version.artifactType === "project" && version.artifactId === artifactId) ||
          (version.artifactType === "experiment" &&
            experimentIds.has(version.artifactId)),
      );
      const graphNodes: GraphNode[] = db.graphNodes.filter(
        (node) => node.metadata?.projectId === artifactId,
      );
      const graphNodeIds = new Set(graphNodes.map((node) => node.id));
      const graphEdges: GraphEdge[] = db.graphEdges.filter(
        (edge) => graphNodeIds.has(edge.from) || graphNodeIds.has(edge.to),
      );
      related.graphNodes = graphNodes;
      related.graphEdges = graphEdges;
      related.projectLinks = {
        notebooks: db.notebooks
          .filter((notebook) => notebook.projectId === artifactId)
          .map((notebook) => ({ id: notebook.id, projectId: notebook.projectId })),
        papers: db.papers
          .filter((paper) => paper.projectId === artifactId)
          .map((paper) => ({ id: paper.id, projectId: paper.projectId })),
        files: db.files
          .filter((file) => file.projectId === artifactId)
          .map((file) => ({ id: file.id, projectId: file.projectId })),
        folders: folders.map((folder) => ({
          id: folder.id,
          projectId: folder.projectId ?? null,
        })),
      };
      related.comments = db.comments.filter((comment) =>
        deletedArtifactRefs.some(
          (ref) => ref.type === comment.artifactType && ref.id === comment.artifactId,
        ),
      );
      related.reviews = db.reviews.filter((review) =>
        shareableRefs.some(
          (ref) => ref.type === review.artifactType && ref.id === review.artifactId,
        ),
      );
      related.shares = db.shares.filter((share) =>
        shareableRefs.some(
          (ref) => ref.type === share.artifactType && ref.id === share.artifactId,
        ),
      );
      related.shareLinks = db.shareLinks.filter((link) =>
        shareableRefs.some(
          (ref) => ref.type === link.artifactType && ref.id === link.artifactId,
        ),
      );
      related.shareInvitations = db.shareInvitations.filter((invitation) =>
        shareableRefs.some(
          (ref) =>
            ref.type === invitation.artifactType &&
            ref.id === invitation.artifactId,
        ),
      );

      db.projects = db.projects.filter((item) => item.id !== artifactId);
      db.tasks = db.tasks.filter((task) => task.projectId !== artifactId);
      db.milestones = db.milestones.filter(
        (milestone) => milestone.projectId !== artifactId,
      );
      db.experiments = db.experiments.filter(
        (experiment) => experiment.projectId !== artifactId,
      );
      db.experimentRuns = db.experimentRuns.filter(
        (run) =>
          run.projectId !== artifactId && !experimentIds.has(run.experimentId),
      );
      db.hypotheses = db.hypotheses.filter(
        (hypothesis) => hypothesis.projectId !== artifactId,
      );
      db.evidence = db.evidence.filter(
        (item) => !hypothesisIds.has(item.hypothesisId),
      );
      db.decisions = db.decisions.filter(
        (decision) => decision.projectId !== artifactId,
      );
      db.snapshots = db.snapshots.filter(
        (snapshot) => snapshot.projectId !== artifactId,
      );
      db.versions = db.versions.filter(
        (version) =>
          !(
            (version.artifactType === "project" &&
              version.artifactId === artifactId) ||
            (version.artifactType === "experiment" &&
              experimentIds.has(version.artifactId))
          ),
      );
      db.graphNodes = db.graphNodes.filter(
        (node) => !graphNodeIds.has(node.id),
      );
      db.graphEdges = db.graphEdges.filter(
        (edge) => !graphNodeIds.has(edge.from) && !graphNodeIds.has(edge.to),
      );
      db.notebooks = db.notebooks.map((notebook) =>
        notebook.projectId === artifactId ? { ...notebook, projectId: null } : notebook,
      );
      db.papers = db.papers.map((paper) =>
        paper.projectId === artifactId ? { ...paper, projectId: null } : paper,
      );
      db.files = db.files.map((file) =>
        file.projectId === artifactId ? { ...file, projectId: null } : file,
      );
      db.folders = db.folders.map((folder) =>
        folder.projectId === artifactId ? { ...folder, projectId: null } : folder,
      );
      break;
    }
    case "notebook": {
      const notebook = db.notebooks.find((item) => item.id === artifactId);
      if (!notebook) return null;
      label = notebook.title;
      projectId = notebook.projectId;
      artifact = structuredClone(notebook);
      related.versions = db.versions.filter(
        (version) =>
          version.artifactType === "notebook" && version.artifactId === artifactId,
      );
      db.notebooks = db.notebooks.filter((item) => item.id !== artifactId);
      db.versions = db.versions.filter(
        (version) =>
          !(version.artifactType === "notebook" && version.artifactId === artifactId),
      );
      break;
    }
    case "experiment": {
      const experiment = db.experiments.find((item) => item.id === artifactId);
      if (!experiment) return null;
      label = experiment.title;
      projectId = experiment.projectId;
      artifact = structuredClone(experiment);
      related.runs = db.experimentRuns.filter(
        (run) => run.experimentId === artifactId,
      );
      related.versions = db.versions.filter(
        (version) =>
          version.artifactType === "experiment" && version.artifactId === artifactId,
      );
      related.decisionArtifacts = [];
      db.decisions.forEach((decision) => {
        decision.artifacts.forEach((ref) => {
          if (ref.type === "experiment" && ref.id === artifactId) {
            related.decisionArtifacts?.push({
              decisionId: decision.id,
              artifact: ref,
            });
          }
        });
      });
      if (related.decisionArtifacts.length === 0) delete related.decisionArtifacts;
      db.experiments = db.experiments.filter((item) => item.id !== artifactId);
      db.experimentRuns = db.experimentRuns.filter(
        (run) => run.experimentId !== artifactId,
      );
      db.versions = db.versions.filter(
        (version) =>
          !(version.artifactType === "experiment" && version.artifactId === artifactId),
      );
      db.decisions = db.decisions.map((decision) => ({
        ...decision,
        artifacts: decision.artifacts.filter(
          (ref) => !(ref.type === "experiment" && ref.id === artifactId),
        ),
      }));
      break;
    }
    case "decision": {
      const decision = db.decisions.find((item) => item.id === artifactId);
      if (!decision) return null;
      label = decision.title;
      projectId = decision.projectId;
      artifact = structuredClone(decision);
      db.decisions = db.decisions.filter((item) => item.id !== artifactId);
      break;
    }
    case "paper": {
      const paper = db.papers.find((item) => item.id === artifactId);
      if (!paper) return null;
      label = paper.title;
      projectId = paper.projectId;
      artifact = structuredClone(paper);
      db.papers = db.papers.filter((item) => item.id !== artifactId);
      break;
    }
    case "file": {
      const file = db.files.find((item) => item.id === artifactId);
      if (!file) return null;
      label = file.name;
      projectId = file.projectId;
      artifact = structuredClone(file);
      db.files = db.files.filter((item) => item.id !== artifactId);
      break;
    }
    case "task": {
      const task = db.tasks.find((item) => item.id === artifactId);
      if (!task) return null;
      label = task.title;
      projectId = task.projectId;
      artifact = structuredClone(task);
      const promotedSubtasks = db.tasks
        .filter((item) => item.parentTaskId === artifactId)
        .map((item) => ({ id: item.id, parentTaskId: item.parentTaskId ?? null }));
      if (promotedSubtasks.length > 0) {
        related.promotedSubtasks = promotedSubtasks;
      }
      db.tasks = db.tasks.filter((item) => item.id !== artifactId);
      db.tasks = db.tasks.map((item) =>
        item.parentTaskId === artifactId ? { ...item, parentTaskId: null } : item,
      );
      break;
    }
    case "hypothesis": {
      const hypothesis = db.hypotheses.find((item) => item.id === artifactId);
      if (!hypothesis) return null;
      label = hypothesis.statement;
      projectId = hypothesis.projectId;
      artifact = structuredClone(hypothesis);
      related.evidence = db.evidence.filter(
        (item) => item.hypothesisId === artifactId,
      );
      related.hypothesisExperimentLinks = db.experiments
        .filter((experiment) => experiment.hypothesisId === artifactId)
        .map((experiment) => ({
          experimentId: experiment.id,
          hypothesisId: experiment.hypothesisId,
        }));
      if (related.evidence.length === 0) delete related.evidence;
      if (related.hypothesisExperimentLinks.length === 0) {
        delete related.hypothesisExperimentLinks;
      }
      db.hypotheses = db.hypotheses.filter((item) => item.id !== artifactId);
      db.evidence = db.evidence.filter((item) => item.hypothesisId !== artifactId);
      db.experiments = db.experiments.map((experiment) =>
        experiment.hypothesisId === artifactId
          ? { ...experiment, hypothesisId: null }
          : experiment,
      );
      break;
    }
  }

  removeRelated(db, related, artifactType, artifactId);
  const now = new Date().toISOString();
  const item: TrashItem = {
    id: uid("trash"),
    workspaceId: db.workspace.id,
    artifactType,
    artifactId,
    label,
    projectId,
    deletedBy: currentPerson(db),
    deletedAt: now,
    expiresAt: expiresFrom(now),
    artifact,
    related,
  };
  db.trash.unshift(item);
  trashActivity(
    db,
    `moved a ${artifactType} to Trash`,
    label,
    projectId,
    "Restorable for 30 days.",
  );
  return item;
}

function assertRestorable(db: ResearchDatabase, item: TrashItem): void {
  assertWorkspace(db, item.workspaceId);
  const artifact = item.artifact as { id?: string; workspaceId?: string } | null;
  if (!artifact || typeof artifact !== "object") {
    throw new ValidationError(
      "This Trash item is missing its original record and cannot be restored.",
    );
  }
  if (!artifact.id || artifact.id !== item.artifactId) {
    throw new ValidationError(
      "This Trash item does not match its original record and cannot be restored.",
    );
  }
  if (artifact.workspaceId && artifact.workspaceId !== db.workspace.id) {
    throw new WorkspaceScopeError(
      "This Trash item belongs to a different workspace and cannot be restored here.",
    );
  }
  const groups: Array<[string, unknown]> = [
    ["tasks", item.related.tasks],
    ["milestones", item.related.milestones],
    ["versions", item.related.versions],
    ["runs", item.related.runs],
    ["comments", item.related.comments],
    ["reviews", item.related.reviews],
    ["shares", item.related.shares],
    ["shareLinks", item.related.shareLinks],
    ["shareInvitations", item.related.shareInvitations],
    ["experiments", item.related.experiments],
    ["hypotheses", item.related.hypotheses],
    ["evidence", item.related.evidence],
    ["decisions", item.related.decisions],
    ["snapshots", item.related.snapshots],
    ["graphNodes", item.related.graphNodes],
    ["graphEdges", item.related.graphEdges],
  ];
  groups.forEach(([label, value]) => {
    if (!Array.isArray(value)) return;
    value.forEach((entry) => {
      if (!entry || typeof entry !== "object") return;
      const workspaceId = (entry as { workspaceId?: string }).workspaceId;
      if (workspaceId && workspaceId !== db.workspace.id) {
        throw new WorkspaceScopeError(
          `A related ${label} record belongs to a different workspace.`,
        );
      }
    });
  });
}

function restoreItem(
  db: ResearchDatabase,
  item: TrashItem,
): { warnings: string[] } {
  const warnings: string[] = [];
  assertRestorable(db, item);
  const projectMissing =
    item.projectId !== null &&
    item.artifactType !== "project" &&
    !db.projects.some((project) => project.id === item.projectId);
  if (projectMissing) {
    warnings.push(
      "The original project no longer exists. The item was restored without a project.",
    );
  }
  const withProject = <T extends { projectId?: string | null }>(record: T): T => {
    if (!("projectId" in record)) return record;
    if (projectMissing) return { ...record, projectId: null };
    return record;
  };

  switch (item.artifactType) {
    case "project": {
      const project = item.artifact as Project;
      if (!db.projects.some((entry) => entry.id === project.id)) {
        db.projects.unshift({
          ...structuredClone(project),
          workspaceId: project.workspaceId ?? db.workspace.id,
        });
      }
      (item.related.tasks ?? []).forEach((task) => {
        if (!db.tasks.some((entry) => entry.id === task.id)) {
          db.tasks.push(structuredClone(task));
        }
      });
      (item.related.milestones ?? []).forEach((milestone) => {
        if (!db.milestones.some((entry) => entry.id === milestone.id)) {
          db.milestones.push(structuredClone(milestone));
        }
      });
      (item.related.experiments ?? []).forEach((experiment) => {
        if (!db.experiments.some((entry) => entry.id === experiment.id)) {
          db.experiments.push(structuredClone(experiment));
        }
      });
      (item.related.runs ?? []).forEach((run) => {
        if (!db.experimentRuns.some((entry) => entry.id === run.id)) {
          db.experimentRuns.push(structuredClone(run));
        }
      });
      (item.related.hypotheses ?? []).forEach((hypothesis) => {
        if (!db.hypotheses.some((entry) => entry.id === hypothesis.id)) {
          db.hypotheses.push(structuredClone(hypothesis));
        }
      });
      (item.related.evidence ?? []).forEach((evidence) => {
        if (!db.evidence.some((entry) => entry.id === evidence.id)) {
          db.evidence.push(structuredClone(evidence));
        }
      });
      (item.related.decisions ?? []).forEach((decision) => {
        if (!db.decisions.some((entry) => entry.id === decision.id)) {
          db.decisions.push(structuredClone(decision));
        }
      });
      (item.related.snapshots ?? []).forEach((snapshot) => {
        if (!db.snapshots.some((entry) => entry.id === snapshot.id)) {
          db.snapshots.push(structuredClone(snapshot));
        }
      });
      (item.related.versions ?? []).forEach((version) => {
        if (!db.versions.some((entry) => entry.id === version.id)) {
          db.versions.push(structuredClone(version));
        }
      });
      (item.related.graphNodes ?? []).forEach((node) => {
        if (!db.graphNodes.some((entry) => entry.id === node.id)) {
          db.graphNodes.push(structuredClone(node));
        }
      });
      (item.related.graphEdges ?? []).forEach((edge) => {
        if (!db.graphEdges.some((entry) => entry.id === edge.id)) {
          db.graphEdges.push(structuredClone(edge));
        }
      });
      const links = item.related.projectLinks;
      links?.notebooks.forEach((link) => {
        const notebook = db.notebooks.find((entry) => entry.id === link.id);
        if (!notebook) {
          warnings.push(`Notebook ${link.id} was not found.`);
        } else if (!notebook.projectId) {
          notebook.projectId = project.id;
        }
      });
      links?.papers.forEach((link) => {
        const paper = db.papers.find((entry) => entry.id === link.id);
        if (!paper) warnings.push(`Paper ${link.id} was not found.`);
        else if (!paper.projectId) paper.projectId = project.id;
      });
      links?.files.forEach((link) => {
        const file = db.files.find((entry) => entry.id === link.id);
        if (!file) warnings.push(`File ${link.id} was not found.`);
        else if (!file.projectId) file.projectId = project.id;
      });
      links?.folders?.forEach((link) => {
        const folder = db.folders.find((entry) => entry.id === link.id);
        if (!folder) warnings.push(`Folder ${link.id} was not found.`);
        else if (!folder.projectId) folder.projectId = project.id;
      });
      break;
    }
    case "notebook": {
      const notebook = withProject(item.artifact as Notebook);
      if (!db.notebooks.some((entry) => entry.id === notebook.id)) {
        db.notebooks.unshift(structuredClone(notebook));
      }
      (item.related.versions ?? []).forEach((version) => {
        if (!db.versions.some((entry) => entry.id === version.id)) {
          db.versions.push(structuredClone(version));
        }
      });
      break;
    }
    case "experiment": {
      const experiment = withProject(item.artifact as Experiment);
      if (!db.experiments.some((entry) => entry.id === experiment.id)) {
        db.experiments.unshift(structuredClone(experiment));
      }
      (item.related.runs ?? []).forEach((run) => {
        if (!db.experimentRuns.some((entry) => entry.id === run.id)) {
          db.experimentRuns.push(structuredClone(run));
        }
      });
      (item.related.versions ?? []).forEach((version) => {
        if (!db.versions.some((entry) => entry.id === version.id)) {
          db.versions.push(structuredClone(version));
        }
      });
      (item.related.decisionArtifacts ?? []).forEach((link) => {
        const decision = db.decisions.find((entry) => entry.id === link.decisionId);
        if (!decision) {
          warnings.push(`Decision ${link.decisionId} was not found.`);
          return;
        }
        if (
          !decision.artifacts.some(
            (ref) => ref.type === link.artifact.type && ref.id === link.artifact.id,
          )
        ) {
          decision.artifacts.push(structuredClone(link.artifact));
        }
      });
      break;
    }
    case "decision": {
      const decision = withProject(item.artifact as ResearchDecision);
      if (!db.decisions.some((entry) => entry.id === decision.id)) {
        db.decisions.unshift(structuredClone(decision));
      }
      break;
    }
    case "paper": {
      const paper = withProject(item.artifact as Paper);
      if (!db.papers.some((entry) => entry.id === paper.id)) {
        db.papers.unshift(structuredClone(paper));
      }
      break;
    }
    case "file": {
      const file = withProject(item.artifact as ResearchFile);
      if (!db.files.some((entry) => entry.id === file.id)) {
        db.files.unshift(structuredClone(file));
      }
      break;
    }
    case "task": {
      const task = withProject(item.artifact as Task);
      if (!db.tasks.some((entry) => entry.id === task.id)) {
        db.tasks.unshift(structuredClone(task));
      }
      (item.related.promotedSubtasks ?? []).forEach((link) => {
        const subtask = db.tasks.find((entry) => entry.id === link.id);
        if (!subtask) {
          warnings.push(`Subtask ${link.id} was not found.`);
        } else if (!subtask.parentTaskId) {
          subtask.parentTaskId = task.id;
        }
      });
      break;
    }
    case "hypothesis": {
      const hypothesis = withProject(item.artifact as Hypothesis);
      if (!db.hypotheses.some((entry) => entry.id === hypothesis.id)) {
        db.hypotheses.unshift(structuredClone(hypothesis));
      }
      (item.related.evidence ?? []).forEach((evidence) => {
        if (!db.evidence.some((entry) => entry.id === evidence.id)) {
          db.evidence.push(structuredClone(evidence));
        }
      });
      (item.related.hypothesisExperimentLinks ?? []).forEach((link) => {
        const experiment = db.experiments.find(
          (entry) => entry.id === link.experimentId,
        );
        if (!experiment) {
          warnings.push(`Experiment ${link.experimentId} was not found.`);
        } else if (!experiment.hypothesisId) {
          experiment.hypothesisId = hypothesis.id;
        }
      });
      break;
    }
  }

  (item.related.comments ?? []).forEach((comment) => {
    if (!db.comments.some((entry) => entry.id === comment.id)) {
      db.comments.push(structuredClone(comment));
    }
  });
  (item.related.reviews ?? []).forEach((review: ReviewRequest) => {
    if (!db.reviews.some((entry) => entry.id === review.id)) {
      db.reviews.push(structuredClone(review));
    }
  });
  (item.related.shares ?? []).forEach((share: Share) => {
    if (!db.shares.some((entry) => entry.id === share.id)) {
      db.shares.push(structuredClone(share));
    }
  });
  (item.related.shareLinks ?? []).forEach((link: ShareLink) => {
    if (!db.shareLinks.some((entry) => entry.id === link.id)) {
      db.shareLinks.push(structuredClone(link));
    }
  });
  (item.related.shareInvitations ?? []).forEach((invitation: ShareInvitation) => {
    if (!db.shareInvitations.some((entry) => entry.id === invitation.id)) {
      db.shareInvitations.push(structuredClone(invitation));
    }
  });

  db.trash = db.trash.filter((entry) => entry.id !== item.id);
  trashActivity(
    db,
    `restored a ${item.artifactType} from Trash`,
    item.label,
    item.projectId,
  );
  return { warnings };
}

export const trashApi = {
  list: (): Promise<TrashItem[]> =>
    readDb((db) =>
      db.trash
        .filter((item) => isActiveWorkspaceRecord(db, item))
        .sort((a, b) => b.deletedAt.localeCompare(a.deletedAt)),
    ),

  get: (id: string): Promise<TrashItem> =>
    readDb((db) => {
      const item = db.trash.find((entry) => entry.id === id);
      if (!item) throw new Error("Trash item not found");
      assertActiveWorkspaceRecord(db, item);
      return item;
    }),

  count: (): Promise<number> =>
    readDb(
      (db) =>
        db.trash.filter((item) => isActiveWorkspaceRecord(db, item)).length,
    ),

  restore: async (
    id: string,
  ): Promise<{ item: TrashItem; warnings: string[] }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    return mutateDb((db) => {
      const item = db.trash.find((entry) => entry.id === id);
      if (!item) throw new Error("Trash item not found");
      assertActiveWorkspaceRecord(db, item);
      const result = restoreItem(db, item);
      return { item, warnings: result.warnings };
    });
  },

  restoreMany: async (
    ids: string[],
  ): Promise<{ restored: number; warnings: string[] }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    return mutateDb((db) => {
      const warnings: string[] = [];
      let restored = 0;
      ids.forEach((id) => {
        const item = db.trash.find((entry) => entry.id === id);
        if (!item) return;
        assertActiveWorkspaceRecord(db, item);
        const result = restoreItem(db, item);
        warnings.push(...result.warnings);
        restored += 1;
      });
      return { restored, warnings };
    });
  },

  removePermanently: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:delete");
    return mutateDb((db) => {
      const item = db.trash.find((entry) => entry.id === id);
      if (!item) throw new Error("Trash item not found");
      assertActiveWorkspaceRecord(db, item);
      db.trash = db.trash.filter((entry) => entry.id !== id);
      trashActivity(
        db,
        `permanently deleted a ${item.artifactType}`,
        item.label,
        item.projectId,
        "This action cannot be undone.",
      );
      return { id };
    });
  },

  removeManyPermanently: async (
    ids: string[],
  ): Promise<{ removed: number }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:delete");
    return mutateDb((db) => {
      const idSet = new Set(ids);
      const items = db.trash.filter((item) => idSet.has(item.id));
      db.trash = db.trash.filter((item) => !idSet.has(item.id));
      items.forEach((item) => {
        trashActivity(
          db,
          `permanently deleted a ${item.artifactType}`,
          item.label,
          item.projectId,
          "Bulk permanent deletion.",
        );
      });
      return { removed: items.length };
    });
  },

  cleanupExpired: async (): Promise<{ removed: number }> => {
    return mutateDb((db) => {
      const now = new Date().toISOString();
      const expired = db.trash.filter(
        (item) =>
          item.workspaceId === db.workspace.id && item.expiresAt <= now,
      );
      if (expired.length === 0) return { removed: 0 };
      const expiredIds = new Set(expired.map((item) => item.id));
      db.trash = db.trash.filter((item) => !expiredIds.has(item.id));
      trashActivity(
        db,
        "cleaned up expired Trash items",
        `${expired.length} item${expired.length === 1 ? "" : "s"}`,
        null,
        "Items past the 30-day retention window were permanently deleted.",
      );
      return { removed: expired.length };
    });
  },
};

export const TRASH_RETENTION_DAYS = RETENTION_DAYS;
