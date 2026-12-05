import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Loader2, Plug, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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
import { queryKeys } from "@/lib/query-keys";
import { integrationsApi } from "../api";
import type { IntegrationDefinition } from "../types";
import type { IntegrationConnection } from "@/types";

export function ConnectionDialog({
  definition,
  connection,
  open,
  onOpenChange,
}: {
  definition: IntegrationDefinition;
  connection?: IntegrationConnection;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const [config, setConfig] = useState<Record<string, string>>({});
  const [fieldError, setFieldError] = useState<{ field?: string; message: string } | null>(
    null,
  );

  useEffect(() => {
    if (!open) return;
    const next: Record<string, string> = {};
    definition.configFields.forEach((field) => {
      next[field.key] = connection?.data?.config?.[field.key] ?? "";
    });
    setConfig(next);
    setFieldError(null);
  }, [open, definition, connection]);

  const connectMutation = useMutation({
    mutationFn: () => integrationsApi.connect(definition.id, { config }),
    onSuccess: () => {
      toast.success(`${definition.name} configured (demo)`, {
        description:
          "Settings were saved locally. No OAuth redirect or provider request was made.",
      });
      onOpenChange(false);
      void queryClient.invalidateQueries({ queryKey: queryKeys.integrations });
      void queryClient.invalidateQueries({ queryKey: queryKeys.integrationsOverview });
      void queryClient.invalidateQueries({ queryKey: queryKeys.activity });
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications });
    },
    onError: (error: Error & { field?: string }) => {
      setFieldError({ field: error.field, message: error.message });
      toast.error("Could not save configuration", { description: error.message });
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Configure {definition.name} (demo)</DialogTitle>
          <DialogDescription>
            This is a simulated configuration flow. No OAuth redirect, provider
            request, or credential exchange occurs.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 text-[12px]">
          <div className="rounded-lg border border-border bg-muted/30 px-3 py-2">
            <p className="font-medium">What the demo previews</p>
            <p className="text-muted-foreground">{definition.demoNote}</p>
          </div>

          {definition.configFields.map((field) => (
            <div key={field.key} className="space-y-1">
              <Label htmlFor={`config-${field.key}`}>
                {field.label}
                {field.required && <span className="text-destructive"> *</span>}
              </Label>
              {field.type === "select" ? (
                <Select
                  value={config[field.key] ?? field.options?.[0]?.value ?? ""}
                  onValueChange={(value) =>
                    setConfig((current) => ({ ...current, [field.key]: value }))
                  }
                >
                  <SelectTrigger id={`config-${field.key}`}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(field.options ?? []).map((option) => (
                      <SelectItem key={option.value} value={option.value}>
                        {option.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : (
                <Input
                  id={`config-${field.key}`}
                  type={field.secret ? "password" : "text"}
                  autoComplete={field.secret ? "off" : undefined}
                  placeholder={
                    field.secret && connection?.data?.secretLastFour
                      ? `Stored ending ${connection.data.secretLastFour}`
                      : field.placeholder
                  }
                  value={config[field.key] ?? ""}
                  onChange={(event) =>
                    setConfig((current) => ({
                      ...current,
                      [field.key]: event.target.value,
                    }))
                  }
                  aria-invalid={fieldError?.field === field.key || undefined}
                />
              )}
              {field.help && (
                <p className="text-[10.5px] text-muted-foreground">{field.help}</p>
              )}
              {fieldError?.field === field.key && (
                <p className="text-[10.5px] text-destructive">{fieldError.message}</p>
              )}
            </div>
          ))}

          {fieldError && !fieldError.field && (
            <p className="flex items-start gap-1.5 rounded-lg bg-destructive/10 px-3 py-2 text-[11px] text-destructive">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              {fieldError.message}
            </p>
          )}

          <div>
            <p className="font-medium">Scopes that would be requested</p>
            <div className="mt-1 flex flex-wrap gap-1">
              {definition.scopes.map((scope) => (
                <Badge key={scope} variant="outline">
                  {scope}
                </Badge>
              ))}
            </div>
          </div>

          <p className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
            <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
            Secret values are validated in memory and never stored in full. Only
            the last four characters are kept, and nothing is written to logs.
          </p>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            onClick={() => connectMutation.mutate()}
            disabled={connectMutation.isPending}
          >
            {connectMutation.isPending ? (
              <Loader2 className="animate-spin" />
            ) : (
              <Plug />
            )}
            Save demo connection
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
