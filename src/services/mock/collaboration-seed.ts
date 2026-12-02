import { subDays, subHours } from "date-fns";
import type {
  Comment,
  DemoApiKey,
  Experiment,
  ImportJob,
  IntegrationConnection,
  MemberInvitation,
  Notebook,
  Person,
  ResearchDecision,
  ReviewRequest,
  Share,
  ShareInvitation,
  ShareLink,
  TrashItem,
  UserProfile,
  WebhookConfig,
  WorkspaceMember,
} from "@/types";

const iso = (date: Date) => date.toISOString();
const daysAgo = (days: number) => iso(subDays(new Date(), days));
const hoursAgo = (hours: number) => iso(subHours(new Date(), hours));

export interface CollaborationSeedInput {
  user: UserProfile;
  workspaceId: string;
  people: Person[];
  notebooks: Notebook[];
  experiments: Experiment[];
  decisions: ResearchDecision[];
}

export interface CollaborationSeed {
  shares: Share[];
  shareLinks: ShareLink[];
  shareInvitations: ShareInvitation[];
  reviews: ReviewRequest[];
  comments: Comment[];
  integrations: IntegrationConnection[];
  apiKeys: DemoApiKey[];
  webhooks: WebhookConfig[];
  importJobs: ImportJob[];
  trash: TrashItem[];
  members: WorkspaceMember[];
  memberInvitations: MemberInvitation[];
}

const memberRoles: Record<string, { role: WorkspaceMember["role"]; email: string }> = {
  person_maya: { role: "owner", email: "maya.chen@northlight.edu" },
  person_arjun: { role: "editor", email: "arjun.rao@northlight.edu" },
  person_lena: { role: "editor", email: "lena.fischer@northlight.edu" },
  person_priya: { role: "commenter", email: "priya.nair@northlight.edu" },
  person_tomas: { role: "viewer", email: "tomas.alvarez@northlight.edu" },
  person_samuel: { role: "viewer", email: "samuel.okafor@northlight.edu" },
};

function personToMember(user: UserProfile): WorkspaceMember {
  return {
    id: `member_${user.id}`,
    workspaceId: "ws_northlight",
    userId: user.id,
    name: user.name,
    email: user.email,
    initials: user.initials,
    role: "owner",
    joinedAt: daysAgo(420),
    status: "active",
    avatarColor: user.avatarColor,
  };
}

/**
 * Phase 4 seed data.
 *
 * Every record is local and simulated. Seeded reviewers, invitations,
 * integrations, and comments exist so the collaboration surfaces are
 * demonstrable without a backend or real user accounts.
 */
export function createSeedCollaboration(
  input: CollaborationSeedInput,
): CollaborationSeed {
  const workspaceId = input.workspaceId;
  const peopleById = new Map(input.people.map((person) => [person.id, person]));
  const maya: Person = {
    id: input.user.id,
    name: input.user.name,
    initials: input.user.initials,
    role: input.user.role,
    color: input.user.avatarColor,
  };
  peopleById.set(maya.id, maya);

  const person = (id: string): Person => {
    const found = peopleById.get(id);
    if (!found) throw new Error(`Missing seed person: ${id}`);
    return found;
  };

  const members: WorkspaceMember[] = [
    personToMember(input.user),
    ...input.people
      .filter((item) => item.id !== maya.id && item.id !== "person_maya")
      .map((item) => {
        const meta = memberRoles[item.id] ?? {
          role: "viewer" as const,
          email: `${item.id.replace("person_", "")}@northlight.edu`,
        };
        return {
          id: `member_${item.id}`,
          workspaceId,
          userId: item.id,
          name: item.name,
          email: meta.email,
          initials: item.initials,
          role: meta.role,
          joinedAt: daysAgo(180 + (item.name.length % 90)),
          status: "active" as const,
          avatarColor: item.color,
        };
      }),
  ];

  const emailFor = (personId: string) =>
    members.find((member) => member.userId === personId)?.email;

  const share = (
    artifactType: Share["artifactType"],
    artifactId: string,
    personId: string,
    role: Share["role"],
    createdDaysAgo: number,
  ): Share => ({
    id: `share_${artifactType}_${artifactId}_${personId}`,
    workspaceId,
    artifactType,
    artifactId,
    personId,
    person: person(personId),
    email: emailFor(personId),
    role,
    invitedBy: maya.id,
    createdAt: daysAgo(createdDaysAgo),
    updatedAt: daysAgo(createdDaysAgo),
  });

  const notebook = input.notebooks.find((item) => item.id === "nb_cortical_analysis");
  const decision = input.decisions.find((item) => item.id === "dec_ica_components");

  const shares: Share[] = [
    share("project", "proj_cortical", maya.id, "owner", 140),
    share("project", "proj_cortical", "person_arjun", "editor", 120),
    share("project", "proj_cortical", "person_priya", "commenter", 90),
    share("notebook", "nb_cortical_analysis", maya.id, "owner", 34),
    share("notebook", "nb_cortical_analysis", "person_arjun", "editor", 30),
    share("experiment", "exp_cortical_cohort_a", maya.id, "owner", 60),
    share("experiment", "exp_cortical_cohort_a", "person_arjun", "editor", 54),
    share("decision", "dec_ica_components", maya.id, "owner", 40),
    share("decision", "dec_ica_components", "person_lena", "viewer", 38),
  ];

  const shareLinks: ShareLink[] = [
    {
      id: "link_nb_cortical_analysis",
      workspaceId,
      artifactType: "notebook",
      artifactId: "nb_cortical_analysis",
      enabled: true,
      access: "view",
      token: "demo_share_nb_cortical_analysis",
      expiresAt: null,
      createdAt: daysAgo(12),
      updatedAt: daysAgo(12),
    },
  ];

  const shareInvitations: ShareInvitation[] = [
    {
      id: "share_invite_guest",
      workspaceId,
      artifactType: "project",
      artifactId: "proj_cortical",
      email: "guest.researcher@example.edu",
      role: "viewer",
      status: "pending",
      invitedBy: maya.id,
      createdAt: daysAgo(4),
      updatedAt: daysAgo(4),
    },
  ];

  const reviews: ReviewRequest[] = [
    {
      id: "review_cortical_qc",
      workspaceId,
      artifactType: "notebook",
      artifactId: "nb_cortical_analysis",
      artifactLabel: notebook?.title ?? "Theta-gamma coupling analysis log",
      projectId: "proj_cortical",
      requester: person(maya.id),
      reviewer: person("person_arjun"),
      message:
        "Please check the cohort B quality-control section before I circulate the methods draft.",
      dueDate: daysAgo(-3),
      status: "in_review",
      createdAt: daysAgo(5),
      updatedAt: hoursAgo(6),
      completedAt: null,
    },
    {
      id: "review_experiment_batch4",
      workspaceId,
      artifactType: "experiment",
      artifactId: "exp_catalysts_batch4",
      artifactLabel: "Batch 4 photocatalytic screening",
      projectId: "proj_catalysts",
      requester: person("person_lena"),
      reviewer: person(maya.id),
      message: "Could you review the parameter choices and the blank-correction note?",
      dueDate: daysAgo(-6),
      status: "open",
      createdAt: daysAgo(2),
      updatedAt: daysAgo(2),
      completedAt: null,
    },
    {
      id: "review_decision_ica",
      workspaceId,
      artifactType: "decision",
      artifactId: "dec_ica_components",
      artifactLabel: decision?.title ?? "Use 30 ICA components for cohort analyses",
      projectId: "proj_cortical",
      requester: person("person_lena"),
      reviewer: person(maya.id),
      message: "Documenting the ICA threshold decision for the methods section.",
      dueDate: null,
      status: "approved",
      createdAt: daysAgo(18),
      updatedAt: daysAgo(15),
      completedAt: daysAgo(15),
    },
    {
      id: "review_heat_protocol",
      workspaceId,
      artifactType: "notebook",
      artifactId: "nb_heat_protocol",
      artifactLabel: "Heat mapping protocol & calibration notes",
      projectId: "proj_heat",
      requester: person(maya.id),
      reviewer: person("person_lena"),
      message: "Please check the sensor calibration steps before field week.",
      dueDate: daysAgo(2),
      status: "changes_requested",
      createdAt: daysAgo(11),
      updatedAt: daysAgo(7),
      completedAt: daysAgo(7),
    },
  ];

  const comments: Comment[] = [
    {
      id: "comment_review_1",
      workspaceId,
      artifactType: "review",
      artifactId: "review_cortical_qc",
      parentId: null,
      author: person("person_arjun"),
      body:
        "The exclusion count looks right. Please add the bridging rejection rule to the methods note.",
      anchor: null,
      resolved: false,
      resolvedBy: null,
      resolvedAt: null,
      createdAt: hoursAgo(5),
      updatedAt: hoursAgo(5),
    },
    {
      id: "comment_review_1_reply",
      workspaceId,
      artifactType: "review",
      artifactId: "review_cortical_qc",
      parentId: "comment_review_1",
      author: person(maya.id),
      body: "Added it under the ICA decision heading. Thank you.",
      anchor: null,
      resolved: false,
      resolvedBy: null,
      resolvedAt: null,
      createdAt: hoursAgo(3),
      updatedAt: hoursAgo(3),
    },
    {
      id: "comment_graph_theta",
      workspaceId,
      artifactType: "graph_node",
      artifactId: "hyp_cortical_theta",
      parentId: null,
      author: person("person_priya"),
      body:
        "The supported status depends on cohort B. Keep this comment with the node so the caveat travels with it.",
      anchor: null,
      resolved: false,
      resolvedBy: null,
      resolvedAt: null,
      createdAt: daysAgo(1),
      updatedAt: daysAgo(1),
    },
  ];

  const integrations: IntegrationConnection[] = [
    {
      id: "connection_zotero",
      workspaceId,
      integrationId: "zotero",
      status: "connected",
      accountLabel: "maya.chen@northlight.edu",
      scopes: ["library:read", "collections:read"],
      connectedAt: daysAgo(22),
      connectedBy: maya.id,
    },
    {
      id: "connection_orcid",
      workspaceId,
      integrationId: "orcid",
      status: "connected",
      accountLabel: "0000-0002-1825-0097",
      scopes: ["profile:read", "works:read"],
      connectedAt: daysAgo(64),
      connectedBy: maya.id,
    },
  ];

  const apiKeys: DemoApiKey[] = [];

  const webhooks: WebhookConfig[] = [
    {
      id: "webhook_lab_digest",
      workspaceId,
      name: "Lab digest (demo)",
      url: "https://example.invalid/hooks/researchos-digest",
      events: ["review.approved", "import.completed"],
      enabled: false,
      createdAt: daysAgo(16),
      updatedAt: daysAgo(16),
      lastTestedAt: null,
      lastTestResult: null,
    },
  ];

  const importJobs: ImportJob[] = [
    {
      id: "import_seed_zotero",
      workspaceId,
      source: "zotero",
      fileName: "zotero-demo-library.json",
      status: "completed",
      mapping: {
        title: "title",
        authors: "authors",
        year: "year",
        doi: "doi",
        abstract: "abstract",
        tags: "tags",
      },
      records: [],
      summary: {
        total: 4,
        valid: 4,
        invalid: 0,
        duplicates: 1,
        imported: 3,
        skipped: 1,
        failed: 0,
      },
      createdBy: maya.id,
      createdAt: daysAgo(9),
      completedAt: daysAgo(9),
      overwriteDuplicates: false,
    },
  ];

  const trash: TrashItem[] = [
    {
      id: "trash_seed_paper",
      workspaceId,
      artifactType: "paper",
      artifactId: "paper_legacy_export",
      label: "Legacy reference export (demo)",
      projectId: null,
      deletedBy: person(maya.id),
      deletedAt: daysAgo(3),
      expiresAt: daysAgo(-27),
      artifact: {
        id: "paper_legacy_export",
        title: "Legacy reference export (demo)",
        authors: ["Unknown"],
        year: 2019,
        journal: "Imported record",
        doi: "",
        abstract: "A demo record placed in Trash to show recovery.",
        tags: ["demo"],
        projectId: null,
        readStatus: "unread",
        favorite: false,
        citations: 0,
        addedAt: daysAgo(90),
        notes: "Seeded Trash example. Restore reinserts this record.",
      },
      related: {},
    },
  ];

  const memberInvitations: MemberInvitation[] = [
    {
      id: "member_invite_demo",
      workspaceId,
      email: "new.researcher@example.edu",
      role: "commenter",
      status: "pending",
      invitedBy: maya.id,
      createdAt: daysAgo(6),
      updatedAt: daysAgo(6),
      resendCount: 0,
      lastSentAt: null,
    },
  ];

  return {
    shares,
    shareLinks,
    shareInvitations,
    reviews,
    comments,
    integrations,
    apiKeys,
    webhooks,
    importJobs,
    trash,
    members,
    memberInvitations,
  };
}
