import { Plug, Settings2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { IntegrationConnection, ProviderStatus } from "@/types";
import type { IntegrationDefinition } from "../types";
import { IntegrationStatusBadge } from "./integration-status";

const markStyles: Record<string, string> = {
  zotero: "bg-rose-600",
  orcid: "bg-emerald-600",
  "google-drive": "bg-amber-500",
  github: "bg-navy-900 dark:bg-navy-700",
  slack: "bg-violet-600",
};

const capabilityLabels: Record<string, string> = {
  import: "Import",
  export: "Export",
  sync_preview: "Sync preview",
  sync: "Sync",
  identity: "Identity",
  repository_link: "Repository link",
  file_metadata: "File metadata",
};

export function IntegrationCard({
  definition,
  connection,
  status,
  onConfigure,
  onManage,
}: {
  definition: IntegrationDefinition;
  connection?: IntegrationConnection;
  status: ProviderStatus;
  onConfigure: () => void;
  onManage: () => void;
}) {
  const connected =
    status === "connected_demo" || status === "syncing" || status === "error";
  return (
    <article className="flex h-full flex-col rounded-xl border border-border bg-card p-4 shadow-subtle">
      <div className="flex items-start gap-3">
        <span
          className={cn(
            "flex size-10 shrink-0 items-center justify-center rounded-lg text-[12px] font-bold text-white",
            markStyles[definition.id] ?? "bg-slate-600",
          )}
          aria-hidden="true"
        >
          {definition.mark}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <h3 className="text-[13.5px] font-semibold">{definition.name}</h3>
            <IntegrationStatusBadge status={status} />
          </div>
          <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground">
            {definition.description}
          </p>
        </div>
      </div>

      <dl className="mt-3 space-y-1 text-[10.5px] text-muted-foreground">
        <div className="flex gap-1.5">
          <dt className="font-medium text-foreground/70">Data:</dt>
          <dd className="min-w-0">{definition.dataAccess}</dd>
        </div>
        {connected && connection && (
          <div className="flex gap-1.5">
            <dt className="font-medium text-foreground/70">Account:</dt>
            <dd className="truncate">{connection.accountLabel}</dd>
          </div>
        )}
        {definition.capabilities.length > 0 && (
          <div className="flex flex-wrap gap-1 pt-1">
            {definition.capabilities.map((capability) => (
              <Badge key={capability} variant="outline" className="text-[9.5px]">
                {capabilityLabels[capability] ?? capability}
              </Badge>
            ))}
          </div>
        )}
      </dl>

      <div className="mt-auto flex flex-wrap items-center gap-2 pt-3">
        {definition.capabilities.length === 0 ? (
          <Button variant="outline" size="sm" disabled>
            Not available
          </Button>
        ) : connected ? (
          <Button variant="outline" size="sm" onClick={onManage}>
            <Settings2 /> Manage & preview
          </Button>
        ) : (
          <Button size="sm" onClick={onConfigure}>
            <Plug /> Configure (demo)
          </Button>
        )}
        <span className="text-[10px] text-muted-foreground">
          {connected ? "Simulated connection" : "No OAuth in this demo"}
        </span>
      </div>
    </article>
  );
}
