import { QueryClient } from "@tanstack/react-query";

export function makeQueryClient(): QueryClient {
  // Reads retry once. Commands are mutations and never auto-retry (CLAUDE.md §8 spirit).
  return new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true }, mutations: { retry: false } } });
}
