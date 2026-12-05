import { useQuery } from "@tanstack/react-query";
import { useReducedMotion } from "framer-motion";
import { queryKeys } from "@/lib/query-keys";
import { settingsApi } from "@/features/settings/api";

/**
 * Resolve the effective reduced-motion preference.
 *
 * Motion is reduced when either the operating system asks for it or the user
 * enables "Reduce motion" in workspace settings. CSS handles the declarative
 * animations; this hook lets JS-driven motion (page transitions) opt out too.
 */
export function useAppReducedMotion(): boolean {
  const osPreference = useReducedMotion();
  const { data } = useQuery({
    queryKey: queryKeys.preferences,
    queryFn: settingsApi.preferences,
  });
  return Boolean(osPreference) || Boolean(data?.reduceMotion);
}
