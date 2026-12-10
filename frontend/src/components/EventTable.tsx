import { useVirtualizer } from "@tanstack/react-virtual";
import { clsx } from "clsx";
import { useRef } from "react";
import type { Dataset } from "../api/client";
import type { StreamItem } from "../stream/merge";
import { istTime } from "../lib/format";
import { TraceLink } from "./TraceLink";
import { Pill, type Tone } from "./ui/primitives";

const OUTCOME_TONE: Record<string, Tone> = { OK: "pos", INFO: "neutral", REJECTED: "warn", ERROR: "neg" };

export function OutcomePill({ outcome }: { outcome: string | null | undefined }) {
  return outcome ? <Pill tone={OUTCOME_TONE[outcome] ?? "neutral"}>{outcome}</Pill> : <span className="text-fg-3">—</span>;
}

const ROW = 32;
const COLS = "grid grid-cols-[64px_84px_170px_190px_90px_110px_1fr] items-center gap-2 px-3";

/** Virtualised: only visible rows are in the DOM, so 2000 events stay cheap. */
export function EventTable({ items, dataset, selected, onSelect }: { items: StreamItem[]; dataset: Dataset; selected: string | null; onSelect: (id: string) => void }) {
  const parent = useRef<HTMLDivElement>(null);
  // eslint-disable-next-line react-hooks/incompatible-library -- TanStack Virtual is used as documented
  const v = useVirtualizer({ count: items.length, getScrollElement: () => parent.current, estimateSize: () => ROW, overscan: 12 });
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className={clsx(COLS, "h-8 border-b border-line text-xs text-fg-2")} role="row">
        <span>#</span>
        <span>Time IST</span>
        <span>Source</span>
        <span>Type</span>
        <span>Outcome</span>
        <span>Trace</span>
        <span>Summary</span>
      </div>
      <div ref={parent} className="min-h-0 flex-1 overflow-auto" role="rowgroup">
        <div style={{ height: v.getTotalSize(), position: "relative" }}>
          {v.getVirtualItems().map((r) => {
            const it = items[r.index];
            if (!it) return null;
            const e = it.event;
            return (
              <div
                key={e.event_id}
                role="row"
                aria-selected={selected === e.event_id}
                tabIndex={0}
                onClick={() => onSelect(e.event_id)}
                onKeyDown={(k) => k.key === "Enter" && onSelect(e.event_id)}
                className={clsx(COLS, "absolute inset-x-0 cursor-pointer border-b border-line/60 text-[12.5px] hover:bg-elevated", selected === e.event_id && "bg-info/10")}
                style={{ height: ROW, transform: `translateY(${r.start}px)` }}
              >
                <span className="num text-fg-3">{it.stream_seq}</span>
                <span className="num">{istTime(e.occurred_at)}</span>
                <span className="truncate">{e.source}</span>
                <span className="num truncate text-[11.5px]">{e.type}</span>
                <span>
                  <OutcomePill outcome={e.outcome} />
                </span>
                <span onClick={(x) => x.stopPropagation()}>
                  <TraceLink traceId={e.trace_id} dataset={dataset} />
                </span>
                <span className="truncate text-fg-2">{e.summary}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
