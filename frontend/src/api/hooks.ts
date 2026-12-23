import { useQuery } from "@tanstack/react-query";
import { api } from "./client";

// Poll intervals: P3 caches telemetry for 5 s, so polling faster buys nothing.
export const useSystemStatus = () => useQuery({ queryKey: ["system-status"], queryFn: api.systemStatus, refetchInterval: 5000 });
export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 5000 });
export const useServices = () => useQuery({ queryKey: ["services"], queryFn: api.services, refetchInterval: 5000 });
export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: api.settings, staleTime: 30_000 });
export const useMarketData = () => useQuery({ queryKey: ["market-data"], queryFn: api.marketData, refetchInterval: 5000 });
// Paper records change a few times a day (scheduled jobs, ADR-0014): poll slowly.
export const usePaperPortfolio = () => useQuery({ queryKey: ["paper-portfolio"], queryFn: api.paperPortfolio, refetchInterval: 15_000 });
export const usePaperIntents = () => useQuery({ queryKey: ["paper-intents"], queryFn: api.paperIntents, refetchInterval: 15_000 });
export const useRiskStatus = () => useQuery({ queryKey: ["risk-status"], queryFn: api.riskStatus, refetchInterval: 15_000 });
export const useResearchTrials = () => useQuery({ queryKey: ["research-trials"], queryFn: api.researchTrials, refetchInterval: 60_000 });
