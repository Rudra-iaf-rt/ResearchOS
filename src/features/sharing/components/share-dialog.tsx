import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Check,
  Copy,
  Link2,
  Loader2,
  Mail,
  Share2,
  Trash2,
  UserPlus,
} from "lucide-react";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { PersonAvatar } from "@/components/shared/avatar-group";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { queryKeys } from "@/lib/query-keys";
import { fromNow } from "@/lib/format";
import { sharingApi } from "../api";
import {
  buildDemoShareUrl,
  shareRoleMeta,
  shareRoles,
} from "@/features/collaboration/access";
import {
  shareInviteSchema,
  type ShareInviteValues,
} from "@/features/collaboration/schema";
import type {
  Share,
  ShareArtifactType,
  ShareLinkAccess,
  ShareRole,
} from "@/types";

const roleDescription: Record<ShareRole, string> = {
  owner: "Full control",
  editor: "Can edit",
  commenter: "Can comment",
  viewer: "Can view",
};

const expiryOptions = [
  { value: "never", label: "Never expires" },
  { value: "7", label: "Expires in 7 days" },
  { value: "30", label: "Expires in 30 days" },
] as const;

type ExpiryValue = (typeof expiryOptions)[number]["value"];

function expiryToDate(value: ExpiryValue): string | null {
  if (value === "never") return null;
  const days = Number(value);
  return new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString();
}

function dateToExpiry(value: string | null): ExpiryValue {
  if (!value) return "never";
  const days = Math.round(
    (new Date(value).getTime() - Date.now()) / (24 * 60 * 60 * 1000),
  );
  return days <= 10 ? "7" : "30";
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  }
}

export interface ShareDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  artifactType: ShareArtifactType;
  artifactId: string;
  artifactLabel: string;
}

export function ShareDialog({
  open,
  onOpenChange,
  artifactType,
  artifactId,
  artifactLabel,
}: ShareDialogProps) {
  const queryClient = useQueryClient();
  const [removing, setRemoving] = useState<Share | null>(null);
  const [copied, setCopied] = useState(false);
  const [linkState, setLinkState] = useState<{
    enabled: boolean;
    access: ShareLinkAccess;
    expiry: ExpiryValue;
  }>({ enabled: false, access: "view", expiry: "never" });

  const sharingKey = queryKeys.sharing(artifactType, artifactId);

  const { data: shares = [], isLoading: sharesLoading } = useQuery({
    queryKey: sharingKey,
    queryFn: () => sharingApi.listShares(artifactType, artifactId),
    enabled: open,
  });

  const { data: invitations = [], isLoading: invitesLoading } = useQuery({
    queryKey: [...sharingKey, "invitations"],
    queryFn: () => sharingApi.listInvitations(artifactType, artifactId),
    enabled: open,
  });

  const { data: link, isLoading: linkLoading } = useQuery({
    queryKey: [...sharingKey, "link"],
    queryFn: () => sharingApi.getLink(artifactType, artifactId),
    enabled: open,
  });

  const pendingInvitations = invitations.filter(
    (invitation) => invitation.status === "pending",
  );

  useEffect(() => {
    if (!link) return;
    setLinkState({
      enabled: link.enabled,
      access: link.access,
      expiry: dateToExpiry(link.expiresAt),
    });
  }, [link]);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: sharingKey });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

  const form = useForm<ShareInviteValues>({
    resolver: zodResolver(shareInviteSchema),
    defaultValues: { email: "", role: "viewer" },
  });

  const inviteMutation = useMutation({
    mutationFn: (values: ShareInviteValues) =>
      sharingApi.createInvitation({
        artifactType,
        artifactId,
        email: values.email,
        role: values.role,
      }),
    onSuccess: (invitation) => {
      toast.success("Demo invitation created", {
        description: `${invitation.email} was added as a pending invitation. No email was sent.`,
      });
      form.reset({ email: "", role: "viewer" });
      invalidate();
    },
    onError: (error: Error) => {
      toast.error("Could not create invitation", { description: error.message });
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, role }: { id: string; role: ShareRole }) =>
      sharingApi.updateShare(id, role),
    onSuccess: () => {
      toast.success("Access role updated");
      invalidate();
    },
    onError: (error: Error) => {
      toast.error("Could not update role", { description: error.message });
      invalidate();
    },
  });

  const removeMutation = useMutation({
    mutationFn: (id: string) => sharingApi.removeShare(id),
    onSuccess: () => {
      toast.success("Access removed");
      setRemoving(null);
      invalidate();
    },
    onError: (error: Error) => {
      toast.error("Could not remove access", { description: error.message });
    },
  });

  const cancelInviteMutation = useMutation({
    mutationFn: (id: string) => sharingApi.cancelInvitation(id),
    onSuccess: () => {
      toast.success("Invitation cancelled");
      invalidate();
    },
    onError: (error: Error) => {
      toast.error("Could not cancel invitation", { description: error.message });
    },
  });

  const linkMutation = useMutation({
    mutationFn: () =>
      sharingApi.upsertLink({
        artifactType,
        artifactId,
        enabled: linkState.enabled,
        access: linkState.access,
        expiresAt: expiryToDate(linkState.expiry),
      }),
    onSuccess: (saved) => {
      toast.success(
        saved.enabled ? "Demo link sharing enabled" : "Link sharing disabled",
        {
          description: saved.enabled
            ? "The link only works inside this local ResearchOS instance."
            : "Existing links no longer resolve in this demo.",
        },
      );
      invalidate();
    },
    onError: (error: Error) => {
      toast.error("Could not update link sharing", {
        description: error.message,
      });
    },
  });

  const ownerCount = useMemo(
    () => shares.filter((share) => share.role === "owner").length,
    [shares],
  );

  const demoUrl = link
    ? buildDemoShareUrl(artifactType, artifactId, link.token)
    : "";

  const handleCopy = async () => {
    if (!demoUrl) return;
    const ok = await copyText(demoUrl);
    if (ok) {
      setCopied(true);
      toast.success("Demo link copied", {
        description: "It does not grant access outside this browser.",
      });
      window.setTimeout(() => setCopied(false), 2000);
    } else {
      toast.error("Could not copy the link");
    }
  };

  const isLoading = sharesLoading || invitesLoading;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="pr-6">Share “{artifactLabel}”</DialogTitle>
          <DialogDescription>
            Demo sharing only. Roles, invitations, and links are stored locally
            and do not grant access outside this browser.
          </DialogDescription>
        </DialogHeader>

        <Tabs defaultValue="people" className="min-w-0">
          <TabsList className="grid w-full grid-cols-2">
            <TabsTrigger value="people">
              <UserPlus /> People
            </TabsTrigger>
            <TabsTrigger value="link">
              <Link2 /> Link
            </TabsTrigger>
          </TabsList>

          <TabsContent value="people" className="space-y-5">
            <form
              onSubmit={form.handleSubmit((values) => inviteMutation.mutate(values))}
              className="rounded-xl border border-border bg-muted/30 p-3"
              aria-label="Invite a collaborator"
            >
              <Form {...form}>
                <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_130px_auto]">
                  <FormField
                    control={form.control}
                    name="email"
                    render={({ field }) => (
                      <FormItem className="min-w-0">
                        <FormLabel className="sr-only">Email address</FormLabel>
                        <FormControl>
                          <Input
                            type="email"
                            placeholder="name@institution.edu"
                            autoComplete="email"
                            className="h-9"
                            {...field}
                          />
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="role"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel className="sr-only">Access role</FormLabel>
                        <Select
                          value={field.value}
                          onValueChange={(value) => field.onChange(value)}
                        >
                          <FormControl>
                            <SelectTrigger className="h-9" aria-label="Access role">
                              <SelectValue />
                            </SelectTrigger>
                          </FormControl>
                          <SelectContent>
                            {shareRoles.map((role) => (
                              <SelectItem key={role} value={role}>
                                {shareRoleMeta[role].label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <Button type="submit" disabled={inviteMutation.isPending}>
                    {inviteMutation.isPending ? (
                      <Loader2 className="animate-spin" />
                    ) : (
                      <Mail />
                    )}
                    Invite
                  </Button>
                </div>
                <p className="mt-2 text-[11px] text-muted-foreground">
                  Demo invitation — not emailed. A pending record is stored
                  locally.
                </p>
              </Form>
            </form>

            <div>
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-[12px] font-semibold">People with access</h3>
                <Badge variant="outline">{shares.length}</Badge>
              </div>
              {isLoading ? (
                <div className="space-y-2">
                  {[0, 1, 2].map((index) => (
                    <Skeleton key={index} className="h-12 w-full rounded-lg" />
                  ))}
                </div>
              ) : shares.length === 0 ? (
                <p className="rounded-lg border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
                  No one has explicit access yet.
                </p>
              ) : (
                <ul className="divide-y divide-border rounded-xl border border-border">
                  {shares.map((share) => {
                    const lastOwner =
                      share.role === "owner" && ownerCount <= 1;
                    return (
                      <li
                        key={share.id}
                        className="flex items-center gap-3 px-3 py-2.5"
                      >
                        <PersonAvatar person={share.person} className="size-7" />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[12.5px] font-medium">
                            {share.person.name}
                          </p>
                          <p className="truncate text-[11px] text-muted-foreground">
                            {share.email ?? "Workspace member"}
                          </p>
                        </div>
                        <Select
                          value={share.role}
                          onValueChange={(role) =>
                            updateMutation.mutate({
                              id: share.id,
                              role: role as ShareRole,
                            })
                          }
                          disabled={lastOwner || updateMutation.isPending}
                        >
                          <SelectTrigger
                            className="h-8 w-[118px] text-[11.5px]"
                            aria-label={`Access role for ${share.person.name}`}
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {shareRoles.map((role) => (
                              <SelectItem key={role} value={role}>
                                {shareRoleMeta[role].label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          onClick={() => setRemoving(share)}
                          disabled={lastOwner}
                          aria-label={`Remove access for ${share.person.name}`}
                        >
                          <Trash2 className="text-muted-foreground" />
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>

            <div>
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-[12px] font-semibold">
                  Pending invitations
                </h3>
                <Badge variant="outline">{pendingInvitations.length}</Badge>
              </div>
              {pendingInvitations.length === 0 ? (
                <p className="text-[11.5px] text-muted-foreground">
                  No pending invitations.
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {pendingInvitations.map((invitation) => (
                    <li
                      key={invitation.id}
                      className="flex flex-wrap items-center gap-2 rounded-lg border border-border px-3 py-2"
                    >
                      <Mail className="size-3.5 shrink-0 text-muted-foreground" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[12px] font-medium">
                          {invitation.email}
                        </p>
                        <p className="text-[10.5px] text-muted-foreground">
                          {shareRoleMeta[invitation.role].label} ·{" "}
                          {fromNow(invitation.createdAt)}
                        </p>
                      </div>
                      <Badge variant="warning">Pending (demo)</Badge>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 text-[11px]"
                        onClick={() => cancelInviteMutation.mutate(invitation.id)}
                        disabled={cancelInviteMutation.isPending}
                      >
                        Cancel
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </TabsContent>

          <TabsContent value="link" className="space-y-4">
            <div className="rounded-xl border border-border p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <Label htmlFor="link-sharing" className="text-[13px] font-semibold">
                    Share by link
                  </Label>
                  <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                    Generate a local demo URL. It is not protected by backend
                    authorization.
                  </p>
                </div>
                <Switch
                  id="link-sharing"
                  checked={linkState.enabled}
                  onCheckedChange={(checked) =>
                    setLinkState((state) => ({ ...state, enabled: checked }))
                  }
                  aria-label="Enable link sharing"
                />
              </div>

              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <div>
                  <Label className="mb-1 block text-[11px]">Access</Label>
                  <Select
                    value={linkState.access}
                    onValueChange={(value) =>
                      setLinkState((state) => ({
                        ...state,
                        access: value as ShareLinkAccess,
                      }))
                    }
                    disabled={!linkState.enabled}
                  >
                    <SelectTrigger className="h-8 text-[12px]" aria-label="Link access">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="view">Anyone with the link can view</SelectItem>
                      <SelectItem value="comment">
                        Anyone with the link can comment
                      </SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div>
                  <Label className="mb-1 block text-[11px]">Expiration</Label>
                  <Select
                    value={linkState.expiry}
                    onValueChange={(value) =>
                      setLinkState((state) => ({
                        ...state,
                        expiry: value as ExpiryValue,
                      }))
                    }
                    disabled={!linkState.enabled}
                  >
                    <SelectTrigger className="h-8 text-[12px]" aria-label="Link expiration">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {expiryOptions.map((option) => (
                        <SelectItem key={option.value} value={option.value}>
                          {option.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  onClick={() => linkMutation.mutate()}
                  disabled={linkMutation.isPending}
                >
                  {linkMutation.isPending && <Loader2 className="animate-spin" />}
                  Save link settings
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleCopy}
                  disabled={!linkState.enabled || !demoUrl || linkLoading}
                >
                  {copied ? <Check /> : <Copy />}
                  {copied ? "Copied" : "Copy demo link"}
                </Button>
                {link && (
                  <Badge variant={link.enabled ? "success" : "neutral"}>
                    {link.enabled ? "Link active (demo)" : "Link off"}
                  </Badge>
                )}
              </div>

              {linkState.enabled && demoUrl && (
                <div className="mt-3 rounded-lg bg-muted/60 px-3 py-2">
                  <p className="break-all font-mono text-[10.5px] text-muted-foreground">
                    {demoUrl}
                  </p>
                </div>
              )}
            </div>

            <p className="rounded-lg border border-amber-200/70 bg-amber-50 px-3 py-2 text-[11.5px] leading-relaxed text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
              Demo sharing link. It does not grant access outside this local
              ResearchOS instance.
            </p>

            <div className="text-[11.5px] text-muted-foreground">
              <p className="font-medium text-foreground">Role summary</p>
              <ul className="mt-1 grid gap-1 sm:grid-cols-2">
                {shareRoles.map((role) => (
                  <li key={role}>
                    <span className="font-medium">{shareRoleMeta[role].label}:</span>{" "}
                    {roleDescription[role]}
                  </li>
                ))}
              </ul>
            </div>
          </TabsContent>
        </Tabs>
      </DialogContent>

      <ConfirmDialog
        open={Boolean(removing)}
        onOpenChange={(next) => {
          if (!next) setRemoving(null);
        }}
        title="Remove access?"
        description={
          removing
            ? `${removing.person.name} will lose access to “${artifactLabel}”. You can invite them again later.`
            : ""
        }
        confirmLabel="Remove access"
        onConfirm={async () => {
          if (removing) await removeMutation.mutateAsync(removing.id);
        }}
      />
    </Dialog>
  );
}

export function ShareButton({
  artifactType,
  artifactId,
  artifactLabel,
  label = "Share",
  variant = "outline",
  size = "sm",
}: {
  artifactType: ShareArtifactType;
  artifactId: string;
  artifactLabel: string;
  label?: string;
  variant?: "outline" | "ghost" | "default" | "secondary";
  size?: "sm" | "default" | "icon-sm";
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        variant={variant}
        size={size}
        onClick={() => setOpen(true)}
        aria-label={`Share ${artifactLabel}`}
      >
        <Share2 />
        {size !== "icon-sm" && label}
      </Button>
      <ShareDialog
        open={open}
        onOpenChange={setOpen}
        artifactType={artifactType}
        artifactId={artifactId}
        artifactLabel={artifactLabel}
      />
    </>
  );
}
