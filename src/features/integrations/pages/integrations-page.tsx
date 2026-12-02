import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  KeyRound,
  Loader2,
  Plug,
  ShieldCheck,
  Unplug,
  Webhook,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { SectionCard } from "@/components/shared/section-card";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { CardGridSkeleton } from "@/components/shared/skeletons";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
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
import { formatDate } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { integrationsApi } from "../api";
import {
  integrationById,
  integrationDefinitions,
  type IntegrationDefinition,
} from "../lib";
import { IntegrationCard } from "../components/integration-card";
import { ApiKeySection } from "../components/api-key-section";
import { WebhookSection } from "../components/webhook-section";
import type { IntegrationId } from "@/types";

export function IntegrationsPage() {
  const queryClient = useQueryClient();
  const [connecting, setConnecting] = useState<IntegrationDefinition | null>(null);
  const [managing, setManaging] = useState<IntegrationDefinition | null>(null);
  const [disconnecting, setDisconnecting] = useState<IntegrationDefinition | null>(
    null,
  );
  const [managedScopes, setManagedScopes] = useState<string[]>([]);

  const {
    data: connections = [],
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: queryKeys.integrations,
    queryFn: integrationsApi.list,
  });

  const connectionById = useMemo(
    () =>
      new Map(
        connections.map((connection) => [connection.integrationId, connection]),
      ),
    [connections],
  );

  useEffect(() => {
    if (!managing) return;
    setManagedScopes(
      connectionById.get(managing.id)?.scopes ?? [...managing.scopes],
    );
  }, [managing, connectionById]);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.integrations });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

  const connectMutation = useMutation({
    mutationFn: (id: IntegrationId) => integrationsApi.connectDemo(id),
    onSuccess: (connection) => {
      toast.success("Demo connection saved", {
        description: `${integrationById(connection.integrationId).name} is marked connected locally. No OAuth or network request was made.`,
      });
      setConnecting(null);
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not connect", { description: error.message }),
  });

  const scopeMutation = useMutation({
    mutationFn: ({ id, scopes }: { id: IntegrationId; scopes: string[] }) =>
      integrationsApi.updateConfig(id, { scopes }),
    onSuccess: () => {
      toast.success("Demo scopes updated");
      setManaging(null);
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not update scopes", { description: error.message }),
  });

  const disconnectMutation = useMutation({
    mutationFn: (id: IntegrationId) => integrationsApi.disconnect(id),
    onSuccess: (_, id) => {
      toast.success(`${integrationById(id).name} disconnected (demo)`);
      setDisconnecting(null);
      setManaging(null);
      invalidate();
    },
    onError: (error: Error) =>
      toast.error("Could not disconnect", { description: error.message }),
  });

  const manageConnection = managing
    ? connectionById.get(managing.id)
    : undefined;

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Settings"
        title="Integrations"
        description="Manage simulated external connections, demo API keys, and local webhook configuration. Nothing on this page contacts a real provider."
        actions={
          <Badge variant="teal" className="h-6">
            All integrations are demo-only
          </Badge>
        }
      />

      <div className="flex items-start gap-2 rounded-xl border border-indigo-200/70 bg-indigo-50/70 px-4 py-3 text-[12px] leading-relaxed text-indigo-900 dark:border-indigo-500/20 dark:bg-indigo-500/10 dark:text-indigo-200">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" />
        <p>
          <strong>Requires backend:</strong> real OAuth, credential storage, and
          provider access arrive with the backend and authentication phases.
          These controls demonstrate the intended interface and persist demo
          state locally.
        </p>
      </div>

      <section aria-label="Integration cards">
        {isLoading ? (
          <CardGridSkeleton count={5} className="xl:grid-cols-2" />
        ) : isError ? (
          <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-6 text-center">
            <p className="text-[13px] font-medium text-destructive">
              Integrations could not be loaded.
            </p>
            <Button
              variant="outline"
              size="sm"
              className="mt-2"
              onClick={() => void refetch()}
            >
              Retry
            </Button>
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {integrationDefinitions.map((definition) => (
              <IntegrationCard
                key={definition.id}
                definition={definition}
                connection={connectionById.get(definition.id)}
                onConnect={() => setConnecting(definition)}
                onManage={() => setManaging(definition)}
              />
            ))}
            <article className="flex h-full flex-col rounded-xl border border-dashed border-border bg-card/50 p-4">
              <div className="flex items-start gap-3">
                <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-slate-500 text-white">
                  <Webhook className="size-5" />
                </span>
                <div>
                  <div className="flex items-center gap-1.5">
                    <h3 className="text-[13.5px] font-semibold">Webhooks</h3>
                    <Badge variant="neutral">Configured below</Badge>
                  </div>
                  <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground">
                    Local endpoint configuration with simulated tests. No event
                    is delivered over the network.
                  </p>
                </div>
              </div>
              <div className="mt-auto pt-3">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    document
                      .getElementById("webhooks")
                      ?.scrollIntoView({ behavior: "smooth", block: "start" })
                  }
                >
                  <Webhook /> Manage webhooks
                </Button>
              </div>
            </article>
          </div>
        )}
      </section>

      <div id="api-keys">
        <ApiKeySection />
      </div>

      <div id="webhooks">
        <WebhookSection />
      </div>

      <SectionCard title="What stays local" description="Trust boundaries for this demo.">
        <ul className="grid gap-2 text-[11.5px] leading-relaxed text-muted-foreground sm:grid-cols-2">
          <li className="flex items-start gap-1.5">
            <KeyRound className="mt-0.5 size-3.5 shrink-0" />
            API keys are obviously invalid strings shown once; only a prefix and
            last four characters are stored.
          </li>
          <li className="flex items-start gap-1.5">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            Connecting an integration does not create a token, call OAuth, or
            contact the provider.
          </li>
          <li className="flex items-start gap-1.5">
            <Plug className="mt-0.5 size-3.5 shrink-0" />
            Connection state and scopes persist in the local demo database.
          </li>
          <li className="flex items-start gap-1.5">
            <Webhook className="mt-0.5 size-3.5 shrink-0" />
            Webhook tests are deterministic simulations with no network traffic.
          </li>
        </ul>
      </SectionCard>

      <Dialog
        open={Boolean(connecting)}
        onOpenChange={(next) => {
          if (!next) setConnecting(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Connect {connecting?.name} (demo)</DialogTitle>
            <DialogDescription>
              This is a simulated connection flow. No OAuth redirect, network
              request, or credential exchange will occur.
            </DialogDescription>
          </DialogHeader>
          {connecting && (
            <div className="space-y-3 text-[12px]">
              <div>
                <p className="font-medium">Intended purpose</p>
                <p className="text-muted-foreground">{connecting.description}</p>
              </div>
              <div>
                <p className="font-medium">Data that would be accessed</p>
                <p className="text-muted-foreground">{connecting.dataAccess}</p>
              </div>
              <div>
                <p className="font-medium">Permissions that would be required</p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {connecting.scopes.map((scope) => (
                    <Badge key={scope} variant="outline">
                      {scope}
                    </Badge>
                  ))}
                </div>
              </div>
              <p className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                Demo only. The provider is not contacted and no real account is
                linked.
              </p>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setConnecting(null)}>
              Cancel
            </Button>
            <Button
              onClick={() => connecting && connectMutation.mutate(connecting.id)}
              disabled={connectMutation.isPending}
            >
              {connectMutation.isPending ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Plug />
              )}
              Connect demo
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(managing)}
        onOpenChange={(next) => {
          if (!next) setManaging(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Manage {managing?.name}</DialogTitle>
            <DialogDescription>
              Simulated connection details. Adjust the mock scopes or disconnect.
            </DialogDescription>
          </DialogHeader>
          {managing && manageConnection ? (
            <div className="space-y-3 text-[12px]">
              <div className="grid gap-2 sm:grid-cols-2">
                <div className="rounded-lg border border-border px-3 py-2">
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                    Account
                  </p>
                  <p className="truncate font-medium">
                    {manageConnection.accountLabel}
                  </p>
                </div>
                <div className="rounded-lg border border-border px-3 py-2">
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                    Connected
                  </p>
                  <p className="font-medium">
                    {formatDate(manageConnection.connectedAt)}
                  </p>
                </div>
              </div>
              <div>
                <p className="mb-1 font-medium">Mock permission scopes</p>
                <div className="grid gap-2 sm:grid-cols-2">
                  {managing.scopes.map((scope) => {
                    const checked = managedScopes.includes(scope);
                    return (
                      <label
                        key={scope}
                        className="flex items-center gap-2 rounded-md border border-border px-2 py-1.5 text-[11.5px]"
                      >
                        <Checkbox
                          checked={checked}
                          onCheckedChange={(next) =>
                            setManagedScopes((current) =>
                              next
                                ? [...current, scope]
                                : current.filter((item) => item !== scope),
                            )
                          }
                        />
                        {scope}
                      </label>
                    );
                  })}
                </div>
              </div>
              <p className="text-[10.5px] text-muted-foreground">
                Scopes are labels in this demo. They do not grant any provider
                permission.
              </p>
            </div>
          ) : (
            <Skeleton className="h-24 w-full" />
          )}
          <DialogFooter className="sm:justify-between">
            <Button
              variant="destructive"
              onClick={() => managing && setDisconnecting(managing)}
            >
              <Unplug /> Disconnect
            </Button>
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setManaging(null)}>
                Cancel
              </Button>
              <Button
                onClick={() =>
                  managing &&
                  scopeMutation.mutate({
                    id: managing.id,
                    scopes: managedScopes,
                  })
                }
                disabled={
                  scopeMutation.isPending || managedScopes.length === 0
                }
              >
                {scopeMutation.isPending && <Loader2 className="animate-spin" />}
                Save scopes
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={Boolean(disconnecting)}
        onOpenChange={(next) => {
          if (!next) setDisconnecting(null);
        }}
        title={`Disconnect ${disconnecting?.name ?? "integration"}?`}
        description="The demo connection and its mock scopes will be removed. No external account is affected."
        confirmLabel="Disconnect"
        onConfirm={async () => {
          if (disconnecting) await disconnectMutation.mutateAsync(disconnecting.id);
        }}
      />
    </div>
  );
}
