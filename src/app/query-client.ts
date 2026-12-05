import { QueryClient } from "@tanstack/react-query";

/**
 * Shared application query client.
 *
 * Kept in its own module so tests can clear cached queries without importing
 * the provider component (which would break Fast Refresh).
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 20_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});
