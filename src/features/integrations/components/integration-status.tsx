import type { ProviderStatus } from "@/types";
import { Badge } from "@/components/ui/badge";
import { providerStatusLabels } from "../types";

const toneByStatus: Record<
  ProviderStatus,
  "success" | "warning" | "danger" | "neutral" | "info"
> = {
  not_connected: "neutral",
  configuration_required: "warning",
  connected_demo: "warning",
  syncing: "info",
  error: "danger",
  disconnected: "neutral",
};

export function IntegrationStatusBadge({ status }: { status: ProviderStatus }) {
  return (
    <Badge variant={toneByStatus[status]} className="gap-1">
      <span
        aria-hidden="true"
        className={
          status === "connected_demo"
            ? "size-1.5 rounded-full bg-amber-500"
            : status === "syncing"
              ? "size-1.5 animate-pulse rounded-full bg-indigo-500"
              : status === "error"
                ? "size-1.5 rounded-full bg-rose-500"
                : "size-1.5 rounded-full bg-muted-foreground"
        }
      />
      {providerStatusLabels[status]}
    </Badge>
  );
}
