import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FileJson,
  FlaskConical,
  History,
  Loader2,
  Pencil,
  PlayCircle,
  Plus,
  Send,
  Trash2,
  Webhook,
} from "lucide-react";
import { toast } from "sonner";
import { SectionCard } from "@/components/shared/section-card";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Switch } from "@/components/ui/switch";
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
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { formatDate, fromNow } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { integrationsApi } from "../api";
import { integrationEventOptions } from "../lib";
import { webhookSchema, type WebhookValues } from "@/features/collaboration/schema";
import type { WebhookConfig, WebhookDelivery } from "@/types";

const emptyWebhookValues: WebhookValues = {
  name: "",
  url: "",
  events: ["review.approved"],
  enabled: false,
};

function WebhookDeliveries({ webhook }: { webhook: WebhookConfig }) {
  const queryClient = useQueryClient();
  const [viewing, setViewing] = useState<WebhookDelivery | null>(null);

  const { data: deliveries = [], isLoading } = useQuery({
    queryKey: queryKeys.webhookDeliveries(webhook.id),
    queryFn: () => integrationsApi.listWebhookDeliveries(webhook.id),
  });

  const retryMutation = useMutation({
    mutationFn: (deliveryId: string) =>
      integrationsApi.retryWebhookDelivery(deliveryId),
    onSuccess: (delivery) => {
      toast.success("Simulated retry recorded", {
        description: `Attempt ${delivery.attempt}. No network request was sent.`,
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.webhookDeliveries(webhook.id),
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.webhooks });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    },
    onError: (error: Error) =>
      toast.error("Could not retry delivery", { description: error.message }),
  });

  return (
    <div className="mt-2 rounded-lg bg-muted/30 p-2.5">
      <p className="mb-1.5 flex items-center gap-1.5 text-[10.5px] font-medium uppercase tracking-wide text-muted-foreground">
        <History className="size-3" /> Simulated delivery history
      </p>
      {isLoading ? (
        <Skeleton className="h-10 w-full" />
      ) : deliveries.length === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          No deliveries yet. Run a simulated test to create one.
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {deliveries.slice(0, 6).map((delivery) => (
            <li key={delivery.id} className="py-1.5 text-[11px]">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge
                  variant={
                    delivery.status === "simulated_success" ? "success" : "danger"
                  }
                  className="text-[9.5px]"
                >
                  {delivery.status === "simulated_success" ? "Success" : "Failure"}
                </Badge>
                <Badge variant="outline" className="text-[9.5px]">
                  {delivery.eventType}
                </Badge>
                <span className="text-muted-foreground">
                  attempt {delivery.attempt} · HTTP {delivery.responseStatus} ·{" "}
                  {fromNow(delivery.requestedAt)}
                </span>
                <div className="ml-auto flex gap-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-6 text-[10.5px]"
                    onClick={() => setViewing(delivery)}
                  >
                    <FileJson className="size-3" /> Payload
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-6 text-[10.5px]"
                    onClick={() => retryMutation.mutate(delivery.id)}
                    disabled={retryMutation.isPending || !webhook.enabled}
                  >
                    <PlayCircle className="size-3" /> Retry
                  </Button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={Boolean(viewing)}
        onOpenChange={(next) => {
          if (!next) setViewing(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Webhook payload preview</DialogTitle>
            <DialogDescription>
              A typed demo envelope. This payload is never sent to the configured
              URL.
            </DialogDescription>
          </DialogHeader>
          <pre className="max-h-72 overflow-auto rounded-lg border border-border bg-muted/40 p-3 font-mono text-[11px]">
            {viewing
              ? JSON.stringify(JSON.parse(viewing.payloadPreview), null, 2)
              : ""}
          </pre>
          <DialogFooter>
            <Button onClick={() => setViewing(null)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export function WebhookSection() {
  const queryClient = useQueryClient();
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<WebhookConfig | null>(null);
  const [deleting, setDeleting] = useState<WebhookConfig | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const { data: webhooks = [], isLoading } = useQuery({
    queryKey: queryKeys.webhooks,
    queryFn: integrationsApi.listWebhooks,
  });

  const form = useForm<WebhookValues>({
    resolver: zodResolver(webhookSchema),
    defaultValues: emptyWebhookValues,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.webhooks });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

  const openCreate = () => {
    setEditing(null);
    form.reset(emptyWebhookValues);
    setFormOpen(true);
  };

  const openEdit = (webhook: WebhookConfig) => {
    setEditing(webhook);
    form.reset({
      name: webhook.name,
      url: webhook.url,
      events: webhook.events,
      enabled: webhook.enabled,
    });
    setFormOpen(true);
  };

  const saveMutation = useMutation({
    mutationFn: (values: WebhookValues) =>
      editing
        ? integrationsApi.updateWebhook(editing.id, values)
        : integrationsApi.createWebhook(values),
    onSuccess: () => {
      setFormOpen(false);
      setEditing(null);
      form.reset(emptyWebhookValues);
      toast.success(editing ? "Demo webhook updated" : "Demo webhook saved", {
        description: "No network delivery is configured.",
      });
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not save webhook", { description: error.message }),
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      integrationsApi.updateWebhook(id, { enabled }),
    onSuccess: (webhook) => {
      toast.success(webhook.enabled ? "Webhook enabled (demo)" : "Webhook disabled");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not update webhook", { description: error.message }),
  });

  const testMutation = useMutation({
    mutationFn: (id: string) => integrationsApi.testWebhookDemo(id),
    onMutate: (id) => setTestingId(id),
    onSuccess: (result) => {
      toast.success("Simulated test complete", {
        description: result.message,
      });
      setExpandedId(result.webhook.id);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.webhookDeliveries(result.webhook.id),
      });
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not run the demo test", {
        description: error.message,
      }),
    onSettled: () => setTestingId(null),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => integrationsApi.removeWebhook(id),
    onSuccess: () => {
      setDeleting(null);
      toast.success("Demo webhook deleted");
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not delete webhook", { description: error.message }),
  });

  return (
    <SectionCard
      title="Webhooks"
      description="Configure local demo endpoints with typed events, simulated delivery history, retries, and payload previews. No test or retry sends a network request."
      action={
        <Button size="sm" variant="outline" onClick={openCreate}>
          <Plus /> Add webhook
        </Button>
      }
    >
      {isLoading ? (
        <div className="space-y-2">
          {[0, 1].map((index) => (
            <Skeleton key={index} className="h-16 w-full rounded-lg" />
          ))}
        </div>
      ) : webhooks.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
          No webhooks configured.
        </p>
      ) : (
        <ul className="space-y-2">
          {webhooks.map((webhook) => (
            <li key={webhook.id} className="rounded-lg border border-border p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="flex items-center gap-1.5 text-[12.5px] font-semibold">
                    <Webhook className="size-3.5 text-muted-foreground" />
                    {webhook.name}
                  </p>
                  <p className="mt-0.5 break-all font-mono text-[10.5px] text-muted-foreground">
                    {webhook.url}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant={webhook.enabled ? "success" : "neutral"}>
                    {webhook.enabled ? "Enabled (demo)" : "Disabled"}
                  </Badge>
                  <Switch
                    checked={webhook.enabled}
                    onCheckedChange={(checked) =>
                      toggleMutation.mutate({ id: webhook.id, enabled: checked })
                    }
                    aria-label={`Enable ${webhook.name}`}
                  />
                </div>
              </div>

              <div className="mt-2 flex flex-wrap gap-1">
                {webhook.events.map((event) => (
                  <Badge key={event} variant="outline" className="text-[9.5px]">
                    {event}
                  </Badge>
                ))}
              </div>

              <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-border pt-2 text-[10.5px] text-muted-foreground">
                <span>
                  {webhook.lastTestedAt
                    ? `Tested ${fromNow(webhook.lastTestedAt)} · ${
                        webhook.lastTestResult === "success"
                          ? "simulated success"
                          : "simulated failure"
                      }`
                    : "Never tested"}
                </span>
                <span>· Created {formatDate(webhook.createdAt, "MMM d")}</span>
                <div className="ml-auto flex flex-wrap gap-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 text-[11px]"
                    onClick={() =>
                      setExpandedId((current) =>
                        current === webhook.id ? null : webhook.id,
                      )
                    }
                  >
                    <History className="size-3" />
                    {expandedId === webhook.id ? "Hide history" : "History"}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-7 text-[11px]"
                    onClick={() => testMutation.mutate(webhook.id)}
                    disabled={testingId === webhook.id}
                  >
                    {testingId === webhook.id ? (
                      <Loader2 className="animate-spin" />
                    ) : (
                      <FlaskConical className="size-3" />
                    )}
                    Test (simulated)
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 text-[11px]"
                    onClick={() => openEdit(webhook)}
                  >
                    <Pencil className="size-3" /> Edit
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 text-[11px]"
                    onClick={() => setDeleting(webhook)}
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </div>
              </div>

              {expandedId === webhook.id && (
                <WebhookDeliveries webhook={webhook} />
              )}
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={formOpen}
        onOpenChange={(next) => {
          setFormOpen(next);
          if (!next) setEditing(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {editing ? `Edit ${editing.name}` : "Add a demo webhook"}
            </DialogTitle>
            <DialogDescription>
              Endpoint configuration is stored locally. No event is ever
              delivered over the network.
            </DialogDescription>
          </DialogHeader>
          <Form {...form}>
            <form
              onSubmit={form.handleSubmit((values) => saveMutation.mutate(values))}
              className="space-y-4"
            >
              <FormField
                control={form.control}
                name="name"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Name</FormLabel>
                    <FormControl>
                      <Input placeholder="Lab digest" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="url"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Endpoint URL</FormLabel>
                    <FormControl>
                      <Input
                        type="url"
                        placeholder="https://example.invalid/hooks/researchos"
                        {...field}
                      />
                    </FormControl>
                    <FormDescription>
                      Use an https:// URL. It is stored but never contacted.
                    </FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="events"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Events</FormLabel>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {integrationEventOptions.map((event) => {
                        const checked = field.value.includes(event);
                        return (
                          <label
                            key={event}
                            className="flex items-center gap-2 rounded-md border border-border px-2 py-1.5 text-[11.5px]"
                          >
                            <Checkbox
                              checked={checked}
                              onCheckedChange={(next) =>
                                field.onChange(
                                  next
                                    ? [...field.value, event]
                                    : field.value.filter((item) => item !== event),
                                )
                              }
                            />
                            {event}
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
                name="enabled"
                render={({ field }) => (
                  <FormItem className="flex items-center justify-between rounded-lg border border-border px-3 py-2">
                    <div>
                      <FormLabel className="text-[12px]">Enabled</FormLabel>
                      <FormDescription className="text-[10.5px]">
                        Demo state only. Disabled webhooks cannot retry deliveries.
                      </FormDescription>
                    </div>
                    <FormControl>
                      <Switch
                        checked={field.value}
                        onCheckedChange={field.onChange}
                        aria-label="Enable webhook"
                      />
                    </FormControl>
                  </FormItem>
                )}
              />
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    setFormOpen(false);
                    setEditing(null);
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={saveMutation.isPending}>
                  {saveMutation.isPending ? (
                    <Loader2 className="animate-spin" />
                  ) : (
                    <Send />
                  )}
                  {editing ? "Save changes" : "Save webhook"}
                </Button>
              </DialogFooter>
            </form>
          </Form>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(next) => {
          if (!next) setDeleting(null);
        }}
        title="Delete this demo webhook?"
        description={
          deleting
            ? `“${deleting.name}” and its simulated delivery history will be removed from this workspace.`
            : ""
        }
        confirmLabel="Delete webhook"
        onConfirm={async () => {
          if (deleting) await deleteMutation.mutateAsync(deleting.id);
        }}
      />
    </SectionCard>
  );
}
