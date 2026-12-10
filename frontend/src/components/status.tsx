import { Bot } from "lucide-react";
import type { ServicesResponseNS, HealthResponseNS } from "../api/generated/types";
import { Pill, type Tone } from "./ui/primitives";

type ServiceStatus = ServicesResponseNS.ServiceStatus;
type Mode = "RESEARCH" | "PAPER" | "LIVE";

const STATUS_TONE: Record<ServiceStatus, Tone> = {
  RUNNING: "pos",
  COMPLETED: "neutral",
  IDLE: "neutral",
  WAITING: "info",
  PAUSED: "warn",
  FAILED: "neg",
  DISCONNECTED: "warn",
  DISABLED: "neutral",
};

export function AgentStatusBadge({ status }: { status: ServiceStatus }) {
  return <Pill tone={STATUS_TONE[status]}>{status}</Pill>;
}

export function KindBadge({ kind }: { kind: ServicesResponseNS.ServiceKind }) {
  return kind === "AI_OFFLINE" ? (
    <Pill tone="ai">
      <Bot size={11} aria-hidden /> AI · offline
    </Pill>
  ) : (
    <Pill tone="neutral">Deterministic</Pill>
  );
}

/** DESIGN_SYSTEM §2: RESEARCH slate, PAPER amber, LIVE red frame with "LIVE CAPITAL". */
export function ModeBadge({ mode }: { mode: Mode }) {
  if (mode === "LIVE")
    return (
      <span className="rounded border-2 border-neg px-2 py-0.5 text-xs font-bold tracking-wider text-neg">LIVE CAPITAL</span>
    );
  return <Pill tone={mode === "PAPER" ? "warn" : "neutral"}>{mode}</Pill>;
}

export function TriState({ ok, yes = "OK", no = "FAIL", unknown = "UNKNOWN" }: { ok: boolean | null; yes?: string; no?: string; unknown?: string }) {
  if (ok === null) return <Pill tone="neutral">{unknown}</Pill>;
  return ok ? <Pill tone="pos">{yes}</Pill> : <Pill tone="neg">{no}</Pill>;
}

export function PressureBadge({ p }: { p: HealthResponseNS.MemoryInfo["pressure"] }) {
  const tone: Tone = p === "NORMAL" ? "pos" : p === "WARN" ? "warn" : p === "CRITICAL" ? "neg" : "neutral";
  return <Pill tone={tone}>{p}</Pill>;
}
