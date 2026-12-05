import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  Copy,
  KeyRound,
  Loader2,
  PlayCircle,
  Plus,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { SectionCard } from "@/components/shared/section-card";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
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
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { formatDate } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { integrationsApi } from "../api";
import { apiKeyScopeOptions } from "../lib";
import {
  demoApiKeySchema,
  type DemoApiKeyValues,
} from "@/features/collaboration/schema";
import type { DemoApiKey } from "@/types";

const expiryOptions = [
  { value: "0", label: "No expiry (demo)" },
  { value: "30", label: "30 days" },
  { value: "90", label: "90 days" },
  { value: "180", label: "180 days" },
  { value: "365", label: "365 days" },
];

function keyState(key: DemoApiKey): "revoked" | "expired" | "active" {
  if (key.revokedAt) return "revoked";
  if (key.expiresAt && new Date(key.expiresAt).getTime() < Date.now()) {
    return "expired";
  }
  return "active";
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function ApiKeySection() {
  const queryClient = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [revealed, setRevealed] = useState<{ token: string; name: string } | null>(
    null,
  );
  const [revoking, setRevoking] = useState<DemoApiKey | null>(null);
  const [copied, setCopied] = useState(false);

  const { data: keys = [], isLoading } = useQuery({
    queryKey: queryKeys.apiKeys,
    queryFn: integrationsApi.listApiKeys,
  });

  const form = useForm<DemoApiKeyValues>({
    resolver: zodResolver(demoApiKeySchema),
    defaultValues: { name: "", scopes: ["papers:read"], expiresInDays: 0 },
  });

  const createMutation = useMutation({
    mutationFn: (values: DemoApiKeyValues) =>
      integrationsApi.createDemoApiKey({
        name: values.name,
        scopes: values.scopes,
        expiresInDays: values.expiresInDays > 0 ? values.expiresInDays : null,
      }),
    onSuccess: (result) => {
      setCreateOpen(false);
      form.reset({ name: "", scopes: ["papers:read"], expiresInDays: 0 });
      setRevealed({ token: result.token, name: result.record.name });
      void queryClient.invalidateQueries({ queryKey: queryKeys.apiKeys });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    },
    onError: (error: Error) =>
      toast.error("Could not create demo key", { description: error.message }),
  });

  const revokeMutation = useMutation({
    mutationFn: (id: string) => integrationsApi.revokeApiKey(id),
    onSuccess: () => {
      setRevoking(null);
      toast.success("Demo key revoked");
      void queryClient.invalidateQueries({ queryKey: queryKeys.apiKeys });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    },
    onError: (error: Error) =>
      toast.error("Could not revoke key", { description: error.message }),
  });

  const usageMutation = useMutation({
    mutationFn: (id: string) => integrationsApi.simulateApiKeyUsage(id),
    onSuccess: (key) => {
      toast.success("Simulated key usage recorded", {
        description: `${key.name} usage count is now ${key.usageCount}. No request was made.`,
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.apiKeys });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    },
    onError: (error: Error) =>
      toast.error("Could not simulate usage", { description: error.message }),
  });

  return (
    <SectionCard
      title="API keys"
      description="Nonfunctional demo credentials for interface testing. No key can authenticate to a backend."
      action={
        <Button size="sm" variant="outline" onClick={() => setCreateOpen(true)}>
          <Plus /> Create key
        </Button>
      }
    >
      <div className="mb-3 flex items-start gap-2 rounded-lg border border-amber-200/70 bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
        <ShieldAlert className="mt-0.5 size-3.5 shrink-0" />
        Demo tokens are obviously fake, displayed once, and stored only as a
        prefix and last four characters. Never use them as real credentials.
        Usage counters are simulated locally.
      </div>

      {isLoading ? (
        <div className="space-y-2">
          {[0, 1].map((index) => (
            <Skeleton key={index} className="h-10 w-full" />
          ))}
        </div>
      ) : keys.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
          No demo API keys yet.
        </p>
      ) : (
        <div className="-mx-1 overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-[11.5px]">
            <thead>
              <tr className="border-b border-border text-[10px] uppercase tracking-wide text-muted-foreground">
                <th className="px-1 py-2 font-medium">Name</th>
                <th className="px-1 py-2 font-medium">Token</th>
                <th className="px-1 py-2 font-medium">Scopes</th>
                <th className="px-1 py-2 font-medium">Expiry</th>
                <th className="px-1 py-2 font-medium">Usage</th>
                <th className="px-1 py-2 font-medium">Status</th>
                <th className="px-1 py-2 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((key) => {
                const state = keyState(key);
                return (
                  <tr key={key.id} className="border-b border-border/70 last:border-0">
                    <td className="px-1 py-2 font-medium">
                      <p>{key.name}</p>
                      <p className="text-[10px] font-normal text-muted-foreground">
                        Created {formatDate(key.createdAt, "MMM d, yyyy")}
                      </p>
                    </td>
                    <td className="px-1 py-2 font-mono text-[10.5px] text-muted-foreground">
                      {key.prefix}_…{key.lastFour}
                    </td>
                    <td className="px-1 py-2">
                      <div className="flex flex-wrap gap-1">
                        {key.scopes.map((scope) => (
                          <Badge key={scope} variant="outline" className="text-[9.5px]">
                            {scope}
                          </Badge>
                        ))}
                      </div>
                    </td>
                    <td className="px-1 py-2 text-[10.5px] text-muted-foreground">
                      {key.expiresAt
                        ? formatDate(key.expiresAt, "MMM d, yyyy")
                        : "Never"}
                    </td>
                    <td className="px-1 py-2 text-[10.5px] text-muted-foreground">
                      {key.usageCount > 0 ? (
                        <>
                          <span className="font-medium text-foreground">
                            {key.usageCount}
                          </span>{" "}
                          simulated
                          <span className="block">
                            Last {key.lastUsedAt ? formatDate(key.lastUsedAt) : "—"}
                          </span>
                        </>
                      ) : (
                        "Never used"
                      )}
                    </td>
                    <td className="px-1 py-2">
                      <Badge
                        variant={
                          state === "active"
                            ? "success"
                            : state === "expired"
                              ? "warning"
                              : "danger"
                        }
                      >
                        {state === "active"
                          ? "Active (demo)"
                          : state === "expired"
                            ? "Expired"
                            : "Revoked"}
                      </Badge>
                    </td>
                    <td className="px-1 py-2 text-right">
                      <div className="flex flex-wrap justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 text-[11px]"
                          disabled={state !== "active" || usageMutation.isPending}
                          onClick={() => usageMutation.mutate(key.id)}
                        >
                          <PlayCircle className="size-3" /> Simulate use
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 text-[11px]"
                          disabled={Boolean(key.revokedAt)}
                          onClick={() => setRevoking(key)}
                        >
                          <Trash2 className="size-3" /> Revoke
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create a demo API key</DialogTitle>
            <DialogDescription>
              The generated token is intentionally invalid and will be shown only
              once. It cannot authenticate anywhere.
            </DialogDescription>
          </DialogHeader>
          <Form {...form}>
            <form
              onSubmit={form.handleSubmit((values) => createMutation.mutate(values))}
              className="space-y-4"
            >
              <FormField
                control={form.control}
                name="name"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Key name</FormLabel>
                    <FormControl>
                      <Input placeholder="Analysis export script" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="scopes"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Scopes (demo)</FormLabel>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {apiKeyScopeOptions.map((scope) => {
                        const checked = field.value.includes(scope);
                        return (
                          <label
                            key={scope}
                            className="flex items-center gap-2 rounded-md border border-border px-2 py-1.5 text-[11.5px]"
                          >
                            <Checkbox
                              checked={checked}
                              onCheckedChange={(next) =>
                                field.onChange(
                                  next
                                    ? [...field.value, scope]
                                    : field.value.filter((item) => item !== scope),
                                )
                              }
                            />
                            {scope}
                          </label>
                        );
                      })}
                    </div>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="expiresInDays"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Expiry</FormLabel>
                    <Select
                      value={String(field.value ?? 0)}
                      onValueChange={(value) => field.onChange(Number(value))}
                    >
                      <FormControl>
                        <SelectTrigger>
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {expiryOptions.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {option.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <p className="text-[10.5px] text-muted-foreground">
                      Expiry is local metadata only. An expired demo key is
                      rejected by the simulated usage action.
                    </p>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setCreateOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={createMutation.isPending}>
                  {createMutation.isPending ? (
                    <Loader2 className="animate-spin" />
                  ) : (
                    <KeyRound />
                  )}
                  Create demo key
                </Button>
              </DialogFooter>
            </form>
          </Form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(revealed)}
        onOpenChange={(next) => {
          if (!next) {
            setRevealed(null);
            setCopied(false);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Copy your demo token</DialogTitle>
            <DialogDescription>
              This nonfunctional token is shown once and never stored in full.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <p className="text-[12px] font-medium">{revealed?.name}</p>
            <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/40 p-2">
              <code className="min-w-0 flex-1 break-all font-mono text-[11px]">
                {revealed?.token}
              </code>
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  if (!revealed) return;
                  const ok = await copyText(revealed.token);
                  if (ok) {
                    setCopied(true);
                    toast.success("Demo token copied");
                  } else {
                    toast.error("Could not copy the token");
                  }
                }}
              >
                {copied ? <Check /> : <Copy />}
                {copied ? "Copied" : "Copy"}
              </Button>
            </div>
            <p className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              This is not a real credential. It cannot be used with any API.
            </p>
          </div>
          <DialogFooter>
            <Button
              onClick={() => {
                setRevealed(null);
                setCopied(false);
              }}
            >
              Done
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={Boolean(revoking)}
        onOpenChange={(next) => {
          if (!next) setRevoking(null);
        }}
        title="Revoke this demo key?"
        description={
          revoking
            ? `“${revoking.name}” will stop appearing as active. This cannot be undone.`
            : ""
        }
        confirmLabel="Revoke key"
        onConfirm={async () => {
          if (revoking) await revokeMutation.mutateAsync(revoking.id);
        }}
      />
    </SectionCard>
  );
}
