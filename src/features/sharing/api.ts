import type {
  Person,
  ResearchDatabase,
  Share,
  ShareArtifactType,
  ShareInvitation,
  ShareLink,
  ShareLinkAccess,
  ShareRole,
} from "@/types";
import { uid } from "@/lib/format";
import {
  currentPerson,
  logActivity,
  mutateDb,
  pushNotification,
  readDb,
} from "@/services/mock/client";
import {
  assertPermissionFor,
  assertWorkspace,
  getCollaborationContext,
  isShareRole,
  isValidEmail,
  normalizeEmail,
  personEmail,
  resolveShareArtifact,
  shareRoleMeta,
} from "@/features/collaboration/access";

export interface ShareInput {
  artifactType: ShareArtifactType;
  artifactId: string;
  personId: string;
  role: ShareRole;
}

export interface ShareInvitationInput {
  artifactType: ShareArtifactType;
  artifactId: string;
  email: string;
  role: ShareRole;
}

export interface ShareLinkInput {
  artifactType: ShareArtifactType;
  artifactId: string;
  enabled: boolean;
  access: ShareLinkAccess;
  expiresAt: string | null;
}

function findPerson(db: ResearchDatabase, personId: string): Person {
  const member = db.members.find(
    (item) => item.workspaceId === db.workspace.id && item.userId === personId,
  );
  if (member) {
    return {
      id: member.userId,
      name: member.name,
      initials: member.initials,
      role: shareRoleMeta[member.role].label,
      color: member.avatarColor,
    };
  }
  const directoryPerson =
    db.projects.flatMap((project) => [project.owner, ...project.members]).find(
      (item) => item.id === personId,
    ) ??
    db.activity.find((event) => event.actor.id === personId)?.actor ??
    (db.user.id === personId ? currentPerson(db) : undefined);
  if (!directoryPerson) throw new Error("Choose a workspace member");
  return directoryPerson;
}

function artifactOwnerPersonId(
  db: ResearchDatabase,
  artifactType: ShareArtifactType,
  artifactId: string,
): string {
  if (artifactType === "project") {
    const project = db.projects.find((item) => item.id === artifactId);
    if (!project) throw new Error("Project not found");
    return project.owner.id;
  }
  if (artifactType === "notebook") {
    const notebook = db.notebooks.find((item) => item.id === artifactId);
    if (!notebook) throw new Error("Notebook not found");
    return notebook.author.id;
  }
  if (artifactType === "experiment") {
    const experiment = db.experiments.find((item) => item.id === artifactId);
    if (!experiment) throw new Error("Experiment not found");
    return experiment.owner.id;
  }
  const decision = db.decisions.find((item) => item.id === artifactId);
  if (!decision) throw new Error("Decision not found");
  return decision.owner.id;
}

function ensureOwnerShare(
  db: ResearchDatabase,
  artifactType: ShareArtifactType,
  artifactId: string,
): void {
  resolveShareArtifact(db, artifactType, artifactId);
  const ownerId = artifactOwnerPersonId(db, artifactType, artifactId);
  const hasOwner = db.shares.some(
    (item) =>
      item.workspaceId === db.workspace.id &&
      item.artifactType === artifactType &&
      item.artifactId === artifactId &&
      item.role === "owner",
  );
  if (hasOwner) return;
  const now = new Date().toISOString();
  db.shares.push({
    id: uid("share"),
    workspaceId: db.workspace.id,
    artifactType,
    artifactId,
    personId: ownerId,
    person: findPerson(db, ownerId),
    email: personEmail(db, ownerId),
    role: "owner",
    invitedBy: db.user.id,
    createdAt: now,
    updatedAt: now,
  });
}

function countOwners(
  db: ResearchDatabase,
  artifactType: ShareArtifactType,
  artifactId: string,
): number {
  return db.shares.filter(
    (item) =>
      item.artifactType === artifactType &&
      item.artifactId === artifactId &&
      item.role === "owner",
  ).length;
}

export const sharingApi = {
  /**
   * List artifact access. A missing owner share is materialized once so the
   * dialog always shows the real owner without inventing a second role system.
   */
  listShares: async (
    artifactType: ShareArtifactType,
    artifactId: string,
  ): Promise<Share[]> => {
    return mutateDb((db) => {
      ensureOwnerShare(db, artifactType, artifactId);
      return db.shares
        .filter(
          (item) =>
            item.workspaceId === db.workspace.id &&
            item.artifactType === artifactType &&
            item.artifactId === artifactId,
        )
        .map((item) => ({ ...item, email: item.email ?? personEmail(db, item.personId) }))
        .sort((a, b) => {
          if (a.role === "owner" && b.role !== "owner") return -1;
          if (b.role === "owner" && a.role !== "owner") return 1;
          return a.person.name.localeCompare(b.person.name);
        });
    });
  },

  getShare: (id: string) =>
    readDb((db) => {
      const share = db.shares.find((item) => item.id === id);
      if (!share) throw new Error("Share not found");
      return share;
    }),

  createShare: async (input: ShareInput): Promise<Share> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    if (!isShareRole(input.role)) throw new Error("Choose a valid access role");
    return mutateDb((db) => {
      assertWorkspace(db, db.workspace.id);
      resolveShareArtifact(db, input.artifactType, input.artifactId);
      const duplicate = db.shares.find(
        (item) =>
          item.artifactType === input.artifactType &&
          item.artifactId === input.artifactId &&
          item.personId === input.personId,
      );
      if (duplicate) throw new Error("This person already has access");
      const now = new Date().toISOString();
      const share: Share = {
        id: uid("share"),
        workspaceId: db.workspace.id,
        artifactType: input.artifactType,
        artifactId: input.artifactId,
        personId: input.personId,
        person: findPerson(db, input.personId),
        email: personEmail(db, input.personId),
        role: input.role,
        invitedBy: db.user.id,
        createdAt: now,
        updatedAt: now,
      };
      db.shares.unshift(share);
      const artifact = resolveShareArtifact(db, input.artifactType, input.artifactId);
      logActivity(db, {
        category: "share",
        action: "gave access to an artifact",
        target: artifact.label,
        detail: `${share.person.name} · ${shareRoleMeta[share.role].label}`,
        projectId: artifact.projectId,
      });
      return share;
    });
  },

  updateShare: async (id: string, role: ShareRole): Promise<Share> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    if (!isShareRole(role)) throw new Error("Choose a valid access role");
    return mutateDb((db) => {
      const share = db.shares.find((item) => item.id === id);
      if (!share) throw new Error("Share not found");
      assertWorkspace(db, share.workspaceId);
      if (
        share.role === "owner" &&
        role !== "owner" &&
        countOwners(db, share.artifactType, share.artifactId) <= 1
      ) {
        throw new Error("Keep at least one owner on this artifact");
      }
      const previous = share.role;
      share.role = role;
      share.updatedAt = new Date().toISOString();
      const artifact = resolveShareArtifact(db, share.artifactType, share.artifactId);
      logActivity(db, {
        category: "share",
        action: "changed artifact access",
        target: artifact.label,
        detail: `${share.person.name}: ${shareRoleMeta[previous].label} → ${shareRoleMeta[role].label}`,
        projectId: artifact.projectId,
      });
      return share;
    });
  },

  removeShare: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    return mutateDb((db) => {
      const share = db.shares.find((item) => item.id === id);
      if (!share) throw new Error("Share not found");
      assertWorkspace(db, share.workspaceId);
      if (
        share.role === "owner" &&
        countOwners(db, share.artifactType, share.artifactId) <= 1
      ) {
        throw new Error("An artifact must keep at least one owner");
      }
      db.shares = db.shares.filter((item) => item.id !== id);
      const artifact = resolveShareArtifact(db, share.artifactType, share.artifactId);
      logActivity(db, {
        category: "share",
        action: "removed artifact access",
        target: artifact.label,
        detail: share.person.name,
        projectId: artifact.projectId,
      });
      return { id };
    });
  },

  listInvitations: (
    artifactType: ShareArtifactType,
    artifactId: string,
  ): Promise<ShareInvitation[]> =>
    readDb((db) =>
      db.shareInvitations
        .filter(
          (item) =>
            item.workspaceId === db.workspace.id &&
            item.artifactType === artifactType &&
            item.artifactId === artifactId,
        )
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  createInvitation: async (
    input: ShareInvitationInput,
  ): Promise<ShareInvitation> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    const email = normalizeEmail(input.email);
    if (!isValidEmail(email)) throw new Error("Enter a valid email address");
    if (!isShareRole(input.role)) throw new Error("Choose a valid access role");
    return mutateDb((db) => {
      assertWorkspace(db, db.workspace.id);
      resolveShareArtifact(db, input.artifactType, input.artifactId);
      const existingInvitation = db.shareInvitations.find(
        (item) =>
          item.artifactType === input.artifactType &&
          item.artifactId === input.artifactId &&
          item.status === "pending" &&
          normalizeEmail(item.email) === email,
      );
      if (existingInvitation) {
        throw new Error("An invitation for this email is already pending");
      }
      const member = db.members.find(
        (item) =>
          item.workspaceId === db.workspace.id &&
          normalizeEmail(item.email) === email &&
          item.status === "active",
      );
      if (member) {
        const alreadyShared = db.shares.some(
          (item) =>
            item.artifactType === input.artifactType &&
            item.artifactId === input.artifactId &&
            item.personId === member.userId,
        );
        if (alreadyShared) throw new Error("This person already has access");
      }
      const now = new Date().toISOString();
      const invitation: ShareInvitation = {
        id: uid("share_invite"),
        workspaceId: db.workspace.id,
        artifactType: input.artifactType,
        artifactId: input.artifactId,
        email,
        role: input.role,
        status: "pending",
        invitedBy: db.user.id,
        createdAt: now,
        updatedAt: now,
      };
      db.shareInvitations.unshift(invitation);
      const artifact = resolveShareArtifact(db, input.artifactType, input.artifactId);
      logActivity(db, {
        category: "share",
        action: "invited a collaborator",
        target: artifact.label,
        detail: `${email} · demo invitation (not emailed)`,
        projectId: artifact.projectId,
      });
      pushNotification(db, {
        kind: "share",
        title: "Demo invitation created",
        description: `${email} was invited to ${artifact.label}. No email was sent.`,
        href: artifact.href,
      });
      return invitation;
    });
  },

  cancelInvitation: async (id: string): Promise<ShareInvitation> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    return mutateDb((db) => {
      const invitation = db.shareInvitations.find((item) => item.id === id);
      if (!invitation) throw new Error("Invitation not found");
      assertWorkspace(db, invitation.workspaceId);
      if (invitation.status !== "pending") {
        throw new Error("Only pending invitations can be cancelled");
      }
      invitation.status = "cancelled";
      invitation.updatedAt = new Date().toISOString();
      const artifact = resolveShareArtifact(
        db,
        invitation.artifactType,
        invitation.artifactId,
      );
      logActivity(db, {
        category: "share",
        action: "cancelled an invitation",
        target: artifact.label,
        detail: invitation.email,
        projectId: artifact.projectId,
      });
      return invitation;
    });
  },

  getLink: (
    artifactType: ShareArtifactType,
    artifactId: string,
  ): Promise<ShareLink | null> =>
    readDb(
      (db) =>
        db.shareLinks.find(
          (item) =>
            item.workspaceId === db.workspace.id &&
            item.artifactType === artifactType &&
            item.artifactId === artifactId,
        ) ?? null,
    ),

  upsertLink: async (input: ShareLinkInput): Promise<ShareLink> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "artifact:write");
    return mutateDb((db) => {
      assertWorkspace(db, db.workspace.id);
      resolveShareArtifact(db, input.artifactType, input.artifactId);
      const now = new Date().toISOString();
      let link = db.shareLinks.find(
        (item) =>
          item.artifactType === input.artifactType &&
          item.artifactId === input.artifactId,
      );
      if (!link) {
        link = {
          id: uid("share_link"),
          workspaceId: db.workspace.id,
          artifactType: input.artifactType,
          artifactId: input.artifactId,
          enabled: input.enabled,
          access: input.access,
          token: `demo_share_${uid("token")}`,
          expiresAt: input.expiresAt,
          createdAt: now,
          updatedAt: now,
        };
        db.shareLinks.push(link);
      } else {
        link.enabled = input.enabled;
        link.access = input.access;
        link.expiresAt = input.expiresAt;
        link.updatedAt = now;
      }
      const artifact = resolveShareArtifact(db, input.artifactType, input.artifactId);
      logActivity(db, {
        category: "share",
        action: input.enabled ? "updated link sharing" : "disabled link sharing",
        target: artifact.label,
        detail:
          input.enabled
            ? `${input.access === "comment" ? "Comment" : "View"}-only demo link`
            : undefined,
        projectId: artifact.projectId,
      });
      return link;
    });
  },
};
