import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Clock3,
  Loader2,
  Mail,
  RotateCw,
  ShieldCheck,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { SectionCard } from "@/components/shared/section-card";
import { EmptyState } from "@/components/shared/empty-state";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { PersonAvatar } from "@/components/shared/avatar-group";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { formatDate, fromNow } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { useIdentity } from "@/services/identity/use-identity";
import { shareRoleMeta, shareRoles } from "@/features/collaboration/access";
import { membersApi } from "../api";
import { InviteMemberModal } from "../components/invite-member-modal";
import type {
  MemberInvitation,
  ShareRole,
  WorkspaceMember,
} from "@/types";

type RemoveTarget = WorkspaceMember | null;

export function MembersPage() {
  const queryClient = useQueryClient();
  const { data: identity } = useIdentity();
  const isOwner = identity?.role === "owner";
  const currentUserId = identity?.user.id ?? "";

  const [inviteOpen, setInviteOpen] = useState(false);
  const [removing, setRemoving] = useState<RemoveTarget>(null);
  const [cancelling, setCancelling] = useState<MemberInvitation | null>(null);

  const {
    data: members = [],
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: queryKeys.members,
    queryFn: membersApi.list,
  });

  const {
    data: invitations = [],
    isLoading: invitationsLoading,
  } = useQuery({
    queryKey: queryKeys.memberInvitations,
    queryFn: membersApi.listPendingInvitations,
  });

  const ownerCount = useMemo(
    () =>
      members.filter(
        (member) => member.role === "owner" && member.status === "active",
      ).length,
    [members],
  );

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.members });
    void queryClient.invalidateQueries({
      queryKey: queryKeys.memberInvitations,
    });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

  const roleMutation = useMutation({
    mutationFn: ({ id, role }: { id: string; role: ShareRole }) =>
      membersApi.updateRole(id, role),
    onSuccess: (member) => {
      toast.success("Member role updated", {
        description: `${member.name} is now ${shareRoleMeta[member.role].label}.`,
      });
      invalidate();
    },
    onError: (error: Error) => {
      toast.error("Could not change the role", {
        description: error.message,
      });
      invalidate();
    },
  });

  const removeMutation = useMutation({
    mutationFn: (id: string) => membersApi.remove(id),
    onSuccess: () => {
      setRemoving(null);
      toast.success("Member removed");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not remove the member", {
        description: error.message,
      }),
  });

  const resendMutation = useMutation({
    mutationFn: (id: string) => membersApi.resendInvitationDemo(id),
    onSuccess: (invitation) => {
      toast.success("Demo resend simulated", {
        description: `No email was sent to ${invitation.email}. Resend count: ${invitation.resendCount}.`,
      });
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not resend the invitation", {
        description: error.message,
      }),
  });

  const cancelMutation = useMutation({
    mutationFn: (id: string) => membersApi.cancelInvitation(id),
    onSuccess: () => {
      setCancelling(null);
      toast.success("Invitation cancelled");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not cancel the invitation", {
        description: error.message,
      }),
  });

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Settings"
        title="Members"
        description="Manage who belongs to this workspace, their roles, and pending demo invitations. Roles are enforced in the service layer, not just hidden in the interface."
        actions={
          <Button onClick={() => setInviteOpen(true)} disabled={!isOwner}>
            <UserPlus /> Invite member
          </Button>
        }
      />

      <div className="flex items-start gap-2 rounded-xl border border-indigo-200/70 bg-indigo-50/70 px-4 py-3 text-[12px] leading-relaxed text-indigo-900 dark:border-indigo-500/20 dark:bg-indigo-500/10 dark:text-indigo-200">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" />
        <p>
          <strong>Local demo workspace.</strong> Membership, roles, and
          invitations are stored in this browser only. No real account is
          created, and invitations are never emailed.
        </p>
      </div>

      {!isOwner && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-200/70 bg-amber-50 px-4 py-2.5 text-[12px] text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <p>
            Only a workspace owner can invite members, change roles, or remove
            people. You can view the roster but these controls are disabled.
          </p>
        </div>
      )}

      <SectionCard
        title="Workspace members"
        description={`${members.length} member${members.length === 1 ? "" : "s"} · ${ownerCount} owner${ownerCount === 1 ? "" : "s"}`}
        action={
          <Badge variant="outline">
            <Users /> {members.length}
          </Badge>
        }
      >
        {isLoading ? (
          <div className="space-y-2">
            {[0, 1, 2, 3].map((index) => (
              <Skeleton key={index} className="h-14 w-full rounded-lg" />
            ))}
          </div>
        ) : isError ? (
          <EmptyState
            icon={AlertTriangle}
            title="Members could not be loaded"
            description="The local demo database returned an error. Try loading the roster again."
            action={
              <Button variant="outline" size="sm" onClick={() => void refetch()}>
                Retry
              </Button>
            }
          />
        ) : members.length === 0 ? (
          <EmptyState
            icon={Users}
            title="No workspace members"
            description="Invite a collaborator to start building this workspace."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-[12px]">
              <thead>
                <tr className="border-b border-border text-[10px] uppercase tracking-wide text-muted-foreground">
                  <th className="px-2 py-2 font-medium">Member</th>
                  <th className="px-2 py-2 font-medium">Role</th>
                  <th className="px-2 py-2 font-medium">Status</th>
                  <th className="px-2 py-2 font-medium">Joined</th>
                  <th className="px-2 py-2 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {members.map((member) => {
                  const isSelf = member.userId === currentUserId;
                  const lastOwner =
                    member.role === "owner" &&
                    member.status === "active" &&
                    ownerCount <= 1;
                  return (
                    <tr
                      key={member.id}
                      className="border-b border-border/70 last:border-0 hover:bg-muted/20"
                    >
                      <td className="px-2 py-2.5">
                        <div className="flex items-center gap-2.5">
                          <PersonAvatar
                            person={{
                              name: member.name,
                              initials: member.initials,
                              color: member.avatarColor,
                            }}
                            className="size-8"
                          />
                          <div className="min-w-0">
                            <p className="flex flex-wrap items-center gap-1.5 font-medium">
                              <span className="truncate">{member.name}</span>
                              {isSelf && (
                                <Badge variant="teal" className="text-[9px]">
                                  You
                                </Badge>
                              )}
                            </p>
                            <p className="truncate text-[10.5px] text-muted-foreground">
                              {member.email}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-2 py-2.5">
                        {isOwner && !isSelf ? (
                          <Select
                            value={member.role}
                            onValueChange={(role) =>
                              roleMutation.mutate({
                                id: member.id,
                                role: role as ShareRole,
                              })
                            }
                            disabled={
                              roleMutation.isPending ||
                              (lastOwner && member.role === "owner")
                            }
                          >
                            <SelectTrigger
                              className="h-8 w-[124px] text-[11.5px]"
                              aria-label={`Role for ${member.name}`}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {shareRoles.map((role) => (
                                <SelectItem
                                  key={role}
                                  value={role}
                                  disabled={role === "owner" && !isOwner}
                                >
                                  {shareRoleMeta[role].label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        ) : (
                          <Badge variant="outline">
                            {shareRoleMeta[member.role].label}
                          </Badge>
                        )}
                        {lastOwner && (
                          <p className="mt-1 text-[9.5px] text-muted-foreground">
                            Last owner is protected
                          </p>
                        )}
                      </td>
                      <td className="px-2 py-2.5">
                        <Badge
                          variant={
                            member.status === "active" ? "success" : "warning"
                          }
                        >
                          {member.status}
                        </Badge>
                      </td>
                      <td className="px-2 py-2.5 text-muted-foreground">
                        {formatDate(member.joinedAt, "MMM d, yyyy")}
                      </td>
                      <td className="px-2 py-2.5 text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 text-[11px] text-destructive"
                          disabled={!isOwner || isSelf || lastOwner}
                          onClick={() => setRemoving(member)}
                          aria-label={`Remove ${member.name}`}
                        >
                          <Trash2 className="size-3" /> Remove
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <SectionCard
        title="Pending invitations"
        description="Demo invitations never leave this browser. Resend only increments a local counter."
        action={
          <Badge variant="warning">
            <Clock3 /> {invitations.length} pending
          </Badge>
        }
      >
        {invitationsLoading ? (
          <div className="space-y-2">
            {[0, 1].map((index) => (
              <Skeleton key={index} className="h-12 w-full rounded-lg" />
            ))}
          </div>
        ) : invitations.length === 0 ? (
          <p className="rounded-lg border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
            No pending invitations.
          </p>
        ) : (
          <ul className="space-y-2">
            {invitations.map((invitation) => (
              <li
                key={invitation.id}
                className="flex flex-wrap items-center gap-2 rounded-lg border border-border px-3 py-2"
              >
                <span className="flex size-7 items-center justify-center rounded-md bg-muted text-muted-foreground">
                  <Mail className="size-3.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[12px] font-medium">
                    {invitation.email}
                  </p>
                  <p className="text-[10.5px] text-muted-foreground">
                    {shareRoleMeta[invitation.role].label} · invited{" "}
                    {fromNow(invitation.createdAt)}
                    {invitation.lastSentAt
                      ? ` · simulated resend ${fromNow(invitation.lastSentAt)}`
                      : ""}
                  </p>
                </div>
                <Badge variant="warning">Pending (demo)</Badge>
                <div className="flex gap-1">
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-7 text-[11px]"
                    disabled={!isOwner || resendMutation.isPending}
                    onClick={() => resendMutation.mutate(invitation.id)}
                  >
                    {resendMutation.isPending ? (
                      <Loader2 className="animate-spin" />
                    ) : (
                      <RotateCw className="size-3" />
                    )}
                    Resend
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 text-[11px]"
                    disabled={!isOwner || cancelMutation.isPending}
                    onClick={() => setCancelling(invitation)}
                  >
                    <X className="size-3" /> Cancel
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      <InviteMemberModal open={inviteOpen} onOpenChange={setInviteOpen} />

      <ConfirmDialog
        open={Boolean(removing)}
        onOpenChange={(next) => {
          if (!next) setRemoving(null);
        }}
        title="Remove this member?"
        description={
          removing
            ? `${removing.name} (${removing.email}) will lose access to this workspace. Their research artifacts remain in the workspace.`
            : ""
        }
        confirmLabel="Remove member"
        onConfirm={async () => {
          if (removing) await removeMutation.mutateAsync(removing.id);
        }}
      />

      <ConfirmDialog
        open={Boolean(cancelling)}
        onOpenChange={(next) => {
          if (!next) setCancelling(null);
        }}
        title="Cancel this invitation?"
        description={
          cancelling
            ? `The pending demo invitation for ${cancelling.email} will be cancelled. No email was ever sent.`
            : ""
        }
        confirmLabel="Cancel invitation"
        destructive={false}
        onConfirm={async () => {
          if (cancelling) await cancelMutation.mutateAsync(cancelling.id);
        }}
      />
    </div>
  );
}
