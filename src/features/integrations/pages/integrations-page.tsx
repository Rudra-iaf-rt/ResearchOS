import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  KeyRound,
  Loader2,
  Plug,
  ShieldCheck,
  Webhook,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/shared/page-header";
import { SectionCard } from "@/components/shared/section-card";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { CardGridSkeleton } from "@/components/shared/skeletons";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { integrationsApi } from "../api";
import { integrationById, providerRegistry } from "../lib";
import type { IntegrationDefinition } from "../types";
import { IntegrationCard } from "../components/integration-card";
import { ConnectionDialog } from "../components/connection-dialog";
import { ProviderManageDialog } from "../components/provider-manage-dialog";
import { ApiKeySection } from "../components/api-key-section";
import { WebhookSection } from "../components/webhook-section";
import type { IntegrationId, ProviderStatus } from "@/types";

export function IntegrationsPage() {
  const queryClient = useQueryClient();
  const location = useLocation();
  const [configuring, setConfiguring] = useState<IntegrationDefinition | null>(null);
  const [managing, setManaging] = useState<IntegrationDefinition | null>(null);
  const [disconnecting, setDisconnecting] =
    useState<IntegrationDefinition | null>(null);

  useEffect(() => {
    if (!location.hash) return;
    const target = location.hash.slice(1);
    const timer = window.setTimeout(() => {
      document
        .getElementById(target)
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 150);
    return () => window.clearTimeout(timer);
  }, [location.hash]);

  const {
    data: overview,
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: queryKeys.integrationsOverview,
    queryFn: integrationsApi.overview,
  });

  const statusById = useMemo(
    () =>
      new Map(
        (overview?.providers ?? []).map((provider) => [
          provider.providerId,
          provider,
        ]),
      ),
    [overview],
  );

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.integrationsOverview });
    void queryClient.invalidateQueries({ queryKey: queryKeys.integrations });
    void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
  };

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

  const statusFor = (id: IntegrationId): ProviderStatus =>
    statusById.get(id)?.status ?? "not_connected";

  const syncJobs = overview?.syncJobs ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Settings"
        title="Integrations"
        description="Configure simulated provider connections, preview provider data, and review local import history. Nothing on this page contacts a real provider."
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
          provider access arrive with the backend and authentication phases. These
          controls demonstrate the intended interface, persist demo state locally,
          and never store a full secret or access token.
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
            {providerRegistry.map((adapter) => {
              const definition = adapter.definition;
              const snapshot = statusById.get(definition.id);
              return (
                <IntegrationCard
                  key={definition.id}
                  definition={definition}
                  connection={snapshot?.connection ?? undefined}
                  status={snapshot?.status ?? "not_connected"}
                  onConfigure={() => setConfiguring(definition)}
                  onManage={() => {
                    if (snapshot?.connection) setManaging(definition);
                  }}
                />
              );
            })}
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
                    Local endpoint configuration with simulated tests and delivery
                    history. No event is delivered over the network.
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

      <SectionCard
        title="Integration activity"
        description="Simulated sync jobs and provider actions. These records are local only."
        action={
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void refetch()}
            disabled={isLoading}
          >
            <Activity /> Refresh
          </Button>
        }
      >
        {isLoading ? (
          <Skeleton className="h-20 w-full" />
        ) : syncJobs.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border px-3 py-5 text-center">
            <p className="text-[12px] font-medium">No simulated syncs yet</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              Configure a provider, then preview and import demo data. Each action
              creates an auditable sync job.
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-border">
            {syncJobs.slice(0, 8).map((job) => (
              <li
                key={job.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5"
              >
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-1.5 text-[12px] font-medium">
                    {integrationById(job.providerId).name}
                    <Badge variant="outline" className="text-[9.5px]">
                      {job.kind.replaceAll("_", " ")}
                    </Badge>
                    <Badge variant="warning" className="text-[9.5px]">
                      Simulated
                    </Badge>
                  </p>
                  <p className="text-[10.5px] text-muted-foreground">
                    {formatDate(job.createdAt)} · {job.summary.created} created ·{" "}
                    {job.summary.skipped} skipped · {job.summary.failed} failed
                    {job.error ? ` · ${job.error}` : ""}
                  </p>
                </div>
                <Badge variant={job.status === "failed" ? "danger" : "success"}>
                  {job.status}
                </Badge>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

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
            Provider previews, imports, repository links, and file metadata use
            bundled demo data.
          </li>
          <li className="flex items-start gap-1.5">
            <Webhook className="mt-0.5 size-3.5 shrink-0" />
            Webhook tests and retries are deterministic simulations with no network
            traffic.
          </li>
        </ul>
      </SectionCard>

      {configuring && (
        <ConnectionDialog
          definition={configuring}
          connection={statusById.get(configuring.id)?.connection ?? undefined}
          open={Boolean(configuring)}
          onOpenChange={(next) => {
            if (!next) setConfiguring(null);
          }}
        />
      )}

      {managing && statusById.get(managing.id)?.connection && (
        <ProviderManageDialog
          definition={managing}
          connection={statusById.get(managing.id)!.connection!}
          status={statusFor(managing.id)}
          open={Boolean(managing)}
          onOpenChange={(next) => {
            if (!next) setManaging(null);
          }}
          onDisconnect={() => setDisconnecting(managing)}
        />
      )}

      <ConfirmDialog
        open={Boolean(disconnecting)}
        onOpenChange={(next) => {
          if (!next) setDisconnecting(null);
        }}
        title={`Disconnect ${disconnecting?.name ?? "integration"}?`}
        description="The demo connection and its mock configuration will be removed. Provider-linked records created earlier stay in the workspace, but their connection is detached. No external account is affected."
        confirmLabel="Disconnect"
        onConfirm={async () => {
          if (disconnecting) await disconnectMutation.mutateAsync(disconnecting.id);
        }}
      />

      {isLoading && (
        <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <Loader2 className="size-3 animate-spin" /> Loading provider status…
        </p>
      )}
    </div>
  );
}
