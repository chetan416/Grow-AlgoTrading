import type { ReactNode } from "react";
import type { PaperOrdersResponseNS } from "../api/generated/types";
import { Card, Pill, type Tone } from "./ui/primitives";

type IntentStatus = NonNullable<PaperOrdersResponseNS.PaperOrderView["status"]>;
type Source = PaperOrdersResponseNS.PaperSource;

/** Every paper page carries this: simulated fills are never real fills (CLAUDE.md §8.2). */
export function SimulatedBanner() {
  return (
    <div role="note" className="rounded border border-warn/60 bg-warn/10 px-3 py-1.5 text-xs font-semibold text-warn">
      SIMULATED — paper trading records. Fills are modelled from daily prices; no real orders, no real money.
    </div>
  );
}

/** Shown instead of empty tables when the paper jobs have not written anything yet. */
export function SourceNotice({ source }: { source: Source }) {
  if (source.available) return null;
  return (
    <Card className="p-4 text-fg-2">
      <p className="font-medium text-fg">{source.detail}.</p>
      <p className="mt-1 text-xs">
        Records appear here after the first paper evening run. They are read from{" "}
        <code className="num text-fg">{source.path}</code>, which the Control Center only reads, never writes.
      </p>
    </Card>
  );
}

const STATUS_TONE: Record<IntentStatus, Tone> = {
  PROPOSED: "info",
  RISK_APPROVED: "info",
  RISK_REJECTED: "neg",
  SUBMITTING: "warn",
  SUBMITTED: "info",
  UNKNOWN_PENDING_RECON: "neg",
  NOT_SENT: "warn",
  BROKER_REJECTED: "neg",
  RECON_NOT_FOUND: "neg",
  FILLED: "pos",
  PARTIAL: "warn",
  NOT_FILLED: "warn",
  CANCELLED: "neutral",
  MISSED: "warn",
  EXPIRED: "neutral",
};

export function IntentStatusBadge({ status }: { status: IntentStatus | null }) {
  if (status === null) return <Pill tone="neutral">NO STATUS</Pill>;
  return <Pill tone={STATUS_TONE[status]}>{status.replaceAll("_", " ")}</Pill>;
}

export function SideBadge({ side }: { side: "BUY" | "SELL" }) {
  return <Pill tone={side === "BUY" ? "info" : "neutral"}>{side}</Pill>;
}

/** P&L text: sign in the text, colour as a second cue only. */
export function Pnl({ v, children }: { v: number | null | undefined; children: ReactNode }) {
  const cls = v === null || v === undefined || v === 0 ? "text-fg" : v > 0 ? "text-pos" : "text-neg";
  return <span className={`num ${cls}`}>{children}</span>;
}

export function Th({ children, right }: { children: ReactNode; right?: boolean }) {
  return <th className={`px-3 py-2 font-medium ${right ? "text-right" : ""}`}>{children}</th>;
}

export function Td({ children, right, className = "" }: { children: ReactNode; right?: boolean; className?: string }) {
  return <td className={`px-3 py-1.5 ${right ? "num text-right" : ""} ${className}`}>{children}</td>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-4 py-3 text-xs text-fg-2">{children}</p>;
}
