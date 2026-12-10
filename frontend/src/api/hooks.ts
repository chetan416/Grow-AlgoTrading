import { useQuery } from "@tanstack/react-query";
import { api } from "./client";

// Poll intervals: P3 caches telemetry for 5 s, so polling faster buys nothing.
export const useSystemStatus = () => useQuery({ queryKey: ["system-status"], queryFn: api.systemStatus, refetchInterval: 5000 });
export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 5000 });
export const useServices = () => useQuery({ queryKey: ["services"], queryFn: api.services, refetchInterval: 5000 });
export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: api.settings, staleTime: 30_000 });
export const useMarketData = () => useQuery({ queryKey: ["market-data"], queryFn: api.marketData, refetchInterval: 5000 });
