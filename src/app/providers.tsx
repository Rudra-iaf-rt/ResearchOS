import { useEffect } from "react";
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import { CreateDialogsProvider } from "@/components/navigation/create-dialogs-provider";
import { CommandPalette } from "@/components/navigation/command-palette";
import { useUiStore } from "@/store/ui-store";
import { queryKeys } from "@/lib/query-keys";
import { settingsApi } from "@/features/settings/api";
import { ShadowReadProbe } from "./shadow-read-probe";
import { queryClient } from "./query-client";

function ThemeSync() {
  const theme = useUiStore((state) => state.theme);

  useEffect(() => {
    const root = document.documentElement;
    const media = window.matchMedia("(prefers-color-scheme: dark)");

    const apply = () => {
      const isDark = theme === "dark" || (theme === "system" && media.matches);
      root.classList.toggle("dark", isDark);
      root.style.colorScheme = isDark ? "dark" : "light";
    };

    apply();
    if (theme === "system") {
      media.addEventListener("change", apply);
      return () => media.removeEventListener("change", apply);
    }
  }, [theme]);

  return null;
}

function MotionSync() {
  const { data } = useQuery({
    queryKey: queryKeys.preferences,
    queryFn: settingsApi.preferences,
  });

  useEffect(() => {
    document.documentElement.classList.toggle(
      "reduce-motion",
      Boolean(data?.reduceMotion),
    );
  }, [data?.reduceMotion]);

  return null;
}

export function AppProviders({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeSync />
      <MotionSync />
      <ShadowReadProbe />
      <TooltipProvider delayDuration={200}>
        <CreateDialogsProvider>
          {children}
          <CommandPalette />
          <Toaster />
        </CreateDialogsProvider>
      </TooltipProvider>
    </QueryClientProvider>
  );
}
