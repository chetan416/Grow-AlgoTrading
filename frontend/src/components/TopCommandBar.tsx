import { useSystemStatus, useHealth } from "../api/hooks";
import { istTime } from "../lib/format";
import { useNow } from "../lib/useNow";
import { EmergencyStopModal } from "./EmergencyStopModal";
import { ModeBadge, PressureBadge } from "./status";
import { Pill } from "./ui/primitives";

const PHASE_LABEL: Record<string, string> = {
  PRE_OPEN: "Pre-open",
  OPEN: "Market open",
  POST_CLOSE: "Post-close",
  CLOSED: "Closed",
  WEEKEND: "Weekend",
};

export function TopCommandBar() {
  const now = useNow(1000);
  const status = useSystemStatus();
  const health = useHealth();
  const s = status.data?.data;
  const h = health.data?.data;

  return (
    <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-surface px-3">
      <span className="font-semibold tracking-tight">QuantPilot</span>
      {s ? <ModeBadge mode={s.mode} /> : <Pill tone="neutral">{status.isError ? "P3 OFFLINE" : "…"}</Pill>}
      <span className="num text-fg-2" aria-label="Indian Standard Time">
        {istTime(now)} IST
      </span>
      {s ? (
        <Pill tone={s.session.phase === "OPEN" ? "pos" : "neutral"} title={s.session.note}>
          {PHASE_LABEL[s.session.phase] ?? s.session.phase}
        </Pill>
      ) : null}
      <div className="ml-auto flex items-center gap-2">
        {s ? (
          <Pill tone={s.lockout === "UNLOCKED" ? "pos" : s.lockout === "UNKNOWN" ? "neutral" : "neg"} title={s.lockout_detail}>
            Lockout: {s.lockout}
          </Pill>
        ) : null}
        {s?.components.map((c) => (
          <Pill key={c.component} tone={c.state === "RUNNING" ? "pos" : c.state === "UNKNOWN" ? "neutral" : "warn"} title={c.detail}>
            {c.component.slice(0, 2)} {c.state.replace("_", " ")}
          </Pill>
        ))}
        {h ? (
          <span className="flex items-center gap-1 text-xs text-fg-2">
            RAM <PressureBadge p={h.memory.pressure} />
          </span>
        ) : null}
        <EmergencyStopModal />
      </div>
    </header>
  );
}
