import type { MemberInvitation, ShareRole, WorkspaceMember } from "@/types";
import { uid } from "@/lib/format";
import { logActivity, pushNotification } from "@/services/domain/events";
import { readDb } from "@/services/transport";
import {
  assertPermissionFor,
  assertWorkspace,
  getCollaborationContext,
  isShareRole,
  isValidEmail,
  mutateAuthorized,
  normalizeEmail,
} from "@/features/collaboration/access";
import { shareRoleMeta } from "@/features/collaboration/access";

export interface MemberInviteInput {
  email: string;
  role: ShareRole;
}

function memberById(
  db: { members: WorkspaceMember[]; workspace: { id: string } },
  id: string,
): WorkspaceMember {
  const member = db.members.find(
    (item) => item.workspaceId === db.workspace.id && item.id === id,
  );
  if (!member) throw new Error("Member not found in this workspace");
  return member;
}

function countOwners(db: { members: WorkspaceMember[]; workspace: { id: string } }) {
  return db.members.filter(
    (member) =>
      member.workspaceId === db.workspace.id &&
      member.role === "owner" &&
      member.status === "active",
  ).length;
}

export const membersApi = {
  list: (): Promise<WorkspaceMember[]> =>
    readDb((db) =>
      db.members
        .filter((member) => member.workspaceId === db.workspace.id)
        .sort((a, b) => {
          if (a.role === "owner" && b.role !== "owner") return -1;
          if (b.role === "owner" && a.role !== "owner") return 1;
          return a.name.localeCompare(b.name);
        }),
    ),

  get: (id: string): Promise<WorkspaceMember> =>
    readDb((db) => memberById(db, id)),

  invite: async (input: MemberInviteInput): Promise<MemberInvitation> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "member:manage");
    const email = normalizeEmail(input.email);
    if (!isValidEmail(email)) throw new Error("Enter a valid email address");
    if (!isShareRole(input.role)) throw new Error("Choose a valid role");
    if (input.role === "owner" && identity.role !== "owner") {
      throw new Error("Only a workspace owner can invite another owner");
    }
    return mutateAuthorized("member:manage", (db) => {
      const activeMember = db.members.find(
        (member) =>
          member.workspaceId === db.workspace.id &&
          normalizeEmail(member.email) === email,
      );
      if (activeMember) {
        throw new Error("This email already belongs to a workspace member");
      }
      const pending = db.memberInvitations.find(
        (invitation) =>
          invitation.workspaceId === db.workspace.id &&
          invitation.status === "pending" &&
          normalizeEmail(invitation.email) === email,
      );
      if (pending) {
        throw new Error("An invitation for this email is already pending");
      }
      const now = new Date().toISOString();
      const invitation: MemberInvitation = {
        id: uid("member_invite"),
        workspaceId: db.workspace.id,
        email,
        role: input.role,
        status: "pending",
        invitedBy: actor.userId,
        createdAt: now,
        updatedAt: now,
        resendCount: 0,
        lastSentAt: null,
      };
      db.memberInvitations.unshift(invitation);
      logActivity(db, {
        category: "member",
        action: "invited a workspace member",
        target: email,
        detail: `${shareRoleMeta[input.role].label} · demo invitation (no email sent)`,
      });
      pushNotification(db, {
        kind: "member",
        title: "Demo member invitation created",
        description: `${email} was invited as ${shareRoleMeta[input.role].label}. No email was sent.`,
        href: "/app/settings/members",
      });
      return invitation;
    });
  },

  updateRole: async (id: string, role: ShareRole): Promise<WorkspaceMember> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "member:manage");
    if (identity.role !== "owner") {
      throw new Error("Only a workspace owner can change member roles");
    }
    if (!isShareRole(role)) throw new Error("Choose a valid role");
    return mutateAuthorized("member:manage", (db) => {
      const member = memberById(db, id);
      assertWorkspace(db, member.workspaceId);
      if (member.role === role) return member;
      if (member.role === "owner" && role !== "owner" && countOwners(db) <= 1) {
        throw new Error("A workspace must keep at least one owner");
      }
      if (role === "owner" && member.status !== "active") {
        throw new Error("Only active members can become owners");
      }
      const previous = member.role;
      member.role = role;
      logActivity(db, {
        category: "member",
        action: "changed a member role",
        target: member.name,
        detail: `${shareRoleMeta[previous].label} → ${shareRoleMeta[role].label}`,
      });
      pushNotification(db, {
        kind: "member",
        title: "Member role updated",
        description: `${member.name} is now ${shareRoleMeta[role].label}.`,
        href: "/app/settings/members",
      });
      return member;
    });
  },

  remove: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "member:manage");
    if (identity.role !== "owner") {
      throw new Error("Only a workspace owner can remove members");
    }
    return mutateAuthorized("member:manage", (db) => {
      const member = memberById(db, id);
      assertWorkspace(db, member.workspaceId);
      if (member.userId === identity.user.id) {
        throw new Error("You cannot remove your own membership");
      }
      if (member.role === "owner" && countOwners(db) <= 1) {
        throw new Error("The last workspace owner cannot be removed");
      }
      db.members = db.members.filter((item) => item.id !== id);
      logActivity(db, {
        category: "member",
        action: "removed a workspace member",
        target: member.name,
        detail: member.email,
      });
      pushNotification(db, {
        kind: "member",
        title: "Member removed",
        description: `${member.name} no longer has workspace access.`,
        href: "/app/settings/members",
      });
      return { id };
    });
  },

  listPendingInvitations: (): Promise<MemberInvitation[]> =>
    readDb((db) =>
      db.memberInvitations
        .filter(
          (invitation) =>
            invitation.workspaceId === db.workspace.id &&
            invitation.status === "pending",
        )
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  resendInvitationDemo: async (id: string): Promise<MemberInvitation> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "member:manage");
    return mutateAuthorized("member:manage", (db) => {
      const invitation = db.memberInvitations.find(
        (item) => item.id === id && item.workspaceId === db.workspace.id,
      );
      if (!invitation) throw new Error("Invitation not found");
      if (invitation.status !== "pending") {
        throw new Error("Only pending invitations can be resent");
      }
      invitation.resendCount += 1;
      invitation.lastSentAt = new Date().toISOString();
      invitation.updatedAt = invitation.lastSentAt;
      logActivity(db, {
        category: "member",
        action: "simulated an invitation resend",
        target: invitation.email,
        detail: "Demo only. No email was sent.",
      });
      return invitation;
    });
  },

  cancelInvitation: async (id: string): Promise<MemberInvitation> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "member:manage");
    return mutateAuthorized("member:manage", (db) => {
      const invitation = db.memberInvitations.find(
        (item) => item.id === id && item.workspaceId === db.workspace.id,
      );
      if (!invitation) throw new Error("Invitation not found");
      if (invitation.status !== "pending") {
        throw new Error("Only pending invitations can be cancelled");
      }
      invitation.status = "cancelled";
      invitation.updatedAt = new Date().toISOString();
      logActivity(db, {
        category: "member",
        action: "cancelled a member invitation",
        target: invitation.email,
      });
      return invitation;
    });
  },
};
