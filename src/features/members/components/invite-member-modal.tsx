import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, Mail, UserPlus } from "lucide-react";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { queryKeys } from "@/lib/query-keys";
import { useIdentity } from "@/services/identity/use-identity";
import { shareRoleMeta, shareRoles } from "@/features/collaboration/access";
import {
  memberInviteSchema,
  type MemberInviteValues,
} from "@/features/collaboration/schema";
import { membersApi } from "../api";

export function InviteMemberModal({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const { data: identity } = useIdentity();
  const isOwner = identity?.role === "owner";

  const form = useForm<MemberInviteValues>({
    resolver: zodResolver(memberInviteSchema),
    defaultValues: { email: "", role: "editor" },
  });

  const mutation = useMutation({
    mutationFn: (values: MemberInviteValues) =>
      membersApi.invite({ email: values.email, role: values.role }),
    onSuccess: (invitation) => {
      toast.success("Demo invitation created", {
        description: `${invitation.email} was invited as ${shareRoleMeta[invitation.role].label}. No email was sent.`,
      });
      form.reset({ email: "", role: "editor" });
      onOpenChange(false);
      void queryClient.invalidateQueries({ queryKey: queryKeys.members });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.memberInvitations,
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    },
    onError: (error: Error) => {
      toast.error("Could not invite this person", {
        description: error.message,
      });
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Invite a workspace member</DialogTitle>
          <DialogDescription>
            Invitations are local demo records. No email is sent and no account is
            created outside this browser.
          </DialogDescription>
        </DialogHeader>

        <Form {...form}>
          <form
            onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
            className="space-y-4"
          >
            <FormField
              control={form.control}
              name="email"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Email address</FormLabel>
                  <FormControl>
                    <Input
                      type="email"
                      placeholder="collaborator@institution.edu"
                      autoComplete="email"
                      {...field}
                    />
                  </FormControl>
                  <FormDescription>
                    Must be unique among active members and pending invitations.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="role"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Workspace role</FormLabel>
                  <Select value={field.value} onValueChange={field.onChange}>
                    <FormControl>
                      <SelectTrigger aria-label="Workspace role">
                        <SelectValue />
                      </SelectTrigger>
                    </FormControl>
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
                  <FormDescription>
                    {shareRoleMeta[field.value].description} Owners can only be
                    added by an existing owner.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />

            <div className="flex items-start gap-2 rounded-lg border border-amber-200/70 bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
              <Mail className="mt-0.5 size-3.5 shrink-0" />
              Demo only. The invitation stays pending until it is cancelled or
              accepted in a future backend phase.
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? (
                  <Loader2 className="animate-spin" />
                ) : (
                  <UserPlus />
                )}
                Send demo invitation
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
